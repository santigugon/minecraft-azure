# Everyday guide

## Playing
1. Type **`/pomos-jugar`** in the POMOS Discord. The bot pings you when the server is ready, usually after 2–4 minutes.
2. In Minecraft Java, open **Multiplayer → Add Server** and enter **`mc-i81xpu.westus2.cloudapp.azure.com`**.
3. Once nobody has been online for 15 minutes, the server saves, backs up and turns itself off.

Other commands: **`/pomos-estado`** shows whether it's on, who's playing and how much play time is left.
**`/pomos-mods`** gives the mod pack download link. The owner can also use **`/pomos-apagar`** and **`/pomos-extender horas:1-3`**.

Play-time limits (UTC): **6 h per day, 6 h per session, 180 h per month**. Days reset at 00:00 UTC.

## Changing things (all on GitHub, nothing else needed)
Every change goes through a pull request. The owner merges it, a new release is built automatically,
and it's applied **the next time the server starts**. A change never wakes the server and never kicks anyone.

| I want to… | Edit this (✏️ on GitHub) |
|---|---|
| Change Minecraft version or loader | [`config/server.yaml`](../config/server.yaml): `minecraft.version`, `loader.version` ⚠️ upgrades the world (one-way) |
| Change difficulty, view distance, MOTD, memory | [`config/server.yaml`](../config/server.yaml) → `server:` / `runtime:` |
| Turn the whitelist on and choose who can join | [`config/server.yaml`](../config/server.yaml) → `players.whitelist_enabled: true` + `players.whitelist` |
| Make someone an in-game admin | [`config/server.yaml`](../config/server.yaml) → `players.operators` |
| Add or remove a mod | [`config/mods.yaml`](../config/mods.yaml) (Modrinth link or name) |
| Put a mod's config file on the server | [`config/overrides/server/`](../config/overrides/server/), same path as on the server, e.g. `config/sodium.json` |
| Give players default client settings | [`config/overrides/client/`](../config/overrides/client/) |
| Add a datapack | [`config/datapacks/`](../config/datapacks/) (a folder with `pack.mcmeta`, or a `.zip`) |
| Use a JAR that isn't on Modrinth | [`config/custom-artifacts.yaml`](../config/custom-artifacts.yaml) (the owner uploads the file; see OPERATIONS.md) |

Don't edit `config/mods.lock.json`. It's generated automatically with exact versions and hashes.

## Asking for a mod (friends)
Open **[Issues → New issue → "Request a mod"](https://github.com/santigugon/minecraft-azure/issues/new?template=request-mod.yml)**
and paste the Modrinth link. A bot checks that the mod works with our Minecraft version and opens a proposal
showing:
- whether the mod affects the world
- whether players need to update their pack.

The owner merges the proposal if they trust the mod. Mods run code on the server, so only merge mods you trust.

## When mods change: updating your client
If the proposal says **"Players must update their client pack: YES"**, then after the next start every player
runs `/pomos-mods` in Discord and follows the steps it shows:

- **CurseForge modpack (current setup: Better MC BMC3 v45).** Keep the official BMC3 v45 profile in the
  CurseForge App (**never press "Update"** on it). Download the **POMOS add-on** (`pomos-complemento-….zip`),
  unzip it and run `INSTALAR-Windows.bat` (Mac: right-click `instalar-mac.command` → Open). It downloads the extra
  mods from CurseForge, checks each file, and backs up what it replaces. `DESINSTALAR-Windows.bat` /
  `bash instalar-mac.command --desinstalar` undoes it. One mod (Mo' Creatures) has to be downloaded by clicking
  *Download* on the CurseForge page that opens; the installer picks it up from Downloads.
- **Modrinth setup.** Download the `.mrpack` and import it in the **Modrinth App** or **Prism Launcher**
  (*Add instance → Import*).

Server-only mods never appear in the pack.

Extra CurseForge mods on top of the modpack live in
[`config/curseforge-extras.yaml`](../config/curseforge-extras.yaml), pinned by project and file ID.
`exclude:` removes a pack mod from the server only.

## Backups and rollback
- A backup of the world is made on every shutdown and before every update.
- Updates that affect the world are first **test-started on a copy of the world**. If the test fails, the update
  is not applied, and the server keeps running the last good release.
- To undo a bad change, revert the merged PR on GitHub. If the update already migrated the world, you also need
  the matching pre-update backup restored. Ask the owner; see [OPERATIONS.md](OPERATIONS.md#restore-a-backup).
