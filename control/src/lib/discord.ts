// Discord HTTP interactions: signature verification + webhook follow-ups.
import { createPublicKey, verify, KeyObject } from "node:crypto";

const ED25519_SPKI_PREFIX = Buffer.from("302a300506032b6570032100", "hex");
let keyCache: { hex: string; key: KeyObject } | undefined;

function publicKey(hex: string): KeyObject {
  if (keyCache?.hex === hex) return keyCache.key;
  const raw = Buffer.from(hex, "hex");
  if (raw.length !== 32) throw new Error("invalid Discord public key");
  const key = createPublicKey({ key: Buffer.concat([ED25519_SPKI_PREFIX, raw]), format: "der", type: "spki" });
  keyCache = { hex, key };
  return key;
}

/**
 * Verify X-Signature-Ed25519 over (timestamp + EXACT raw body bytes).
 * Also rejects stale timestamps (replay protection on top of interaction-ID dedupe).
 */
export function verifySignature(publicKeyHex: string, signatureHex: string | null, timestamp: string | null,
  rawBody: Buffer, nowSeconds = Date.now() / 1000, maxSkewSeconds = 300): boolean {
  if (!signatureHex || !timestamp || !/^[0-9a-f]{128}$/i.test(signatureHex) || !/^\d{1,12}$/.test(timestamp)) {
    return false;
  }
  if (Math.abs(nowSeconds - Number(timestamp)) > maxSkewSeconds) return false;
  try {
    return verify(null, Buffer.concat([Buffer.from(timestamp, "utf8"), rawBody]), publicKey(publicKeyHex),
      Buffer.from(signatureHex, "hex"));
  } catch {
    return false;
  }
}

export const InteractionType = { PING: 1, APPLICATION_COMMAND: 2 } as const;
export const ResponseType = { PONG: 1, CHANNEL_MESSAGE: 4, DEFERRED_CHANNEL_MESSAGE: 5 } as const;
export const EPHEMERAL = 1 << 6;

export interface Interaction {
  id: string;
  application_id: string;
  type: number;
  token: string;
  guild_id?: string;
  channel_id?: string;
  member?: { roles: string[]; user: { id: string; username: string } };
  user?: { id: string; username: string };
  data?: { name: string; options?: { name: string; value: string | number | boolean }[] };
}

export function userOf(i: Interaction): { id: string; username: string } | undefined {
  return i.member?.user ?? i.user;
}

export function option<T extends string | number | boolean>(i: Interaction, name: string): T | undefined {
  return i.data?.options?.find((o) => o.name === name)?.value as T | undefined;
}

const API = "https://discord.com/api/v10";

/** Edit the original (deferred) response. Uses only the short-lived interaction token. */
export async function editOriginal(appId: string, token: string, content: string): Promise<void> {
  await webhook(`${API}/webhooks/${appId}/${token}/messages/@original`, "PATCH", content);
}

/** New follow-up message (pings the mentioned user). */
export async function followUp(appId: string, token: string, content: string, mentionUserIds: string[] = [],
  ephemeral = false): Promise<void> {
  await webhook(`${API}/webhooks/${appId}/${token}`, "POST", content, mentionUserIds, ephemeral);
}

async function webhook(url: string, method: string, content: string, mention: string[] = [], ephemeral = false) {
  const body = JSON.stringify({ content, allowed_mentions: { users: mention }, flags: ephemeral ? EPHEMERAL : 0 });
  for (let i = 0; i < 3; i++) {
    const r = await fetch(url, { method, headers: { "Content-Type": "application/json" }, body,
      signal: AbortSignal.timeout(10_000) });
    if (r.ok) return;
    if (r.status === 429) {
      const retry = Number((await r.json().catch(() => ({}))).retry_after ?? 1);
      await new Promise((res) => setTimeout(res, Math.min(retry, 5) * 1000));
      continue;
    }
    if (r.status >= 500) continue;
    // never include the URL (contains the interaction token) in errors/logs
    throw new Error(`discord webhook ${method} failed: ${r.status}`);
  }
  throw new Error(`discord webhook ${method} failed after retries`);
}
