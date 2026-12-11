// Registers guild slash commands and the Interactions Endpoint URL.
// Usage: DISCORD_BOT_TOKEN=... DISCORD_APP_ID=... DISCORD_GUILD_ID=... INTERACTIONS_URL=... node dist/scripts/register-commands.js
// The bot token is read from the environment only; it is never printed.

const API = "https://discord.com/api/v10";

const commands = [
  { name: "play", description: "Start the Minecraft server (takes a few minutes)", type: 1 },
  { name: "status", description: "Is the server on? Who is playing? How much play time is left?", type: 1 },
  { name: "pack", description: "Get the client mod pack download link and server address", type: 1 },
  { name: "stop", description: "(Owner) Save, back up and turn the server off now", type: 1, default_member_permissions: "0" },
  {
    name: "extend", description: "(Owner) Add extra play time for today (bounded by the monthly budget)", type: 1,
    default_member_permissions: "0",
    options: [{ name: "hours", description: "Extra hours (1-3)", type: 4, required: true, min_value: 1, max_value: 3 }],
  },
];

async function call(method: string, path: string, token: string, body?: unknown) {
  const r = await fetch(`${API}${path}`, {
    method,
    headers: { Authorization: `Bot ${token}`, "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const text = await r.text();
  if (!r.ok) throw new Error(`${method} ${path} → ${r.status}: ${text.slice(0, 500)}`);
  return text ? JSON.parse(text) : null;
}

async function main() {
  const token = process.env.DISCORD_BOT_TOKEN;
  const appId = process.env.DISCORD_APP_ID;
  const guild = process.env.DISCORD_GUILD_ID;
  const url = process.env.INTERACTIONS_URL;
  if (!token || !appId || !guild) throw new Error("DISCORD_BOT_TOKEN, DISCORD_APP_ID and DISCORD_GUILD_ID are required");
  const res = await call("PUT", `/applications/${appId}/guilds/${guild}/commands`, token, commands);
  console.log(`registered ${res.length} guild commands: ${res.map((c: { name: string }) => "/" + c.name).join(" ")}`);
  if (url) {
    // Discord immediately sends a signed PING (and an invalid one) to validate the endpoint.
    const app = await call("PATCH", "/applications/@me", token, { interactions_endpoint_url: url });
    console.log(`interactions endpoint set: ${app.interactions_endpoint_url}`);
  }
}

main().catch((e) => {
  console.error(String(e.message ?? e));
  process.exit(1);
});
