// Independent timer: usage ledger, limits, crash/stale/failed-boot handling,
// terminal-state verification after self-deallocation, queued restarts.
import { app, type InvocationContext, type Timer } from "@azure/functions";
import { watchdogTick } from "../lib/control";

export async function watchdog(_t: Timer, ctx: InvocationContext): Promise<void> {
  await watchdogTick((m) => ctx.log(m));
}

app.timer("watchdog", {
  schedule: "0 */1 * * * *",
  runOnStartup: false,
  useMonitor: true,
  handler: watchdog,
});
