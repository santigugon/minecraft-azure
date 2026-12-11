// Control-plane state machine (pure decision logic; I/O lives in control.ts).
import type { PowerState } from "./azure";

export type Status = "off" | "starting" | "ready" | "stopping" | "failed" | "maintenance";

export interface ControlState {
  status: Status;
  sessionId: string | null;
  sessionStartedAt: string | null;
  lastTransitionAt: string;
  pendingRestart: boolean;
  failure: string | null;
  stopRequestedAt: string | null;
  lastEmergencyAt: string | null;
  lastSession: { id: string | null; endedAt: string; reason?: string; cleanSave?: boolean; backupOk?: boolean } | null;
}

export interface Heartbeat {
  ts?: string;
  boot_time?: string;
  phase?: string;
  players?: number;
  player_names?: string[];
  release?: string;
  pending_release?: string | null;
  update_status?: string;
  minecraft?: string;
  stop_reason?: string;
  stop_started?: string;
  clean_save?: boolean;
  backup?: { ok?: boolean; name?: string };
  error?: string;
  idle_seconds?: number;
  idle_threshold_seconds?: number;
  query_error?: string | null;
}

export const initialState = (): ControlState => ({
  status: "off", sessionId: null, sessionStartedAt: null, lastTransitionAt: new Date(0).toISOString(),
  pendingRestart: false, failure: null, stopRequestedAt: null, lastEmergencyAt: null, lastSession: null,
});

export type Action =
  | { kind: "start" }
  | { kind: "deallocate"; reason: string; emergency: boolean }
  | { kind: "notify"; outcome: "ready" | "failed"; detail: string };

export const READY_PHASES = new Set(["ready", "idle_countdown", "shutdown_intent"]);
export const STOPPING_PHASES = new Set(["stopping", "backing_up", "deallocating"]);
export const MIN_START_SECONDS = 20 * 60;
const HB_STALE_MS = 6 * 60_000;
const STOP_MAX_MS = 35 * 60_000;
const STOP_REQUEST_MAX_MS = 12 * 60_000;
const LIMIT_GRACE_MS = 10 * 60_000;
const EMERGENCY_REPEAT_MS = 5 * 60_000;

export const newSessionId = (now: Date) => `s-${now.toISOString().replace(/[-:.TZ]/g, "").slice(0, 14)}`;

/** Heartbeat belongs to the current session (VM booted after the session began). */
export function hbForSession(hb: Heartbeat | null, s: ControlState): boolean {
  if (!hb?.boot_time || !s.sessionStartedAt) return false;
  return Date.parse(hb.boot_time) >= Date.parse(s.sessionStartedAt) - 120_000;
}

export function hbFresh(hb: Heartbeat | null, now: Date): boolean {
  return !!hb?.ts && now.getTime() - Date.parse(hb.ts) < HB_STALE_MS;
}

function transition(s: ControlState, status: Status, now: Date): void {
  if (s.status !== status) {
    s.status = status;
    s.lastTransitionAt = now.toISOString();
  }
}

/**
 * One watchdog decision. Pure: given the current state and observations,
 * return the next state and the actions to perform.
 */
export function decide(prev: ControlState, power: PowerState, hb: Heartbeat | null, now: Date,
  remainingSeconds: number, startTimeoutMinutes: number): { next: ControlState; actions: Action[] } {
  const s: ControlState = structuredClone(prev);
  const actions: Action[] = [];
  const t = now.getTime();
  const emergency = (reason: string) => {
    if (!s.lastEmergencyAt || t - Date.parse(s.lastEmergencyAt) > EMERGENCY_REPEAT_MS) {
      actions.push({ kind: "deallocate", reason, emergency: true });
      s.lastEmergencyAt = now.toISOString();
    }
  };

  if (power === "deallocated") {
    if (s.status !== "off") {
      const wasStarting = s.status === "starting";
      const mine = hbForSession(hb, s);
      s.lastSession = { id: s.sessionId, endedAt: now.toISOString(), reason: mine ? hb?.stop_reason : s.failure ?? undefined,
        cleanSave: mine ? hb?.clean_save : undefined, backupOk: mine ? hb?.backup?.ok : undefined };
      if (wasStarting) actions.push({ kind: "notify", outcome: "failed", detail: s.failure ?? "the server stopped before it was ready" });
      transition(s, "off", now);
      s.stopRequestedAt = null;
      s.sessionId = null;
      s.sessionStartedAt = null;
    }
    if (s.pendingRestart) {
      s.pendingRestart = false;
      if (remainingSeconds >= MIN_START_SECONDS) {
        actions.push({ kind: "start" });
        s.sessionId = newSessionId(now);
        s.sessionStartedAt = now.toISOString();
        s.failure = null;
        transition(s, "starting", now);
      } else {
        actions.push({ kind: "notify", outcome: "failed", detail: "the play-time limit was reached" });
      }
    }
    return { next: s, actions };
  }

  if (power === "stopped") {
    // OS shut down but still allocated → still billed. Finish the job.
    emergency("VM stopped but still allocated");
    return { next: s, actions };
  }

  if (power === "deallocating") {
    if (s.status !== "off") transition(s, "stopping", now);
    return { next: s, actions };
  }

  // running / starting / stopping (OS-level) / unknown → billable
  if (s.status === "off") {
    // started outside our control (or our start just landed): open a session so it is limited too
    s.sessionId = newSessionId(now);
    s.sessionStartedAt = now.toISOString();
    s.failure = null;
    transition(s, "starting", now);
  }
  const mine = hbForSession(hb, s);
  const fresh = mine && hbFresh(hb, now);
  const phase = mine ? hb?.phase : undefined;

  if (fresh && phase && READY_PHASES.has(phase)) {
    if (s.status === "starting") actions.push({ kind: "notify", outcome: "ready", detail: "" });
    if (s.status !== "stopping") transition(s, "ready", now);
  } else if (mine && phase && STOPPING_PHASES.has(phase)) {
    transition(s, "stopping", now);
    const since = Date.parse(hb?.stop_started ?? s.lastTransitionAt);
    if (t - since > STOP_MAX_MS) emergency("shutdown did not finish in time");
  } else if (mine && phase === "failed") {
    if (s.status !== "failed") {
      s.failure = hb?.error ?? "server failed";
      if (s.status === "starting") actions.push({ kind: "notify", outcome: "failed", detail: s.failure });
      transition(s, "failed", now);
    }
  }

  if (s.status === "starting" && s.sessionStartedAt &&
      t - Date.parse(s.sessionStartedAt) > startTimeoutMinutes * 60_000) {
    s.failure = "the server did not become ready in time";
    actions.push({ kind: "notify", outcome: "failed", detail: s.failure });
    transition(s, "failed", now);
    emergency("start timeout");
  }
  if (s.status === "ready" && !fresh) {
    s.failure = "the server stopped reporting (crash or hang)";
    transition(s, "failed", now);
    emergency("stale heartbeat");
  }
  // Any failed-but-still-billed VM: give the agent 3 min to shut down itself, then
  // keep retrying the deallocation (rate-limited) until Azure reports it off.
  if (s.status === "failed" && !(mine && phase && STOPPING_PHASES.has(phase)) &&
      t - Date.parse(s.lastTransitionAt) > 3 * 60_000) {
    emergency(`server failed: ${s.failure}`);
  }
  if (remainingSeconds * 1000 < -LIMIT_GRACE_MS) emergency("runtime limit exceeded");
  if (s.stopRequestedAt && t - Date.parse(s.stopRequestedAt) > STOP_REQUEST_MAX_MS) emergency("owner stop not honoured");
  return { next: s, actions };
}
