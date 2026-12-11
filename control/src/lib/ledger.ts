// Authoritative UTC usage ledger (pure functions; persistence lives in control.ts).
//
// The watchdog is the only writer. Every minute it accrues the wall-clock time
// since the previous tick whenever the VM was billable (anything except
// "deallocated"), split exactly at UTC day boundaries, into one document per
// UTC month. Boot, updates, failed starts, tests and idle time all count.

export interface MonthLedger {
  month: string;                       // "2026-12"
  totalSeconds: number;
  days: Record<string, number>;        // "2026-12-10" -> seconds
  extensions: { monthlyHours: number; days: Record<string, number>; sessions: Record<string, number> };
  events: { at: string; what: string }[];
  alertsSent?: number[];
}

export interface Cursor {
  lastTick: string | null;
  lastBillable: boolean;
  sessionId: string | null;
  sessionSeconds: number;
}

export interface Limits { dailyHours: number; sessionHours: number; monthlyHours: number }
export interface Ceilings extends Limits { hardMonthlyHours: number }

export const emptyMonth = (month: string): MonthLedger =>
  ({ month, totalSeconds: 0, days: {}, extensions: { monthlyHours: 0, days: {}, sessions: {} }, events: [] });

export const monthOf = (d: Date) => d.toISOString().slice(0, 7);
export const dayOf = (d: Date) => d.toISOString().slice(0, 10);

/** Split [from, to) into pieces that never cross a UTC midnight. */
export function splitByDay(from: Date, to: Date): { day: string; month: string; seconds: number }[] {
  const out: { day: string; month: string; seconds: number }[] = [];
  let cur = from.getTime();
  const end = to.getTime();
  while (cur < end) {
    const d = new Date(cur);
    const nextMidnight = Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate() + 1);
    const stop = Math.min(nextMidnight, end);
    out.push({ day: dayOf(d), month: monthOf(d), seconds: (stop - cur) / 1000 });
    cur = stop;
  }
  return out;
}

/**
 * Accrue billable time into month ledgers. Counts the interval if the VM was
 * billable at either end (conservative: never under-counts a transition).
 * Returns the months that changed.
 */
export function accrue(months: Map<string, MonthLedger>, cursor: Cursor, now: Date, billableNow: boolean,
  sessionId: string | null): { cursor: Cursor; changed: Set<string> } {
  const changed = new Set<string>();
  const next: Cursor = { ...cursor };
  if (cursor.lastTick) {
    const from = new Date(cursor.lastTick);
    if (from < now && (cursor.lastBillable || billableNow)) {
      for (const seg of splitByDay(from, now)) {
        const m = months.get(seg.month) ?? emptyMonth(seg.month);
        m.totalSeconds += seg.seconds;
        m.days[seg.day] = (m.days[seg.day] ?? 0) + seg.seconds;
        months.set(seg.month, m);
        changed.add(seg.month);
        next.sessionSeconds += seg.seconds;
      }
    }
  }
  if (sessionId !== cursor.sessionId) {
    next.sessionId = sessionId;
    // time accrued just now belongs to the session that was running before
    next.sessionSeconds = 0;
  }
  next.lastTick = now.toISOString();
  next.lastBillable = billableNow;
  return { cursor: next, changed };
}

export interface Remaining {
  dailySeconds: number;
  sessionSeconds: number;
  monthlySeconds: number;
  minSeconds: number;
  usedToday: number;
  usedMonth: number;
  usedSession: number;
  caps: { daily: number; session: number; monthly: number };
}

export function effectiveLimits(cfg: Partial<Limits> | undefined, ceil: Ceilings): Limits {
  const pick = (v: number | undefined, c: number) => (typeof v === "number" && v > 0 ? Math.min(v, c) : c);
  return { dailyHours: pick(cfg?.dailyHours, ceil.dailyHours), sessionHours: pick(cfg?.sessionHours, ceil.sessionHours),
    monthlyHours: pick(cfg?.monthlyHours, ceil.monthlyHours) };
}

export function remaining(month: MonthLedger, cursor: Cursor, limits: Limits, ceil: Ceilings, now: Date,
  sessionId: string | null): Remaining {
  const today = dayOf(now);
  const ext = month.extensions;
  const monthlyCapH = Math.min(limits.monthlyHours + ext.monthlyHours, ceil.hardMonthlyHours);
  const dailyCapH = limits.dailyHours + (ext.days[today] ?? 0);
  const sessionCapH = limits.sessionHours + (sessionId ? ext.sessions[sessionId] ?? 0 : 0);
  const usedToday = month.days[today] ?? 0;
  const usedMonth = month.totalSeconds;
  const usedSession = sessionId && cursor.sessionId === sessionId ? cursor.sessionSeconds : 0;
  const r = {
    dailySeconds: dailyCapH * 3600 - usedToday,
    sessionSeconds: sessionCapH * 3600 - usedSession,
    monthlySeconds: monthlyCapH * 3600 - usedMonth,
  };
  return { ...r, minSeconds: Math.min(r.dailySeconds, r.sessionSeconds, r.monthlySeconds), usedToday, usedMonth,
    usedSession, caps: { daily: dailyCapH, session: sessionCapH, monthly: monthlyCapH } };
}

/** Owner extension: +hours for today, this session and this month, never past the hard monthly ceiling. */
export function extend(month: MonthLedger, limits: Limits, ceil: Ceilings, now: Date, sessionId: string | null,
  hours: number): { ok: boolean; reason?: string } {
  if (!Number.isInteger(hours) || hours < 1 || hours > 3) return { ok: false, reason: "tienen que ser 1, 2 o 3 horas" };
  const newMonthly = limits.monthlyHours + month.extensions.monthlyHours + hours;
  if (newMonthly > ceil.hardMonthlyHours) {
    return { ok: false, reason: `se pasaría del máximo de ${ceil.hardMonthlyHours} h al mes (para no acabarnos los créditos)` };
  }
  const today = dayOf(now);
  month.extensions.monthlyHours += hours;
  month.extensions.days[today] = (month.extensions.days[today] ?? 0) + hours;
  if (sessionId) month.extensions.sessions[sessionId] = (month.extensions.sessions[sessionId] ?? 0) + hours;
  month.events.push({ at: now.toISOString(), what: `owner extension +${hours}h` });
  if (month.events.length > 200) month.events.splice(0, month.events.length - 200);
  return { ok: true };
}

export function fmtDuration(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  return h > 0 ? `${h} h ${m} min` : `${m} min`;
}

/** Month-to-date spend estimate: billed VM hours x price + fixed costs prorated by elapsed time. */
export function estimateCostUsd(month: MonthLedger, now: Date, vmHourlyUsd: number, fixedMonthlyUsd: number,
  since?: Date): number {
  const y = Number(month.month.slice(0, 4));
  const m = Number(month.month.slice(5, 7));
  const monthStart = Date.UTC(y, m - 1, 1);
  const end = Date.UTC(y, m, 1);
  // fixed costs only accrue from when the resources were created
  const start = Math.max(monthStart, since && !Number.isNaN(since.getTime()) ? since.getTime() : monthStart);
  const frac = Math.min(1, Math.max(0, (now.getTime() - start) / (end - monthStart)));
  return (month.totalSeconds / 3600) * vmHourlyUsd + fixedMonthlyUsd * frac;
}

/** Alert levels newly crossed this month (each level fires once per month). */
export function newCostAlerts(month: MonthLedger, estimate: number, levels: number[]): number[] {
  const sent = new Set(month.alertsSent ?? []);
  return levels.filter((lvl) => estimate >= lvl && !sent.has(lvl)).sort((a, b) => a - b);
}
