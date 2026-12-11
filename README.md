# On-demand Minecraft server on Azure

A private Fabric Minecraft server for a Discord community. It runs **only while people play**:

- **`/pomos-jugar`** in Discord turns on an Azure VM. The bot replies with the address when Minecraft is ready.
- When nobody has been online for **15 minutes**, the server saves the world, backs it up to Blob Storage
  and **deallocates** the VM. A deallocated VM costs $0/hour.
- The Minecraft version, loader, mods and settings all live in [`config/`](config/). You edit them on
  GitHub, and each change ships as an immutable, verified release on the next start.

**👉 Everyday guide (how to add mods, change settings, restore backups):** [docs/GUIDE.md](docs/GUIDE.md)

## Discord commands

| Command | Who | What |
|---|---|---|
| `/pomos-jugar` | everyone in the server (or a configured role) | start the server; you get pinged when it's ready |
| `/pomos-estado` | everyone | VM state, Minecraft state, players, release, play time left |
| `/pomos-mods` | everyone | download link for the matching client mod pack (valid 24 h) |
| `/pomos-apagar` | owner | save, back up and turn off now |
| `/pomos-extender horas:1-3` | owner | extra play time, capped by the monthly budget ceiling |

## Architecture

```
Discord ──signed HTTPS──▶ Azure Function (Flex Consumption)
                           ├─ interactions: verify Ed25519 → authorize → dedupe → enqueue → defer (<3 s)
                           ├─ jobs (queue):  /play /status /pack /stop /extend + readiness pings
                           └─ watchdog (1 min timer): UTC usage ledger, limits, crash/stale/failed-boot,
                                                      verify deallocation, queued restarts
                 managed identity (start/deallocate THIS VM only)
                                   ▼
          Game VM  Standard_F8as_v7 (8 vCPU / 32 GiB), Ubuntu 24.04, NSG: TCP 25565 only
          ├─ /opt/mc/loader.py  (static) fetch + verify release from Blob (managed identity)
          ├─ runtime/agent.py   (ships in each release) apply update → start → monitor → safe shutdown
          ├─ itzg/minecraft-server (pinned digest) via Docker Compose, RCON only inside the container
          └─ /srv/mc  Premium SSD v2 world disk (locked, never formatted if it already has data)

Storage account (Entra-only, versioning + soft delete, delete lock)
  releases/ clientpacks/ backups/ control/ vmcontrol/ vmreport/ deployments/  + queue "jobs"
```

| Path | What |
|---|---|
| [`config/`](config/) | **what you edit**: `server.yaml`, `mods.yaml`, overrides, datapacks, custom artifacts |
| [`config/mods.lock.json`](config/mods.lock.json) | generated exact versions and hashes (don't edit) |
| [`scripts/mcrelease/`](scripts/mcrelease/) | schema validation, Modrinth resolver, release and `.mrpack` builder |
| [`runtime/`](runtime/) | VM agent (ships inside every release) |
| [`control/`](control/) | Azure Functions (TypeScript) |
| [`infra/`](infra/) | Terraform plus a one-time bootstrap |
| [`.github/workflows/`](.github/workflows/) | `validate` (unprivileged), `release` (content), `infra` (infrastructure), `mod-request` |

More detail: [docs/OPERATIONS.md](docs/OPERATIONS.md) covers secrets, restores and teardown;
[docs/COSTS.md](docs/COSTS.md) covers the cost model.
