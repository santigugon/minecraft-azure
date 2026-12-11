// Runtime configuration from Function App settings (set by Terraform).

function req(name: string): string {
  const v = process.env[name];
  if (!v) throw new Error(`missing app setting ${name}`);
  return v;
}

function list(name: string): string[] {
  return (process.env[name] ?? "").split(",").map((s) => s.trim()).filter(Boolean);
}

export interface Settings {
  discordAppId: string;
  discordPublicKey: string;
  guildId: string;
  ownerIds: string[];
  playRoleIds: string[];
  storageAccount: string;
  identityClientId: string;
  vmResourceId: string;
  mcAddress: string;
  containers: { control: string; vmcontrol: string; vmreport: string; releases: string; clientpacks: string };
  jobsQueue: string;
  ceilings: { dailyHours: number; sessionHours: number; monthlyHours: number; hardMonthlyHours: number };
  startTimeoutMinutes: number;
  cost: { vmHourlyUsd: number; fixedMonthlyUsd: number; alertLevelsUsd: number[]; since?: Date };
}

let cached: Settings | undefined;

export function settings(): Settings {
  if (cached) return cached;
  cached = {
    discordAppId: req("DISCORD_APP_ID"),
    discordPublicKey: req("DISCORD_PUBLIC_KEY"),
    guildId: req("DISCORD_GUILD_ID"),
    ownerIds: list("DISCORD_OWNER_IDS"),
    playRoleIds: list("DISCORD_PLAY_ROLE_IDS"),
    storageAccount: req("MC_STORAGE_ACCOUNT"),
    identityClientId: req("MC_IDENTITY_CLIENT_ID"),
    vmResourceId: req("MC_VM_RESOURCE_ID"),
    mcAddress: req("MC_ADDRESS"),
    containers: {
      control: process.env.MC_CONTROL_CONTAINER ?? "control",
      vmcontrol: process.env.MC_VMCONTROL_CONTAINER ?? "vmcontrol",
      vmreport: process.env.MC_VMREPORT_CONTAINER ?? "vmreport",
      releases: process.env.MC_RELEASES_CONTAINER ?? "releases",
      clientpacks: process.env.MC_CLIENTPACKS_CONTAINER ?? "clientpacks",
    },
    jobsQueue: process.env.MC_JOBS_QUEUE ?? "jobs",
    ceilings: {
      dailyHours: Number(process.env.MC_CEIL_DAILY_HOURS ?? 6),
      sessionHours: Number(process.env.MC_CEIL_SESSION_HOURS ?? 6),
      monthlyHours: Number(process.env.MC_CEIL_MONTHLY_HOURS ?? 180),
      hardMonthlyHours: Number(process.env.MC_HARD_MONTHLY_HOURS ?? 190),
    },
    startTimeoutMinutes: Number(process.env.MC_START_TIMEOUT_MINUTES ?? 25),
    cost: {
      vmHourlyUsd: Number(process.env.MC_VM_HOURLY_USD ?? 0.546),
      fixedMonthlyUsd: Number(process.env.MC_FIXED_MONTHLY_USD ?? 20),
      alertLevelsUsd: list("MC_COST_ALERT_LEVELS").map(Number).filter((n) => n > 0),
      since: process.env.MC_COST_SINCE ? new Date(process.env.MC_COST_SINCE) : undefined,
    },
  };
  return cached;
}

/** For tests. */
export function setSettings(s: Settings | undefined): void {
  cached = s;
}
