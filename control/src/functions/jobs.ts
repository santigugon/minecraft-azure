// Queue worker: executes deferred Discord commands and readiness checks.
// Queue retries (maxDequeueCount=5 → poison queue) make the hand-off durable.
import { app, type InvocationContext } from "@azure/functions";
import { settings } from "../lib/config";
import { editOriginal } from "../lib/discord";
import { handleCheck, handleExtend, handlePack, handlePlay, handleStatus, handleStop } from "../lib/control";

interface CommandJob { type: "command"; command: string; interactionId: string; token: string; userId: string; hours?: number }
interface CheckJob { type: "check" }

export async function jobs(message: unknown, ctx: InvocationContext): Promise<void> {
  const job = message as CommandJob | CheckJob;
  const log = (m: string) => ctx.log(m);
  if (job.type === "check") return handleCheck(log);
  if (job.type !== "command") return;
  const appId = settings().discordAppId;
  try {
    switch (job.command) {
      case "play": return await handlePlay(appId, job.token, job.interactionId, job.userId, log);
      case "status": return await handleStatus(appId, job.token);
      case "pack": return await handlePack(appId, job.token);
      case "stop": return await handleStop(appId, job.token, job.userId, log);
      case "extend": return await handleExtend(appId, job.token, Number(job.hours ?? 1), log);
    }
  } catch (e) {
    ctx.error(`job ${job.command} interaction=${job.interactionId} failed: ${(e as Error).message}`);
    if ((ctx.triggerMetadata?.dequeueCount as number | undefined ?? 1) >= 3) {
      await editOriginal(appId, job.token, "❌ Something went wrong. Please try again in a minute.").catch(() => undefined);
      return;
    }
    throw e; // let the queue retry
  }
}

app.storageQueue("jobs", {
  queueName: "jobs",
  connection: "AzureWebJobsStorage",
  handler: jobs,
});
