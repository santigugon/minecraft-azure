import { test } from "node:test";
import assert from "node:assert/strict";
import { generateKeyPairSync, sign } from "node:crypto";
import { setSettings, type Settings } from "../src/lib/config";
import { verifySignature, type Interaction } from "../src/lib/discord";
import { accrue, emptyMonth, estimateCostUsd, extend, newCostAlerts, remaining, splitByDay, type Cursor, type MonthLedger } from "../src/lib/ledger";
import { decide, initialState, type ControlState, type Heartbeat } from "../src/lib/state";
import { authorize } from "../src/functions/interactions";

const ceil = { dailyHours: 6, sessionHours: 6, monthlyHours: 180, hardMonthlyHours: 190 };
const limits = { dailyHours: 6, sessionHours: 6, monthlyHours: 180 };

// ───────── signature ─────────
test("signature: valid, tampered body, stale timestamp, garbage", () => {
  const { publicKey, privateKey } = generateKeyPairSync("ed25519");
  const pubHex = publicKey.export({ format: "der", type: "spki" }).subarray(12).toString("hex");
  const body = Buffer.from('{"type":1}');
  const ts = String(Math.floor(Date.now() / 1000));
  const sig = sign(null, Buffer.concat([Buffer.from(ts), body]), privateKey).toString("hex");
  assert.equal(verifySignature(pubHex, sig, ts, body), true);
  assert.equal(verifySignature(pubHex, sig, ts, Buffer.from('{"type":1} ')), false, "raw bytes must match exactly");
  assert.equal(verifySignature(pubHex, sig, String(Number(ts) - 1000), body), false, "replayed old timestamp");
  assert.equal(verifySignature(pubHex, "zz", ts, body), false);
  assert.equal(verifySignature(pubHex, null, ts, body), false);
});

// ───────── authorization ─────────
test("authorization: guild, owner-only commands, roles", () => {
  setSettings({ discordAppId: "app", discordPublicKey: "00", guildId: "G", ownerIds: ["OWNER"], playRoleIds: ["R1"],
    storageAccount: "x", identityClientId: "x", vmResourceId: "x", mcAddress: "x",
    containers: { control: "c", vmcontrol: "v", vmreport: "r", releases: "rel", clientpacks: "cp" }, jobsQueue: "jobs",
    ceilings: ceil, startTimeoutMinutes: 25 } as Settings);
  const mk = (guild: string, user: string, roles: string[]) =>
    ({ id: "1", application_id: "app", type: 2, token: "t", guild_id: guild, member: { roles, user: { id: user, username: "u" } } }) as Interaction;
  assert.match(authorize(mk("OTHER", "OWNER", []), "play")!, /POMOS/);
  assert.equal(authorize(mk("G", "OWNER", []), "stop"), null);
  assert.match(authorize(mk("G", "FRIEND", ["R1"]), "stop")!, /sangugon/);
  assert.equal(authorize(mk("G", "FRIEND", ["R1"]), "play"), null);
  assert.match(authorize(mk("G", "FRIEND", ["R2"]), "play")!, /rol/);
  assert.equal(authorize(mk("G", "OWNER", []), "play"), null);
  setSettings(undefined);
});

// ───────── ledger ─────────
test("splitByDay splits exactly at UTC midnight and month end", () => {
  const segs = splitByDay(new Date("2026-12-31T23:30:00Z"), new Date("2027-01-01T00:45:00Z"));
  assert.deepEqual(segs, [
    { day: "2026-12-31", month: "2026-12", seconds: 1800 },
    { day: "2027-01-01", month: "2027-01", seconds: 2700 },
  ]);
});

test("accrue: month rollover, both-ends billable rule, session reset", () => {
  const months = new Map<string, MonthLedger>();
  let cursor: Cursor = { lastTick: "2026-12-31T23:59:00Z", lastBillable: true, sessionId: "s1", sessionSeconds: 3600 };
  ({ cursor } = accrue(months, cursor, new Date("2027-01-01T00:01:00Z"), true, "s1"));
  assert.equal(months.get("2026-12")!.days["2026-12-31"], 60);
  assert.equal(months.get("2027-01")!.days["2027-01-01"], 60);
  assert.equal(cursor.sessionSeconds, 3720);
  // VM deallocated between ticks: the transition minute still counts (conservative)
  ({ cursor } = accrue(months, cursor, new Date("2027-01-01T00:02:00Z"), false, null));
  assert.equal(months.get("2027-01")!.totalSeconds, 120);
  assert.equal(cursor.sessionSeconds, 0, "session ended");
  // off → off: nothing accrues
  ({ cursor } = accrue(months, cursor, new Date("2027-01-01T05:00:00Z"), false, null));
  assert.equal(months.get("2027-01")!.totalSeconds, 120);
  // missed ticks while running are still counted in full (watchdog outage)
  cursor = { ...cursor, lastBillable: true };
  ({ cursor } = accrue(months, cursor, new Date("2027-01-01T07:00:00Z"), true, "s2"));
  assert.equal(months.get("2027-01")!.totalSeconds, 120 + 7200);
});

test("remaining: daily/session/monthly caps; repeated /play cannot reset usage", () => {
  const now = new Date("2026-12-10T20:00:00Z");
  const m = emptyMonth("2026-12");
  m.days["2026-12-10"] = 5.5 * 3600;
  m.totalSeconds = 100 * 3600;
  const cursor: Cursor = { lastTick: now.toISOString(), lastBillable: true, sessionId: "s1", sessionSeconds: 2 * 3600 };
  const r = remaining(m, cursor, limits, ceil, now, "s1");
  assert.equal(r.dailySeconds, 1800);
  assert.equal(r.sessionSeconds, 4 * 3600);
  assert.equal(r.minSeconds, 1800);
  // a new session the same day still sees today's usage
  const r2 = remaining(m, cursor, limits, ceil, now, "s2");
  assert.equal(r2.minSeconds, 1800);
  // monthly exhausted
  m.totalSeconds = 180 * 3600;
  assert.ok(remaining(m, cursor, limits, ceil, now, "s1").minSeconds <= 0);
});

test("owner extension is bounded by the hard monthly ceiling", () => {
  const now = new Date("2026-12-10T20:00:00Z");
  const m = emptyMonth("2026-12");
  assert.equal(extend(m, limits, ceil, now, "s1", 3).ok, true);
  assert.equal(extend(m, limits, ceil, now, "s1", 3).ok, true);
  assert.equal(extend(m, limits, ceil, now, "s1", 3).ok, true);
  const r = extend(m, limits, ceil, now, "s1", 3); // 180 + 12 > 190
  assert.equal(r.ok, false);
  assert.equal(extend(m, limits, ceil, now, "s1", 5).ok, false);
  const rem = remaining(m, { lastTick: null, lastBillable: false, sessionId: "s1", sessionSeconds: 0 }, limits, ceil, now, "s1");
  assert.equal(rem.caps.monthly, 189);
  assert.equal(rem.caps.daily, 15);
});

// ───────── state machine ─────────
const T0 = new Date("2026-12-10T20:00:00Z");
const at = (min: number) => new Date(T0.getTime() + min * 60_000);
const starting = (): ControlState => ({ ...initialState(), status: "starting", sessionId: "s1", sessionStartedAt: T0.toISOString(),
  lastTransitionAt: T0.toISOString() });
const hb = (min: number, phase: string, extra: Partial<Heartbeat> = {}): Heartbeat =>
  ({ ts: at(min).toISOString(), boot_time: at(1).toISOString(), phase, ...extra });

test("decide: VM running ≠ Minecraft ready; ready triggers notification once", () => {
  let d = decide(starting(), "running", hb(2, "starting_minecraft"), at(2), 3600, 25);
  assert.equal(d.next.status, "starting");
  assert.equal(d.actions.length, 0);
  d = decide(d.next, "running", hb(4, "ready"), at(4), 3600, 25);
  assert.equal(d.next.status, "ready");
  assert.deepEqual(d.actions, [{ kind: "notify", outcome: "ready", detail: "" }]);
  d = decide(d.next, "running", hb(5, "idle_countdown"), at(5), 3600, 25);
  assert.equal(d.actions.length, 0);
});

test("decide: heartbeat from a previous boot is ignored", () => {
  const old: Heartbeat = { ts: at(0).toISOString(), boot_time: "2026-12-09T10:00:00Z", phase: "ready" };
  const d = decide(starting(), "running", old, at(1), 3600, 25);
  assert.equal(d.next.status, "starting");
});

test("decide: start timeout → failed + emergency deallocate + notify", () => {
  const d = decide(starting(), "running", hb(10, "starting_minecraft"), at(26), 3600, 25);
  assert.equal(d.next.status, "failed");
  assert.ok(d.actions.some((a) => a.kind === "deallocate" && a.emergency));
  assert.ok(d.actions.some((a) => a.kind === "notify" && a.outcome === "failed"));
});

test("decide: stale heartbeat while ready → emergency deallocate, not repeated every tick", () => {
  const ready = { ...starting(), status: "ready" as const };
  const d = decide(ready, "running", hb(5, "ready"), at(12), 3600, 25);
  assert.equal(d.next.status, "failed");
  assert.ok(d.actions.some((a) => a.kind === "deallocate"));
  const d2 = decide(d.next, "running", hb(5, "ready"), at(13), 3600, 25);
  assert.equal(d2.actions.filter((a) => a.kind === "deallocate").length, 0);
  const d3 = decide(d.next, "running", hb(5, "ready"), at(18), 3600, 25);
  assert.equal(d3.actions.filter((a) => a.kind === "deallocate").length, 1);
});

test("decide: late /play during shutdown restarts after deallocation (not lost)", () => {
  const stopping = { ...starting(), status: "stopping" as const, pendingRestart: true };
  let d = decide(stopping, "deallocating", hb(30, "deallocating"), at(31), 3600, 25);
  assert.equal(d.actions.length, 0);
  d = decide(d.next, "deallocated", hb(30, "deallocating", { stop_reason: "idle", clean_save: true, backup: { ok: true } }), at(32), 3600, 25);
  assert.equal(d.next.status, "starting");
  assert.ok(d.next.sessionId && d.next.sessionId !== "s1", "new session");
  assert.deepEqual(d.actions, [{ kind: "start" }]);
  assert.equal(d.next.lastSession?.reason, "idle");
  assert.equal(d.next.lastSession?.cleanSave, true);
});

test("decide: queued restart refused when limit exhausted", () => {
  const stopping = { ...starting(), status: "stopping" as const, pendingRestart: true };
  const d = decide(stopping, "deallocated", null, at(32), 60, 25);
  assert.equal(d.next.status, "off");
  assert.ok(d.actions.some((a) => a.kind === "notify" && a.outcome === "failed"));
  assert.ok(!d.actions.some((a) => a.kind === "start"));
});

test("decide: runtime limit far exceeded → emergency deallocate; stopped-but-allocated → deallocate", () => {
  const ready = { ...starting(), status: "ready" as const };
  const d = decide(ready, "running", hb(60, "ready"), at(60), -11 * 60, 25);
  assert.ok(d.actions.some((a) => a.kind === "deallocate"));
  const d2 = decide(ready, "stopped", hb(60, "ready"), at(60), 3600, 25);
  assert.ok(d2.actions.some((a) => a.kind === "deallocate"));
});

test("decide: VM started outside the bot still opens a limited session", () => {
  const d = decide(initialState(), "running", null, at(0), 3600, 25);
  assert.equal(d.next.status, "starting");
  assert.ok(d.next.sessionId);
});

test("cost estimate + one alert per level per month", () => {
  const m = emptyMonth("2026-12");
  m.totalSeconds = 150 * 3600;
  const est = estimateCostUsd(m, new Date("2026-12-31T23:59:59Z"), 0.546, 20);
  assert.ok(Math.abs(est - (150 * 0.546 + 20)) < 0.01);
  assert.deepEqual(newCostAlerts(m, est, [100, 125, 140]), [100]);
  m.alertsSent = [100];
  assert.deepEqual(newCostAlerts(m, 126, [100, 125, 140]), [125]);
  assert.deepEqual(newCostAlerts(m, 99, [100, 125, 140]), []);
});

test("cost estimate: fixed costs only from the creation date", () => {
  const m = emptyMonth("2026-12");
  m.totalSeconds = 1.37 * 3600;
  const since = new Date("2026-12-11T04:20:00Z");
  const est = estimateCostUsd(m, new Date("2026-12-11T07:00:00Z"), 0.546, 20, since);
  assert.ok(est < 1, `expected < $1, got ${est}`);
  // without a creation date the whole month-to-date is prorated
  assert.ok(estimateCostUsd(m, new Date("2026-12-11T07:00:00Z"), 0.546, 20) > 6);
});
