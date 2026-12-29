# Operations (owner only)

Subscription: `a3cc3906-f16d-4b9a-a2f1-e5d79ebca7a5`. Nothing else may be used. Terraform and CI refuse any other subscription.

## What's deployed (resource group `rg-minecraft`, West US 2)
| Resource | Name |
|---|---|
| Game VM | `vm-mc-game` (Standard_F8as_v7, zone 1, Ubuntu 24.04) |
| World disk | `disk-mc-world`: Premium SSD v2, 64 GiB, **delete-locked**, `prevent_destroy` |
| Public IP / DNS | `pip-mc-game` → `mc-i81xpu.westus2.cloudapp.azure.com` |
| Storage | `stmci81xpu`: releases, client packs, backups, control state (Entra-only, versioning, 14-day soft delete, delete-locked) |
| Functions | `func-mc-i81xpu`: Flex Consumption, Node 24, one always-ready HTTP instance |
| Key Vault | `kv-mc-i81xpu`: holds only `discord-bot-token` |
| Monitoring | `appi-mc-i81xpu` / `log-mc-i81xpu`, alert `mc-estimated-cost-threshold` → Owner email |
| Terraform state | `rg-mc-tfstate` / `stmctf13ed2c17` / container `tfstate` (versioned, delete-locked) |

## Where the secrets live and how to rotate them
| Secret | Where it lives | How to rotate it |
|---|---|---|
| Discord bot token | Key Vault `kv-mc-i81xpu` → `discord-bot-token` (used only to register commands) | Discord Developer Portal → Bot → Reset Token. Save the new token to `~/.mc-azure/discord.env`, then run `az keyvault secret set --vault-name kv-mc-i81xpu -n discord-bot-token --file <file-with-token>` |
| Discord public key | App setting (not secret) | Changes only if you recreate the app |
| RCON password | Randomly generated inside the container on every start; never leaves the VM | Automatic |
| Azure access from GitHub | **None stored.** OIDC federated identities `gh-minecraft-infra` / `gh-minecraft-release` | Nothing to rotate |
| VM / Function access to Azure | Managed identities | Nothing to rotate |

## Restore a backup
Backups are in container `backups`, under `world/`. Run these with Azure **Run Command** (portal → VM → Run command,
or `az vm run-command invoke`) while the VM is on:
```
python3 /srv/mc/releases/$(python3 -c "import json;print(json.load(open('/srv/mc/state/release.json'))['current'])")/runtime/restore.py list
.../runtime/restore.py test  world/<name>.tar.zst                    # safe: extracts to /srv/mc/restore-test/
.../runtime/restore.py apply world/<name>.tar.zst --i-understand     # only with Minecraft stopped; old data is MOVED aside, never deleted
```
If a world was migrated by an upgrade, first revert the config to the matching Minecraft/mod versions, and only then
restore the pre-update backup.

## Custom JARs (not on Modrinth)
Upload the file to `releases/custom/<id>/<filename>`:
```
az storage blob upload --auth-mode login --account-name stmci81xpu -c releases -n custom/<id>/<file> -f <file>
```
Then add `<id>`, the file name and its sha256 to `config/custom-artifacts.yaml` in a PR.

CurseForge mods whose author disabled third-party downloads (currently **Mo' Creatures Port**) work the same way.
The entry in `config/curseforge-extras.yaml` says `download: manual` and names the `artifact:`, and the server uses
that private copy. It must never be published (it isn't in any client pack). Players download it themselves from
the CurseForge page through the add-on installer.

## CurseForge add-on and public download repo
- Each CurseForge release also builds `pomos-complemento-<release>.zip` in `clientpacks/<release>/`. It holds the
  mod list and the installers (`client-addon/`), and **no mod files**. `/pomos-mods` hands out a 24 h link to it.
- `python3 scripts/addon_repo.py <zip> <folder>` writes the public `pomos-modpack` repo (README + `complemento/`).
  It refuses to write any `.jar`, or any file that contains the server address.

## Known issues handled in config
- **Pack Analytics** is excluded on the server. It crashed every shutdown before the final save.
- **Neo Bee Fix** is excluded on the server. It made cows, sheep and pigs spin in place (broken path-node check).
- **C2ME `suppressGhostMushrooms = false`**. With Twilight Forest, `true` made new chunks fail to load.
- **Guard Villagers `spawnChancePerVillager = 0`**. Otherwise guards are added again on every restart.
- **MCA `launchIntoDestiny/allowDestinyTeleportation = false`**. Otherwise existing players can be teleported away.

Details: [FANTASY-EXPANSION.md](FANTASY-EXPANSION.md).

## Teardown (destructive; never run as a test)
1. Download the backups you want to keep.
2. Remove the locks: `protect-world-disk`, `protect-worlds-and-releases` and `protect-tfstate`.
3. Remove `prevent_destroy` from `azurerm_managed_disk.world`, then run `terraform destroy` in `infra/`.
4. Delete `rg-mc-tfstate`, and the two `gh-minecraft-*` app registrations in Entra ID.
