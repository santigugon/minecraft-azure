// HTTP endpoint for Discord interactions. Must answer within 3 seconds, so it
// only verifies, authorizes, de-duplicates, enqueues durable work and defers.
import { app, type HttpRequest, type HttpResponseInit, type InvocationContext } from "@azure/functions";
import { enqueue, putJson } from "../lib/azure";
import { settings } from "../lib/config";
import { EPHEMERAL, InteractionType, ResponseType, userOf, verifySignature, type Interaction } from "../lib/discord";

const OWNER_COMMANDS = new Set(["stop", "extend"]);
const COMMANDS = new Set(["play", "status", "pack", "stop", "extend"]);
const EPHEMERAL_COMMANDS = new Set(["pack", "stop", "extend"]);

const json = (body: unknown, status = 200): HttpResponseInit =>
  ({ status, jsonBody: body, headers: { "Content-Type": "application/json" } });
const reply = (content: string, ephemeral = true) =>
  json({ type: ResponseType.CHANNEL_MESSAGE, data: { content, flags: ephemeral ? EPHEMERAL : 0, allowed_mentions: { parse: [] } } });

export function authorize(i: Interaction, command: string): string | null {
  const s = settings();
  const user = userOf(i);
  if (!user) return "unknown user";
  if (i.guild_id !== s.guildId) return "This bot only works in its home Discord server.";
  const isOwner = s.ownerIds.includes(user.id);
  if (OWNER_COMMANDS.has(command)) return isOwner ? null : "Only the server owner can use this command.";
  if (isOwner || s.playRoleIds.length === 0) return null;
  const roles = i.member?.roles ?? [];
  return roles.some((r) => s.playRoleIds.includes(r)) ? null : "You don't have the role needed to use this bot.";
}

export async function interactions(req: HttpRequest, ctx: InvocationContext): Promise<HttpResponseInit> {
  const started = Date.now();
  const raw = Buffer.from(await req.arrayBuffer()); // EXACT raw bytes — verify before parsing
  const s = settings();
  if (!verifySignature(s.discordPublicKey, req.headers.get("x-signature-ed25519"),
    req.headers.get("x-signature-timestamp"), raw)) {
    return { status: 401, body: "invalid request signature" };
  }
  let i: Interaction;
  try {
    i = JSON.parse(raw.toString("utf8")) as Interaction;
  } catch {
    return { status: 400, body: "bad json" };
  }
  if (i.type === InteractionType.PING) return json({ type: ResponseType.PONG });
  if (i.type !== InteractionType.APPLICATION_COMMAND || !i.data) return reply("Unsupported interaction.");
  if (i.application_id !== s.discordAppId) return { status: 401, body: "wrong application" };

  const command = i.data.name;
  if (!COMMANDS.has(command)) return reply("Unknown command.");
  const denied = authorize(i, command);
  if (denied) {
    ctx.log(`denied ${command} interaction=${i.id}`);
    return reply(`⛔ ${denied}`);
  }

  // De-duplicate by interaction ID (create-only blob). Retained ~2 days by lifecycle policy.
  const user = userOf(i)!;
  const marker = await putJson(s.containers.control, `interactions/${i.id}.json`,
    { command, user: user.id, at: new Date().toISOString() }, { ifNoneMatch: "*" });
  if (!marker.ok) {
    ctx.log(`duplicate interaction=${i.id}`);
    return reply("This request is already being handled.");
  }

  const hours = i.data.options?.find((o) => o.name === "hours")?.value;
  // Durable hand-off BEFORE acknowledging. The token is needed to answer; it is
  // never logged and expires with Discord after 15 minutes.
  await enqueue(s.jobsQueue, { type: "command", command, interactionId: i.id, token: i.token, userId: user.id,
    hours: typeof hours === "number" ? hours : undefined });
  ctx.log(`accepted ${command} interaction=${i.id} user=${user.id} in ${Date.now() - started} ms`);
  return json({ type: ResponseType.DEFERRED_CHANNEL_MESSAGE, data: { flags: EPHEMERAL_COMMANDS.has(command) ? EPHEMERAL : 0 } });
}

app.http("interactions", {
  methods: ["POST"],
  authLevel: "anonymous", // authenticated by Discord's Ed25519 signature
  route: "discord/interactions",
  handler: interactions,
});
