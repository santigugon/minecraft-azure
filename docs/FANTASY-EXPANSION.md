# Fantasy Survival Expansion — report

Branch `feature/fantasy-expansion`. **Not deployed to production.** Everything below was done on an
isolated test copy of the world, apart from the backups.

| | |
|---|---|
| Base | Better MC [FABRIC] BMC3 **v45** (CurseForge file 8051910), Minecraft **1.21.1**, Fabric Loader **0.19.2** (unchanged) |
| Release built from this branch | `r-8ef7bcd51fdf` (deterministic; changes if any config changes) |
| Mods loaded on the server | 434 before → **494** after, with Flingshot (counting jar-in-jar libraries) |
| Test server | `vm-mc-test` in `rg-minecraft-test`, built from a snapshot of the real world disk (production untouched) |

## 1. What was added

All 17 requested mods (plus Flingshot, requested later) have official **Fabric 1.21.1** builds, and none was already in BMC3 v45.
Nothing was swapped for a similarly named mod, and nothing uses Forge or NeoForge. Every file is pinned by
CurseForge project and file ID and checked by SHA-1 ([`config/curseforge-extras.yaml`](../config/curseforge-extras.yaml)).

| # | Mod | Version | Project : File | Page | Notes |
|---|---|---|---|---|---|
| 1 | Mo' Creatures Port (PedroPH19) | 1.6 (mod 12.0.5) | 1599218 : 9940853 | [link](https://www.curseforge.com/minecraft/mc-mods/mo-creatures-backport) | ⚠ author disabled 3rd-party downloads → see §6 |
| 2 | ChocoCraft | 0.11.12 | 225280 : 7697768 | [link](https://www.curseforge.com/minecraft/mc-mods/chococraft) | **beta** file (only Fabric 1.21.1 build) |
| 3 | The Graveyard | 4.0.1 | 514468 : 9346776 | [link](https://www.curseforge.com/minecraft/mc-mods/the-graveyard-fabric) | |
| 4 | Mobs of Mythology | 3.1.0 | 699989 : 9622054 | [link](https://www.curseforge.com/minecraft/mc-mods/mobs-of-mythology) | |
| 5 | Mutant Monsters | 21.1.1 | 852665 : 7232508 | [link](https://www.curseforge.com/minecraft/mc-mods/mutant-monsters) | |
| 6 | Creeper Overhaul | 4.0.6 | 561625 : 6051282 | [link](https://www.curseforge.com/minecraft/mc-mods/creeper-overhaul) | |
| 7 | Ender Zoology | 21.1.4 | 857968 : 7021584 | [link](https://www.curseforge.com/minecraft/mc-mods/ender-zoology) | |
| 8 | Eldritch Mobs | 1.16.4 | 392015 : 6148337 | [link](https://www.curseforge.com/minecraft/mc-mods/eldritch-mobs) | |
| 9 | Enhanced Celestials | 6.0.2.6 | 438447 : 8592328 | [link](https://www.curseforge.com/minecraft/mc-mods/enhanced-celestials) | |
| 10 | Simply Swords | 1.63.0 | 659887 : 7704401 | [link](https://www.curseforge.com/minecraft/mc-mods/simply-swords) | newest that works without an Architectury upgrade |
| 11 | Immersive Armors | 1.7.7 | 580681 : 9857604 | [link](https://www.curseforge.com/minecraft/mc-mods/immersive-armors) | |
| 12 | The Twilight Forest | 4.8.796 | 227639 : 9348759 | [link](https://www.curseforge.com/minecraft/mc-mods/the-twilight-forest) | **beta** file (all Fabric 1.21.1 builds are beta) |
| 13 | MrCrayfish's Furniture: Refurbished | 1.0.22 | 897116 : 7473562 | [link](https://www.curseforge.com/minecraft/mc-mods/refurbished-furniture) | |
| 14 | MCA Reborn | 7.8.6 | 535291 : 10609012 | [link](https://www.curseforge.com/minecraft/mc-mods/minecraft-comes-alive-reborn) | |
| 15 | Better Combat | 2.4.0 | 639842 : 8430243 | [link](https://www.curseforge.com/minecraft/mc-mods/better-combat-by-daedelus) | |
| 16 | Critters and Companions | 2.4.1 | 574913 : 8339179 | [link](https://www.curseforge.com/minecraft/mc-mods/critters-and-companions) | 2.5+ needs Fabric Loader 0.19.3 (not changed) |
| 17 | Guard Villagers (Fabric/Quilt, MrSterner_) | 2.1.2 | 571503 : 7813946 | [link](https://www.curseforge.com/minecraft/mc-mods/guard-villagers-fabric) | ⚠ see below |
| 18 | Flingshot (tomrom), added later on request | 1.0.2 | 1560918 : 8281018 | [link](https://www.curseforge.com/minecraft/mc-mods/flingshot) | same file (SHA-1) as on [Modrinth](https://modrinth.com/mod/flingshot); needs only Fabric API. Its explosive ammo hurts entities only and never breaks blocks (code checked, plus an in-game test); fire-charge ammo lights fire like a vanilla fire charge |

**⚠ Guard Villagers.** The original "Guard Villagers" (project 360203, by almightytallestred) has **no Fabric build for
1.21.1**; it is NeoForge-only there. The Fabric port listed on CurseForge is by MrSterner_ (project 571503), and that is
what was tested. It's the same mod family, not a lookalike, but it is a different CurseForge project, so
**your OK is needed** (approval item A below).

### Required libraries (new)
| Library | Version | Project : File | Needed by |
|---|---|---|---|
| AzureLib | 3.2.14 | 817423 : 10495205 | Mobs of Mythology |
| SmartBrainLib | 1.16.11 | 661293 : 7055146 | Mobs of Mythology |
| VillagersTradingPlus | 1.1.1 | 1635301 : 9346743 | The Graveyard (only its own NPC trader) |
| Simply Tooltips | 0.1.3 | 1475755 : 7718625 | Simply Swords |
| playerAnimator | 2.0.4 (**beta**) | 658587 : 7389821 | Better Combat |
| CorgiLib | 5.0.0.10 | 693313 : 9113610 | Enhanced Celestials |
| Data Anchor | 2.0.0.18 | 1203668 : 9372691 | Enhanced Celestials |

### Library upgrades (two, both minimal, both forced by a requested mod)
| Library | Pack ships | Now | Why |
|---|---|---|---|
| GeckoLib | 4.8.4 | **4.9.6** (388172 : 9938989) | The Graveyard needs ≥ 4.9.3 |
| Fabric API | 0.116.11 | **0.116.19** (306612 : 10034317) | Twilight Forest needs ≥ 0.116.14 |

Both are same-series patch updates. The full pack was tested with them before any new mod was added ("libs" run
below): no new errors, same performance. Other upgrades were avoided by choosing slightly older builds
(Critters 2.4.1, Simply Swords 1.63.0).

### Removed from the server: Pack Analytics (project 1129768)
**This is a bug that already exists in production.** On every shutdown, Pack Analytics crashes with
`NoClassDefFoundError: dev/wuffs/bcc/…` (BetterStatusServerHolder). That aborts Minecraft's shutdown before the final
world save. This is why your backups are named `…-idle-unclean`: the last few minutes before an automatic shutdown
were never saved. It's a client-side analytics mod. Without it, every test run ended with "All dimensions are
saved" and 0 shutdown errors. Players keep it in their clients; that's harmless.

### Removed from the server: Neo Bee Fix (project 1237559)
**Also an existing BMC3 bug** (reported after the expansion went live: "animals spin on themselves a lot").
Its `PathNavigation` mixin replaces the mob width in `followThePath` with `(int)(width + 1) - 1`. For mobs
0.75-1.0 blocks wide (cows, sheep, pigs, goats...) that is **0**, so the "waypoint reached" distance becomes 0:
the mob never reaches its last path node and flips 90 degrees per tick around it until stuck detection gives up.
Measured on the test server (sky pen, server-side yaw sampled 4x/s for 2-3 min):

| Setup | cows spinning in place | sheep spinning | pigs, deg/s turning |
|---|---|---|---|
| Plain Fabric 1.21.1 + Carpet | 0.1 % | 0 % | 9 |
| Plain Fabric + **Neo Bee Fix only** | animals stop wandering entirely | | |
| BMC3 (no expansion) | 11 % | 12 % | 58 |
| BMC3 + expansion | 20 % | 15 % | 73 |
| BMC3 + expansion - Neo Bee Fix | **0.2 %** | **0 %** | **9** |

Ruled out on the way: Lithium, Bookshelf, Bumblezone, VanillaBackport, Fabrication, Glow Up, Bedrockoid,
Animal Feeding Trough, Debugify, Fabric Seasons, Loading Protection. Neo Bee Fix registers no content and its
client part only changes the bee renderer, so players keep it. Cost: vanilla bee pathing quirks may return.

## 2. Compatibility analysis (summary)

- **Villager mods.** The pack has More Villagers, Villager API and Villager Names. **MCA** only converts villagers
  that are newly spawned (`allowedSpawnReasons: natural, structure`). Villagers loaded from disk are never converted.
  **Verified:** all surviving pre-existing villagers kept the same profession (including More Villagers jobs like
  oceanographer/florist), level, XP and trade list. New villages get MCA villagers.
- **MCA + Guard Villagers.** MCA's own guards don't target monsters (`guardsTargetMonsters: false`), so the two don't
  fight each other or double up. Guard Villagers' automatic guard spawning had a bug, described in §3.
- **Wildlife.** Mo' Creatures, Critters and ChocoCraft share the vanilla creature cap with the pack's animal mods, so
  there's no extra entity load. Near your bases the creature cap is already full because of your farms, so few new
  animals appear *there*. They show up normally in the wild.
- **Creepers.** Creeper Overhaul replaces the vanilla creeper per biome. Its explosions were set to **not break blocks**.
- **Eldritch vs bosses/mutants.** Eldritch modifiers are limited to 24 ordinary vanilla hostiles by an allow-list.
  Bosses (vanilla, Twilight Forest, the pack's), mutants, villagers, guards, golems, pets and Mo' Creatures wyverns are
  explicitly blocked.
- **Simply Swords vs Better Combat.** Simply Swords ships Better Combat weapon attributes. Both load and every
  Simply Swords weapon exists. *How combat feels in-hand can only be judged by a player (manual test).*
- **Dimensions.** Twilight Forest adds `twilightforest:twilight_forest`, and Mo' Creatures adds a small "Wyvern Lair"
  dimension. Neither touches the existing dimensions (overworld, nether, end, Aether, Bumblezone, Deeper Darker,
  Voidz).
- **Worldgen.** New structures (graveyards, Twilight Forest portals and so on) only appear in **newly generated
  chunks**. Your existing terrain and builds are not regenerated.

## 3. Problems found and how they were fixed

| # | Problem (found in testing) | Fix |
|---|---|---|
| 1 | Pack Analytics aborts every shutdown → final world save never runs (existing production bug) | excluded from the server |
| 1b | Neo Bee Fix makes cows/sheep/pigs spin in place (existing BMC3 bug, found after go-live) | excluded from the server |
| 2 | **Twilight Forest + C2ME:** BMC3 turns on C2ME's `suppressGhostMushrooms`. With Twilight Forest it crashed generation of ~45 brand-new chunks in 8 minutes ("Failed to load chunk"), plus 7 related entity-manager errors | `config/c2me.toml`: `suppressGhostMushrooms = false` (C2ME's own default). Retest: **0** failed chunks in 16 min of heavy generation. Cost: the cosmetic vanilla bug MC-276863 (stray mushrooms in some chunks) can show up again |
| 3 | **Guard Villagers duplicates guards on every restart.** Each start added guards next to already existing village villagers (test village: 0 → 4 → 8 guards). With the on-demand server restarting often, guards would grow without limit | `guardvillagers.json`: `spawnChancePerVillager = 0`. Retest: count stayed constant. Players can still make guards (right-click a jobless villager with a sword), and MCA villages bring their own guards |
| 4 | **MCA "Destiny" screen** would open for every existing player on first join and can **teleport them** to a random village, shipwreck or **ancient city** | `mca.json`: `launchIntoDestiny = false`, `allowDestinyTeleportation = false`. The appearance editor stays available |
| 5 | Twilight Forest portal creation strikes **destructive lightning** (fire next to bases) | `destructivePortalLightning = false` |
| 6 | Twilight Forest **Uncrafting Table** is a well-known duplication source in big modpacks | `disableUncrafting = true` (repairing/recrafting still work). Set it back to `false` if you want it |
| 7 | macOS added hidden `._*` files to the datapack on the test copy → "Failed to load datapacks" | test-copy only; the release builder already rejects such files |
| 8 | Mo' Creatures can't be downloaded automatically (author's setting) | private server copy + CurseForge page for players (§6) |
| 9 | **Agent bug (existing, never triggered yet):** the agent runs as root, so every *new* config override it installs was owned by root. Mobs of Mythology must rewrite its config at startup and crashed ("Permission denied"). Worse, the smoke test on a *copy* would have **passed**, because itzg re-owns a fresh copy, and only the real start would crash | `runtime/agent.py`: managed files and the folders it creates are now handed to the container user (uid 1000). Unit-tested, and the clean before/after run used exactly this layout |
| 10 | My first blood-moon setting (0.15/night) gave about 1 every **16** nights, because the 7 moon events compete for the same nights | 0.4/night, at least 8 nights apart → **avg 11.9 nights** (simulated with the mod's real algorithm) |

Other new log lines were checked one by one and are harmless: missing data fixers for new entities, empty
optional mixin targets, "Adding Biomes to structure" notices, and "No trades defined for mca:guard" (MCA guards don't
trade). The `Failed to parse either … Not a string: null` and `Sculk Shrieker` errors **already exist in production
logs**.

## 4. Balance settings (all in `config/overrides/server/config/` and `config/datapacks/pomos-fantasy-balance/`)

| Goal | Setting | Default → ours |
|---|---|---|
| Blood moon about every 6 nights *(changed 2026-12-29, was every ~12)* | Enhanced Celestials `blood_moon.json` | chance 0.10, min. gap 4 nights → **0.80 per night, at least 4 nights apart**: average one every **6.2** nights, median 6, never closer than 5 (simulated with the mod's own event-selection rules, 400,000 nights) |
| Blood moon ≈ 1.5–2× spawns | same, monster spawn-cap multiplier | 2.25× → **1.75×** |
| Super blood moon (rare) | `super_blood_moon.json` | 4.5× → **2.25×**, chance 0.05, ≥ 40 nights apart, full moon only |
| Mutants at the mod's normal rate *(changed 2026-12-29, was 0.02)* | `mutantmonsters-common.toml` | spawn weights **0.05** (mod default) |
| Eldritch at the mod's normal rate *(changed 2026-12-29)* | `eldritch_mobs.json5` | mod defaults: Elite **1 %**, Ultra **0.1 %**, Eldritch **0.01 %**; health **×4/×6/×8**; abilities **2–4 / 5–8 / 9–12** |
| No Eldritch on bosses/mutants | datapack tags `eldritch_mobs:allowed` / `blacklist` | allow-list of 24 vanilla hostiles + explicit block-list |
| Creepers break blocks *(changed 2026-12-29 at the owner's request, was off)* | `creeperoverhaul.jsonc` | `destroyBlocks = true`: Creeper Overhaul creepers break blocks like vanilla creepers |
| Fewer early spikes | Mobs of Mythology basilisk weight 10 → **4**; Graveyard Nightmare weight 10 → **6** | |
| Legendary gear only from exploration | `simplyswords/loot.toml` | unique-weapon loot weight 0.3 → **0.12**, runic 0.7 → **0.4**; no Simply Swords loot in villages (default kept) |
| Vanilla trading preserved | MCA never converts existing villagers; Guard Villagers doesn't touch trades | verified on the world copy |
| Difficulty *(changed 2026-12-29, was normal)* | `server.yaml` | **hard** |

Nothing added brings space, cars, guns, tech or automation. Twilight Forest and Mo' Creatures' Wyvern Lair are both
fantasy dimensions.

## 5. Test results

Method: the real world disk was snapshotted and cloned to a separate test VM. Mods were added in the five
requested phases, cumulatively, with a server start, an 8-minute soak and a clean stop after each one. Four
fake players (Carpet, test-only) stood at sangugon's base, MaestroD0bel's base and the last play area, and one flew
through brand-new terrain (≈ 256 blocks/min) to force world generation. From Phase 5 on, a fifth player sat in the
Twilight Forest. The game was forced to **night** for the whole soak.

### Per phase
| Run | Mods | Ready | MSPT (avg of minutes) | P95 | Stop / save | Result |
|---|---|---|---|---|---|---|
| base (production as is) | 434 | 48 s | 22–24 ms | 76.7 ms | **shutdown exception, save skipped** | existing bug reproduced |
| fix (– Pack Analytics) | 433 | 40 s | – | – | all dimensions saved | ✅ |
| libs (GeckoLib + Fabric API upgrades) | 434 | 40 s | 21–26 ms | 75.9 ms | clean | ✅ |
| P1 animals + furniture | 443 | 41 s | 25.5 ms | 60.8 ms | clean | ✅ |
| P2 monsters | 452 | 41 s | 27.2 ms | 58.8 ms | clean | ✅ |
| P3 weapons + armor + combat | 458 | 41 s | 27.0 ms | 63.8 ms | clean | ✅ |
| P4 Eldritch + celestials | 469 | 41 s | 19.5–27.5 ms | 63.6 ms | clean | ✅ |
| P5 Twilight Forest + MCA + guards | 493 | 41 s | 16–26 ms | 70.9 ms | clean | ❌ chunk errors + guard duplication → fixes #2–#4 |
| P5 retest (fixes) | 493 | 41 s | 28–32 ms | 97.7 ms | clean | ✅ 0 chunk errors |
| P5 retest 2 (guard fix) | 493 | 41 s | 28–35 ms | 48.9 ms | clean | ✅ guards stable, 0 errors |

MSPT has to stay under 50 ms for 20 TPS. Every run reported "The game is running normally". The VM had all 8 cores
busy generating fresh terrain in every run, so per-run numbers swing with the terrain being generated.
The fair before/after comparison is in the next table.

### Before vs after (fair comparison)
Both runs used a fresh copy of the real world, the same 3 fake players at your bases, forced night, 8 minutes, and
**no** artificial terrain generation, so this is closer to a normal play session.

| | Before (production today, 434 mods) | After (expansion, 493 mods) |
|---|---|---|
| Time per tick, minutes 2–8 | 14–17 ms | 12–15 ms |
| Tick P50 / P95 / P99 | 13.5 / 17.8 / 21.7 ms | 12.1 / 16.8 / 24.8 ms |
| RAM (container) | 5.0 GiB | 5.3 GiB |
| CPU (of 8 cores) | ~60 % | ~45–80 % |
| Start-up | 41 s | 51 s first time (downloads the new mods), 41 s afterwards |
| Shutdown | ❌ Pack Analytics exception, final save skipped | ✅ all dimensions saved |

**Result: no measurable performance cost.** Both stay far below the 50 ms limit. Heap is capped at 12 GiB, and the
VM has 32 GiB.

Final boot **without** the test-only Carpet mod, exactly as production will run it: 492 mods, ready in 41 s, clean
stop, 0 errors of any new kind.

### Functional checks (automated, all mods loaded)
| Check | Result |
|---|---|
| Every new item exists (`/give`) | ✅ 1046 / 1074. The 28 misses are tooltip text keys plus 2 spawn eggs for mobs that this version doesn't register |
| Recipes load | ✅ 1761 unlocked; 148 more exist but can't be unlocked by command; 271 Simply Swords recipes for *Mythic Metals* (not installed) are correctly skipped |
| Blocks / furniture place (`/setblock`) | ✅ 1152 / 1157 (Refurbished, ChocoCraft, Graveyard, Twilight Forest, Mo' Creatures, MCA…) |
| Every new creature spawns (`/summon`) | ✅ 231 / 237 entity types. The other 6: 3 are effects/projectiles that can't be summoned (grappling hook, charm effect, protection box), and 3 are names left in the mods' language files for creatures this version doesn't add (meteor, space moss bug, ancient cultist) |
| Eldritch Mobs | ✅ Ultra zombie got 5 abilities (configured 3–6), Eldritch skeleton 9 (6–9) |
| Blood moon (forced) | ✅ monster count rose from the normal cap 70 to **122–124** = 70 × 1.75 |
| Blood moon frequency | simulated with the mod's real algorithm: **avg 11.9 nights, median 11**, never closer than 9 |
| Twilight Forest portal | ✅ 2×2 water ringed with poppies + a diamond thrown by a player → portal; jump in → Twilight Forest; return portal created → back to the same spot |
| Twilight Forest structures | ✅ Naga Courtyard, Lich Tower, Hedge Maze and Dark Tower all generate |
| Guard Villagers | ✅ armed guard killed a husk in ~5 s and kept healing |
| MCA villagers | ✅ spawn, and get infected when bitten by a zombie (MCA's normal mechanic) |

### World integrity
- Every run loaded the existing world (overworld + all modded dimensions), and the bases were loaded by the fake
  players with no chunk errors in existing terrain. Every stop saved all dimensions.
- **Villagers.** 70 villagers/golems before. All survivors are identical: same profession, level, XP, trades and
  name. 0 converted to MCA. 8 named villagers and 1 named golem died during the tests. The logs show who killed them:
  pack mobs that already exist (a *Takes A Pillage* patrol at sangugon's base, *Variants & Ventures* "Thicket" mobs in
  the last play area). That happened because the tests forced 70+ minutes of night with nobody defending, not
  because of a new mod. *This was only the test copy; your real villagers are untouched.*
- Player inventories, FTB quests and advancements live in files that none of the new mods change. The test copy
  loaded them without errors. *Opening your own inventory and quest book is part of the manual check below.*

### Not tested automatically (needs real players — manual checklist)
These need a real game client. They are **not** marked as passed.
1. Join the **test** server with the updated client (both of you) and confirm there's no "mod mismatch" error.
2. Look at your inventory, ender chest, a few chests at your base, and the FTB quest book. Everything should be there.
3. Tame and ride something from Mo' Creatures (for example a horse), and tame a ChocoCraft chocobo (gysahl greens).
4. Better Combat: swing a sword and a Simply Swords weapon (combo, two-handed feel).
5. Place and use Refurbished furniture (sit, open the fridge or kitchen drawers).
6. Light a Twilight Forest portal (2×2 water ringed with flowers, throw a diamond in), go in, come back.
7. Talk to an MCA villager in a newly found village (chat, gift, trade).
8. Trade with one of your existing villagers and confirm the trades are unchanged.
9. Wait for a blood moon or force one (`/enhancedcelestials setLunarEvent enhancedcelestials:blood_moon`) and play through it.

## 6. Client package ("complemento")

BMC3's license is "All Rights Reserved" (no re-upload), so a full re-packaged profile can't be shared legally.
Instead players keep the **official BMC3 v45** profile in the CurseForge App and add a small **add-on** on top:

- `pomos-complemento-<release>.zip` contains **no mod files**. It holds the exact list (`pomos-mods.json`: names,
  versions, project/file IDs, SHA-1) plus an installer for **Windows** (`INSTALAR-Windows.bat`) and **Mac**
  (`instalar-mac.command`).
- The installer finds the Better MC profile, checks that it's v45, downloads each mod from CurseForge's official CDN
  and checks its SHA-1. It moves the two replaced libraries into a backup folder. **Uninstall** puts the profile back
  exactly as it was.
- **Mo' Creatures Port:** its author disabled automatic downloads, so the installer opens the mod's CurseForge page.
  The player clicks *Download*, and the installer picks the file up from Downloads. The server uses a private copy
  that is never published.
- Players get it from Discord (`/pomos-mods` now shows a third step with the add-on link), or from the public repo
  below.

**Public download repo (prepared, not published):** `../pomos-modpack/` contains a README in Spanish with the
install steps and a mod table with official links, plus the add-on files. `scripts/addon_repo.py` regenerates it and
refuses to write any `.jar` or the server address.

Tested: the Mac installer on macOS and the Windows installer under PowerShell 7, each against a fake CurseForge
profile. Install (26 files, all SHA-1 OK), re-run (nothing re-downloaded), and uninstall (original GeckoLib and
Fabric API restored) all worked.
*Not tested: Windows PowerShell 5.1 on a real Windows PC, or a real CurseForge App profile (manual check 1).*

## 7. Backups and rollback

Taken **before** any change, with the production VM stopped (it was already deallocated by the idle shutdown):

| Backup | Where | Verified |
|---|---|---|
| Disk snapshot of the world disk | `rg-minecraft-backup` / `snap-mc-world-20261228T0745Z` (incremental, delete-locked `protect-fantasy-backups`) | ✅ restored to a new disk; it **is** the test server's data |
| Disk snapshot of the OS disk | `rg-minecraft-backup` / `snap-mc-os-20261228T0745Z` | ✅ created |
| Latest automatic world backup | blob `stmci81xpu/backups/world/world-20261228T014348Z-r-dfa94b9ad82c-idle-unclean.tar.zst` (273 MB) | ✅ |
| Off-Azure copy of that backup | this Mac: `~/mc-fantasy-work/backup-20261228/…tar.zst`, sha256 `e3e33eee…6dfdc7` | ✅ hash matches, extracts, contains world-bmc3 + all dimensions + playerdata + quests |

**Rollback after deployment** (if anything goes wrong):
1. Revert the merge commit on GitHub. A new release with the old mod list is built automatically.
2. Start the server once (`/pomos-jugar`). The agent removes the extra mods: it deletes the itzg extras listed in
   its manifest and the private Mo' Creatures copy, and restores the pack's GeckoLib and Fabric API. **Tested** on a copy of the fully modded test world: the agent's real cleanup code removed exactly the 26 add-on jars, the old configuration started with 433 mods and the pack's original GeckoLib 4.8.4 / Fabric API 0.116.11, and it stopped cleanly.
3. If the world was already played with the new mods, also restore the **pre-update** backup that the agent takes
   automatically before applying the expansion (`runtime/restore.py apply world/<…>-pre-update.tar.zst --i-understand`,
   see OPERATIONS.md). Otherwise blocks and creatures from the removed mods simply disappear.
4. Last resort: create a disk from `snap-mc-world-20261228T0745Z` and swap it in as the world disk.

## 8. Deployment plan (only after your approval)

1. Upload the private Mo' Creatures jar to `releases/custom/mocreatures-port-1-6/` (approval item B).
2. Merge `feature/fantasy-expansion` → `main`. CI builds the release, and the Discord Function is redeployed by the
   infra workflow (for the new `/pomos-mods` text).
3. The next `/pomos-jugar` applies it. The agent takes a **pre-update backup**, smoke-tests the new release on a
   **copy** of the world (so a failure never touches the real world), then starts it. On failure it keeps the old release.
4. Both players install the add-on before joining (`/pomos-mods`).
5. Watch the first session (logs, MSPT). Roll back as in §7 if needed.

## 9. Risks and recommendations

- **Beta builds:** ChocoCraft, Twilight Forest and playerAnimator only have beta files for Fabric 1.21.1. They were
  stable in testing, but expect the odd bug. Approval item C.
- **More world generation work:** Twilight Forest is a whole dimension. The first visits will generate a lot of
  terrain, which the test showed the VM handles.
- **Pack updates:** this add-on is pinned to BMC3 v45. Don't press "Update" on the modpack in CurseForge. A pack
  update needs a new compatibility pass.
- **MCA** changes how *new* villagers look and behave (families, marriage, its own guards). Existing ones are untouched.
- **Mo' Creatures** needs one manual click per player per update.
- If you ever want Guard Villagers' automatic village guards back, that needs a fixed mod version first (see §3 #3).

## 10. Approvals needed from you

- **A.** Use the Fabric port of Guard Villagers (MrSterner_, project 571503), because the original has no Fabric 1.21.1 build.
- **B.** Upload the Mo' Creatures jar to the private `releases/custom/` storage (never public).
- **C.** Accept the three beta-only builds (ChocoCraft, Twilight Forest, playerAnimator).
- **D.** Publish the add-on download repo `pomos-modpack` on your GitHub (public, no mod files inside).
- **E.** After the manual checklist, merge and deploy to production.
- **F.** Delete the test resources (`rg-minecraft-test`) when you're done testing. The backups in
  `rg-minecraft-backup` stay.
