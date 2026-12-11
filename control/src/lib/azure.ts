// Minimal Azure REST helpers (no SDKs → fast cold start).
// Auth: the Function App's user-assigned managed identity.
import { createHmac } from "node:crypto";
import { settings } from "./config";

const STORAGE_VERSION = "2023-11-03";
const ARM_VERSION = "2024-07-01";
const tokens = new Map<string, { token: string; exp: number }>();

export class HttpError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

export async function getToken(resource: string): Promise<string> {
  const hit = tokens.get(resource);
  if (hit && hit.exp - Date.now() > 5 * 60_000) return hit.token;
  const s = settings();
  const endpoint = process.env.IDENTITY_ENDPOINT;
  const header = process.env.IDENTITY_HEADER;
  if (!endpoint || !header) throw new Error("managed identity endpoint unavailable");
  const url = `${endpoint}?resource=${encodeURIComponent(resource)}&api-version=2019-08-01&client_id=${s.identityClientId}`;
  const r = await fetch(url, { headers: { "X-IDENTITY-HEADER": header }, signal: AbortSignal.timeout(10_000) });
  if (!r.ok) throw new HttpError(r.status, `identity token failed: ${r.status}`);
  const d = (await r.json()) as { access_token: string; expires_on: string };
  tokens.set(resource, { token: d.access_token, exp: Number(d.expires_on) * 1000 });
  return d.access_token;
}

async function storageFetch(url: string, init: RequestInit & { headers?: Record<string, string> }): Promise<Response> {
  const token = await getToken("https://storage.azure.com/");
  const headers = { Authorization: `Bearer ${token}`, "x-ms-version": STORAGE_VERSION, ...(init.headers ?? {}) };
  let last: unknown;
  for (let i = 0; i < 3; i++) {
    try {
      const r = await fetch(url, { ...init, headers, signal: AbortSignal.timeout(8_000) });
      if (r.status >= 500 || r.status === 429) {
        last = new HttpError(r.status, `storage ${r.status}`);
        await sleep(200 * 2 ** i);
        continue;
      }
      return r;
    } catch (e) {
      last = e;
      await sleep(200 * 2 ** i);
    }
  }
  throw last instanceof Error ? last : new Error(String(last));
}

const blobUrl = (container: string, name: string) =>
  `https://${settings().storageAccount}.blob.core.windows.net/${container}/${name.split("/").map(encodeURIComponent).join("/")}`;

export interface BlobDoc<T> {
  data: T;
  etag: string;
}

export async function getJson<T>(container: string, name: string): Promise<BlobDoc<T> | null> {
  const r = await storageFetch(blobUrl(container, name), { method: "GET" });
  if (r.status === 404) return null;
  if (!r.ok) throw new HttpError(r.status, `GET ${container}/${name}: ${r.status}`);
  return { data: (await r.json()) as T, etag: r.headers.get("etag") ?? "" };
}

/** PUT a JSON blob. ifMatch: etag for optimistic concurrency, "*" none, or ifNoneMatch="*" create-only. */
export async function putJson(container: string, name: string, data: unknown,
  cond: { ifMatch?: string; ifNoneMatch?: string } = {}): Promise<{ ok: boolean; etag?: string }> {
  const headers: Record<string, string> = { "x-ms-blob-type": "BlockBlob", "Content-Type": "application/json" };
  if (cond.ifMatch) headers["If-Match"] = cond.ifMatch;
  if (cond.ifNoneMatch) headers["If-None-Match"] = cond.ifNoneMatch;
  const r = await storageFetch(blobUrl(container, name), { method: "PUT", headers, body: JSON.stringify(data) });
  if (r.status === 412 || r.status === 409) return { ok: false };
  if (!r.ok) throw new HttpError(r.status, `PUT ${container}/${name}: ${r.status}`);
  return { ok: true, etag: r.headers.get("etag") ?? undefined };
}

export async function deleteBlob(container: string, name: string): Promise<void> {
  const r = await storageFetch(blobUrl(container, name), { method: "DELETE" });
  if (!r.ok && r.status !== 404) throw new HttpError(r.status, `DELETE ${container}/${name}: ${r.status}`);
}

export async function listBlobs(container: string, prefix: string): Promise<string[]> {
  const url = `https://${settings().storageAccount}.blob.core.windows.net/${container}?restype=container&comp=list&prefix=${encodeURIComponent(prefix)}&maxresults=200`;
  const r = await storageFetch(url, { method: "GET" });
  if (!r.ok) throw new HttpError(r.status, `LIST ${container}: ${r.status}`);
  const xml = await r.text();
  return [...xml.matchAll(/<Name>([^<]+)<\/Name>/g)].map((m) => m[1]);
}

/**
 * Read-modify-write with ETag concurrency. `fn` may be called several times; it
 * returns the new value, or undefined to skip writing.
 */
export async function updateJson<T>(container: string, name: string, initial: T,
  fn: (cur: T) => T | undefined): Promise<T> {
  for (let attempt = 0; attempt < 8; attempt++) {
    const cur = await getJson<T>(container, name);
    const base = cur ? cur.data : structuredClone(initial);
    const next = fn(structuredClone(base));
    if (next === undefined) return base;
    const res = await putJson(container, name, next, cur ? { ifMatch: cur.etag } : { ifNoneMatch: "*" });
    if (res.ok) return next;
    await sleep(50 + Math.random() * 200);
  }
  throw new Error(`concurrent update conflict on ${container}/${name}`);
}

export async function enqueue(queue: string, message: unknown, visibilitySeconds = 0): Promise<void> {
  const text = Buffer.from(JSON.stringify(message)).toString("base64");
  const url = `https://${settings().storageAccount}.queue.core.windows.net/${queue}/messages?visibilitytimeout=${visibilitySeconds}&messagettl=3600`;
  const r = await storageFetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/xml" },
    body: `<QueueMessage><MessageText>${text}</MessageText></QueueMessage>`,
  });
  if (!r.ok) throw new HttpError(r.status, `enqueue ${queue}: ${r.status}`);
}

/** Read-only user-delegation SAS for one blob (no account keys involved). */
export async function blobReadSas(container: string, name: string, hours: number): Promise<string> {
  const s = settings();
  const now = new Date(Date.now() - 5 * 60_000);
  const exp = new Date(Date.now() + hours * 3600_000);
  const fmt = (d: Date) => d.toISOString().replace(/\.\d{3}Z$/, "Z");
  const keyUrl = `https://${s.storageAccount}.blob.core.windows.net/?restype=service&comp=userdelegationkey`;
  const r = await storageFetch(keyUrl, {
    method: "POST",
    headers: { "Content-Type": "application/xml" },
    body: `<?xml version="1.0" encoding="utf-8"?><KeyInfo><Start>${fmt(now)}</Start><Expiry>${fmt(exp)}</Expiry></KeyInfo>`,
  });
  if (!r.ok) throw new HttpError(r.status, `user delegation key: ${r.status}`);
  const xml = await r.text();
  const g = (tag: string) => (xml.match(new RegExp(`<${tag}>([^<]*)</${tag}>`)) ?? [])[1] ?? "";
  const sp = "r", st = fmt(now), se = fmt(exp), sr = "b", spr = "https", sv = STORAGE_VERSION;
  const resource = `/blob/${s.storageAccount}/${container}/${name}`;
  const toSign = [sp, st, se, resource, g("SignedOid"), g("SignedTid"), g("SignedStart"), g("SignedExpiry"),
    g("SignedService"), g("SignedVersion"), "", "", "", "", spr, sv, sr, "", "", "", "", "", "", ""].join("\n");
  const sig = createHmac("sha256", Buffer.from(g("Value"), "base64")).update(toSign, "utf8").digest("base64");
  const q = new URLSearchParams({
    sp, st, se, skoid: g("SignedOid"), sktid: g("SignedTid"), skt: g("SignedStart"), ske: g("SignedExpiry"),
    sks: g("SignedService"), skv: g("SignedVersion"), spr, sv, sr, sig,
  });
  return `${blobUrl(container, name)}?${q.toString()}`;
}

// ---- ARM (compute) ----------------------------------------------------------
async function armFetch(path: string, method: "GET" | "POST"): Promise<Response> {
  const token = await getToken("https://management.azure.com/");
  return fetch(`https://management.azure.com${path}`, {
    method,
    headers: { Authorization: `Bearer ${token}`, "Content-Length": "0" },
    signal: AbortSignal.timeout(15_000),
  });
}

export type PowerState = "running" | "starting" | "stopping" | "stopped" | "deallocating" | "deallocated" | "unknown";

export async function vmPowerState(): Promise<{ power: PowerState; provisioning: string }> {
  const r = await armFetch(`${settings().vmResourceId}/instanceView?api-version=${ARM_VERSION}`, "GET");
  if (!r.ok) throw new HttpError(r.status, `instanceView: ${r.status}`);
  const d = (await r.json()) as { statuses?: { code: string }[] };
  const codes = (d.statuses ?? []).map((x) => x.code);
  const p = codes.find((c) => c.startsWith("PowerState/"))?.split("/")[1] ?? "unknown";
  const prov = codes.find((c) => c.startsWith("ProvisioningState/"))?.split("/")[1] ?? "unknown";
  return { power: p as PowerState, provisioning: prov };
}

export async function vmStart(): Promise<void> {
  const r = await armFetch(`${settings().vmResourceId}/start?api-version=${ARM_VERSION}`, "POST");
  if (!(r.ok || r.status === 202)) throw new HttpError(r.status, `start: ${r.status} ${await r.text()}`);
}

export async function vmDeallocate(): Promise<void> {
  const r = await armFetch(`${settings().vmResourceId}/deallocate?api-version=${ARM_VERSION}`, "POST");
  if (!(r.ok || r.status === 202)) throw new HttpError(r.status, `deallocate: ${r.status} ${await r.text()}`);
}

export function sleep(ms: number): Promise<void> {
  return new Promise((res) => setTimeout(res, ms));
}
