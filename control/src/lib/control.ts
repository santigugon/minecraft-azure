// Control-plane operations: /play, /status, /pack, /stop, /extend, readiness
// checks and the watchdog tick. All persistent state lives in Blob Storage.
import {
  blobReadSas, deleteBlob, enqueue, getJson, listBlobs, putJson, updateJson, vmDeallocate, vmPowerState, vmStart,
  type PowerState,
} from "./azure";
import { settings } from "./config";
import { T } from "../texts";
import { editOriginal, followUp } from "./discord";
import {
  accrue, emptyMonth, effectiveLimits, estimateCostUsd, extend, fmtDuration, monthOf, newCostAlerts, remaining, type Cursor, type Limits,
  type MonthLedger,
} from "./ledger";
import {
  decide, hbForSession, hbFresh, initialState, MIN_START_SECONDS, newSessionId, READY_PHASES, STOPPING_PHASES,
  type Action, type ControlState, type Heartbeat,
} from "./state";

const STATE_BLOB = "state.json";
const CURSOR_BLOB = "ledger/cursor.json";
const monthBlob = (m: string) => `ledger/${m}.json`;
const WAITER_TTL_MS = 14 * 60_000; // Discord interaction tokens live 15 minutes

export interface Waiter { interactionToken: string; userId: string; sessionId: string | null; createdAt: string }
export interface Pointer {
  release_id: string;
  minecraft: string;
  loader: { type: string; version: string };
  client_pack: { filename: string; sha256: string };
  client_mods: { title: string; version_number: string; install_server: boolean }[];
  modpack?: { project: string; version: string; name: string; source?: string } | null;
  /** true when client_pack is the POMOS add-on (extra CurseForge mods on top of the modpack) */
  client_addon?: boolean;
  limits?: { daily_hours: number; session_hours: number; monthly_hours: number };
  published_at?: string;
  world_affecting?: boolean;
  client_update_required?: boolean;
}
type Log = (msg: string) => void;

const C = () => settings().containers;

async function readState(): Promise<ControlState> {
  return (await getJson<ControlState>(C().control, STATE_BLOB))?.data ?? initialState();
}
async function readHeartbeat(): Promise<Heartbeat | null> {
  return (await getJson<Heartbeat>(C().vmreport, "heartbeat.json"))?.data ?? null;
}
export async function readPointer(): Promise<Pointer | null> {
  return (await getJson<Pointer>(C().releases, "pointers/desired.json"))?.data ?? null;
}
async function readCursor(): Promise<Cursor> {
  return (await getJson<Cursor>(C().control, CURSOR_BLOB))?.data ??
    { lastTick: null, lastBillable: false, sessionId: null, sessionSeconds: 0 };
}
async function readMonth(m: string): Promise<MonthLedger> {
  return (await getJson<MonthLedger>(C().control, monthBlob(m)))?.data ?? emptyMonth(m);
}

function limitsFrom(p: Pointer | null): Limits {
  const l = p?.limits;
  return effectiveLimits(l ? { dailyHours: l.daily_hours, sessionHours: l.session_hours, monthlyHours: l.monthly_hours }
    : undefined, settings().ceilings);
}

async function currentRemaining(now: Date, sessionId: string | null) {
  const [month, cursor, pointer] = await Promise.all([readMonth(monthOf(now)), readCursor(), readPointer()]);
  return { r: remaining(month, cursor, limitsFrom(pointer), settings().ceilings, now, sessionId), pointer };
}

async function setDirectives(patch: Record<string, unknown>): Promise<void> {
  await updateJson<Record<string, unknown>>(C().vmcontrol, "directives.json", {}, (d) => ({
    ...d, ...patch, updated_at: new Date().toISOString(),
  }));
}

const address = () => settings().mcAddress;

// ─────────────────────────────── /play ──────────────────────────────────────
export async function handlePlay(appId: string, token: string, interactionId: string, userId: string, log: Log) {
  const now = new Date();
  const [power, hb, st] = await Promise.all([vmPowerState(), readHeartbeat(), readState()]);
  const { r } = await currentRemaining(now, st.sessionId);

  const stoppingNow = (hb && hbForSession(hb, st) && hb.phase && STOPPING_PHASES.has(hb.phase)) ||
    power.power === "deallocating" || st.status === "stopping";

  if (r.minSeconds < MIN_START_SECONDS && (power.power === "deallocated" || stoppingNow)) {
    await editOriginal(appId, token, T.playOutOfTime(resetText(now, r)));
    return;
  }

  let doStart = false;
  const next = await updateJson<ControlState>(C().control, STATE_BLOB, initialState(), (s) => {
    doStart = false;
    if (stoppingNow) {
      s.pendingRestart = true;
      return s;
    }
    if (power.power === "deallocated" && (s.status === "off" || s.status === "failed" || s.status === "stopping")) {
      s.status = "starting";
      s.sessionId = newSessionId(now);
      s.sessionStartedAt = now.toISOString();
      s.lastTransitionAt = now.toISOString();
      s.failure = null;
      s.pendingRestart = false;
      s.stopRequestedAt = null;
      doStart = true;
      return s;
    }
    if (s.status === "failed" && power.power !== "deallocated") {
      // still being torn down; restart once it is deallocated
      s.pendingRestart = true;
      return s;
    }
    return undefined; // starting / ready: nothing to change
  });

  await setDirectives({ play_requested_at: now.toISOString(), session_id: next.sessionId });

  if (doStart) {
    try {
      await vmStart();
      log(`play: start requested session=${next.sessionId} by=${userId}`);
    } catch (e) {
      await updateJson<ControlState>(C().control, STATE_BLOB, initialState(), (s) =>
        s.sessionId === next.sessionId ? { ...s, status: "failed", failure: "Azure no dejó prender la máquina" } : undefined);
      log(`play: start failed ${(e as Error).message}`);
      await editOriginal(appId, token, T.playAzureError());
      return;
    }
  }

  const ready = next.status === "ready" && hb && hbFresh(hb, now) && hb.phase && READY_PHASES.has(hb.phase);
  if (ready && !stoppingNow) {
    await editOriginal(appId, token, T.playAlreadyRunning(address(), hb?.players ?? 0, fmtDuration(r.minSeconds)));
    return;
  }
  const waiter: Waiter = { interactionToken: token, userId, sessionId: next.sessionId, createdAt: now.toISOString() };
  await putJson(C().control, `waiters/${interactionId}.json`, waiter);
  const msg = stoppingNow || next.pendingRestart ? T.playShuttingDown()
    : doStart ? T.playStarting() : T.playAlreadyStarting();
  await editOriginal(appId, token, msg);
  await enqueue(settings().jobsQueue, { type: "check" }, 20);
}

/** When the binding limit resets: next UTC midnight, or the 1st of next month. */
export function resetText(now: Date, r: { dailySeconds: number; monthlySeconds: number }): string {
  const monthly = r.monthlySeconds < MIN_START_SECONDS;
  const at = monthly
    ? new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth() + 1, 1))
    : new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate() + 1));
  const local = at.toLocaleString("es-MX", { timeZone: "America/Mexico_City", weekday: "long", day: "numeric",
    month: "long", hour: "2-digit", minute: "2-digit" });
  return `${local} (hora CDMX)`;
}

// ─────────────────────────────── waiters / readiness ────────────────────────
export async function notifyWaiters(log: Log): Promise<{ pending: number }> {
  const now = new Date();
  const [names, st, hb] = await Promise.all([listBlobs(C().control, "waiters/"), readState(), readHeartbeat()]);
  const s = settings();
  let pending = 0;
  for (const name of names) {
    const w = (await getJson<Waiter>(C().control, name))?.data;
    if (!w) continue;
    const age = now.getTime() - Date.parse(w.createdAt);
    const sameSession = st.sessionId !== null && (w.sessionId === st.sessionId || w.sessionId === null ||
      Date.parse(w.createdAt) <= Date.parse(st.sessionStartedAt ?? w.createdAt) + 60_000);
    const isReady = st.status === "ready" && hb && hbFresh(hb, now) && hb.phase && READY_PHASES.has(hb.phase);
    let message: string | null = null;
    if (isReady && sameSession) {
      const note = hb?.update_status?.startsWith("applied") && hb.release ? T.readyUpdateNote(hb.release, hb.minecraft) : "";
      message = T.readyPing(w.userId, address(), note);
    } else if (st.status === "failed" || (st.status === "off" && !st.pendingRestart && age > 90_000)) {
      message = T.startFailed(w.userId, st.failure ?? st.lastSession?.reason ?? "quién sabe qué pasó");
    } else if (age > WAITER_TTL_MS) {
      message = T.tooSlow(w.userId);
    }
    if (!message) {
      pending++;
      continue;
    }
    await deleteBlob(C().control, name); // claim first: never notify twice, token deleted promptly
    try {
      await followUp(s.discordAppId, w.interactionToken, message, [w.userId]);
    } catch (e) {
      log(`notify failed for waiter ${name.split("/")[1]}: ${(e as Error).message}`);
    }
  }
  return { pending };
}

export async function handleCheck(log: Log): Promise<void> {
  const now = new Date();
  // Fast path for readiness between watchdog ticks.
  const [hb, st] = await Promise.all([readHeartbeat(), readState()]);
  if (st.status === "starting" && hb && hbForSession(hb, st) && hbFresh(hb, now) && hb.phase && READY_PHASES.has(hb.phase)) {
    await updateJson<ControlState>(C().control, STATE_BLOB, initialState(), (s) =>
      s.status === "starting" && s.sessionId === st.sessionId ? { ...s, status: "ready", lastTransitionAt: now.toISOString() } : undefined);
  }
  const { pending } = await notifyWaiters(log);
  if (pending > 0) await enqueue(settings().jobsQueue, { type: "check" }, 15);
}

// ─────────────────────────────── /status ────────────────────────────────────
export async function handleStatus(appId: string, token: string): Promise<void> {
  const now = new Date();
  const [power, hb, st] = await Promise.all([vmPowerState(), readHeartbeat(), readState()]);
  const { r, pointer } = await currentRemaining(now, st.sessionId);
  const mine = hb && hbForSession(hb, st) && hbFresh(hb, now);
  const L = T.statusLabels;
  const lines: string[] = [T.statusTitle()];
  lines.push(`**${L.vm}:** ${T.statusVm[power.power] ?? power.power}`);
  if (power.power === "deallocated") {
    lines.push(`**${L.minecraft}:** ${T.statusMinecraftOff()}`);
  } else {
    lines.push(`**${L.minecraft}:** ${mine ? T.phases[hb!.phase ?? ""] ?? hb!.phase : st.status === "starting" ? T.statusWaitingVm : T.statusNoReport}`);
    if (mine && hb!.players !== undefined) {
      lines.push(`**${L.players}:** ${hb!.players}${hb!.player_names?.length ? ` (${hb!.player_names.join(", ")})` : ""}`);
    }
    if (mine && hb!.phase === "idle_countdown" && hb!.idle_threshold_seconds) {
      lines.push(`**${L.autoOff}:** ${T.statusAutoOff(fmtDuration(hb!.idle_threshold_seconds - (hb!.idle_seconds ?? 0)))}`);
    }
    lines.push(`**${L.address}:** ${address()}`);
  }
  if (st.pendingRestart) lines.push(`**${L.restartQueued}:** ${T.statusRestartQueued}`);
  if (st.status === "failed" && st.failure) lines.push(`**${L.lastProblem}:** ${st.failure}`);
  const running = mine ? hb!.release : undefined;
  lines.push(`**${L.release}:** ${running ?? "—"}${pointer && pointer.release_id !== running ? ` · ${L.pending}: ${pointer.release_id}` : ""}` +
    ` · Minecraft ${pointer?.minecraft ?? "?"}`);
  if (hb?.update_status && mine) lines.push(`**${L.update}:** ${hb.update_status}`);
  lines.push(`**${L.timeLeft}:** ${T.statusTimeLeft(fmtDuration(r.minSeconds), fmtDuration(r.dailySeconds), r.caps.daily,
    fmtDuration(r.sessionSeconds), r.caps.session, fmtDuration(r.monthlySeconds), r.caps.monthly)}`);
  {
    const month = await readMonth(monthOf(now));
    const cost = settings().cost;
    lines.push(`**${L.spend}:** ${T.statusSpend(estimateCostUsd(month, now, cost.vmHourlyUsd, cost.fixedMonthlyUsd, cost.since).toFixed(0),
      (month.totalSeconds / 3600).toFixed(1))}`);
  }
  if (st.lastSession && power.power === "deallocated") {
    const ls = st.lastSession;
    lines.push(`**${L.lastShutdown}:** ${ls.endedAt.slice(0, 16).replace("T", " ")} UTC` +
      `${ls.reason ? ` (${ls.reason})` : ""}${ls.cleanSave === false ? T.statusUncleanSave : ""}` +
      `${ls.backupOk === false ? T.statusBackupFailed : ""}`);
  }
  await editOriginal(appId, token, lines.join("\n"));
}

// ─────────────────────────────── /pack ──────────────────────────────────────
export async function handlePack(appId: string, token: string): Promise<void> {
  const p = await readPointer();
  if (!p) {
    await editOriginal(appId, token, T.packNone());
    return;
  }
  if (p.modpack) {
    const cf = p.modpack.source === "curseforge";
    const addon = cf && p.client_addon
      ? await blobReadSas(C().clientpacks, `${p.release_id}/${p.client_pack.filename}`, 24)
      : undefined;
    await editOriginal(appId, token, T.packModpack(p.modpack.name,
      cf ? `https://www.curseforge.com/minecraft/modpacks/${p.modpack.project}/files/${p.modpack.version}`
         : `https://modrinth.com/modpack/${p.modpack.project}/version/${p.modpack.version}`,
      p.minecraft, address(), cf, addon));
    return;
  }
  const url = await blobReadSas(C().clientpacks, `${p.release_id}/${p.client_pack.filename}`, 24);
  const mods = p.client_mods.length
    ? p.client_mods.map((m) => `• ${m.title} ${m.version_number}${m.install_server ? "" : " (solo jugadores)"}`).join("\n")
    : T.packNoMods();
  await editOriginal(appId, token, T.pack(p.release_id, p.minecraft, `${p.loader.type} ${p.loader.version}`, url, mods, address()));
}

// ─────────────────────────────── /stop, /extend ─────────────────────────────
export async function handleStop(appId: string, token: string, userId: string, log: Log): Promise<void> {
  const now = new Date();
  const power = await vmPowerState();
  if (power.power === "deallocated") {
    await editOriginal(appId, token, T.stopAlreadyOff());
    return;
  }
  await updateJson<ControlState>(C().control, STATE_BLOB, initialState(), (s) => ({ ...s, stopRequestedAt: now.toISOString(),
    pendingRestart: false }));
  await setDirectives({ stop_requested_at: now.toISOString() });
  log(`stop requested by ${userId}`);
  await editOriginal(appId, token, T.stopRequested());
}

export async function handleExtend(appId: string, token: string, hours: number, log: Log): Promise<void> {
  const now = new Date();
  const [st, pointer] = await Promise.all([readState(), readPointer()]);
  let result: { ok: boolean; reason?: string } = { ok: false };
  await updateJson<MonthLedger>(C().control, monthBlob(monthOf(now)), emptyMonth(monthOf(now)), (m) => {
    result = extend(m, limitsFrom(pointer), settings().ceilings, now, st.sessionId, hours);
    return result.ok ? m : undefined;
  });
  if (!result.ok) {
    await editOriginal(appId, token, T.extendFail(result.reason ?? ""));
    return;
  }
  log(`extension +${hours}h`);
  const { r } = await currentRemaining(now, st.sessionId);
  await editOriginal(appId, token, T.extendOk(hours, fmtDuration(r.minSeconds)));
}

// ─────────────────────────────── watchdog ───────────────────────────────────
export async function watchdogTick(log: Log): Promise<void> {
  const now = new Date();
  let power: PowerState;
  try {
    power = (await vmPowerState()).power;
  } catch (e) {
    // Without a reliable power state we neither accrue nor act; the cursor
    // keeps the old lastTick so the gap is counted on the next good tick.
    log(`watchdog: power state unavailable: ${(e as Error).message}`);
    return;
  }
  const billable = power !== "deallocated";
  const [hb, cursor0, pointer] = await Promise.all([readHeartbeat(), readCursor(), readPointer()]);
  let st = await readState();

  // 1) ledger
  const months = new Map<string, MonthLedger>();
  const touched = new Set<string>([monthOf(now)]);
  if (cursor0.lastTick) touched.add(monthOf(new Date(cursor0.lastTick)));
  for (const m of touched) months.set(m, await readMonth(m));
  const { cursor, changed } = accrue(months, cursor0, now, billable, st.sessionId);
  for (const m of changed) {
    const target = months.get(m)!;
    // merge so a concurrent /extend is not lost: only totals/days are ours
    await updateJson<MonthLedger>(C().control, monthBlob(m), emptyMonth(m), (cur) =>
      ({ ...cur, totalSeconds: target.totalSeconds, days: target.days }));
  }
  await putJson(C().control, CURSOR_BLOB, cursor);
  const month = await readMonth(monthOf(now));
  // estimated spend alerts (no Cost Management API on this subscription type)
  const cost = settings().cost;
  const estimate = estimateCostUsd(month, now, cost.vmHourlyUsd, cost.fixedMonthlyUsd, cost.since);
  const crossed = newCostAlerts(month, estimate, cost.alertLevelsUsd);
  if (crossed.length) {
    for (const lvl of crossed) {
      log(`COST_ALERT level=${lvl} estimate=${estimate.toFixed(2)} month=${month.month} vm_hours=${(month.totalSeconds / 3600).toFixed(1)}`);
    }
    await updateJson<MonthLedger>(C().control, monthBlob(month.month), emptyMonth(month.month), (cur) =>
      ({ ...cur, alertsSent: [...new Set([...(cur.alertsSent ?? []), ...crossed])] }));
  }
  const rem = remaining(month, cursor, limitsFrom(pointer), settings().ceilings, now, st.sessionId);

  // 2) state machine (CAS so we never clobber a concurrent /play)
  let actions: Action[] = [];
  st = await updateJson<ControlState>(C().control, STATE_BLOB, initialState(), (cur) => {
    const d = decide(cur, power, hb, now, rem.minSeconds, settings().startTimeoutMinutes);
    actions = d.actions;
    return JSON.stringify(d.next) === JSON.stringify(cur) ? undefined : d.next;
  });

  // 3) directives for the VM agent: authoritative deadline
  if (billable && st.sessionId) {
    const deadline = new Date(now.getTime() + Math.max(0, rem.minSeconds) * 1000).toISOString().replace(/\.\d{3}Z$/, "Z");
    await setDirectives({ session_id: st.sessionId, deadline, remaining_seconds: Math.round(rem.minSeconds) });
  }

  // 4) act
  for (const a of actions) {
    try {
      if (a.kind === "start") {
        await setDirectives({ play_requested_at: now.toISOString(), stop_requested_at: null });
        await vmStart();
        log(`watchdog: restart after shutdown (session ${st.sessionId})`);
      } else if (a.kind === "deallocate") {
        log(`watchdog: ${a.emergency ? "EMERGENCY " : ""}deallocate — ${a.reason}. ` +
          "A clean save could not be confirmed by the watchdog; previous backups are preserved.");
        await vmDeallocate();
      }
    } catch (e) {
      log(`watchdog: action ${a.kind} failed: ${(e as Error).message}`);
    }
  }
  if (actions.some((a) => a.kind === "notify") || st.status === "ready" || st.status === "off" || st.status === "failed") {
    await notifyWaiters(log);
  }
}
