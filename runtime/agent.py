#!/usr/bin/env python3
"""Host-level Minecraft agent (runs on the game VM as a systemd service).

Responsibilities, in order:
  1. Apply a pending release safely (backup → test start on a copy → switch),
     keeping the last known good release on failure.
  2. Start Minecraft (itzg/minecraft-server via Docker Compose) and wait for
     readiness (status ping AND an RCON player query).
  3. Wall-clock monitor (independent of Minecraft ticks): real player count via
     in-container RCON every 30 s, idle/grace countdown, runtime deadline,
     owner stop, crash handling. A failed query is an ERROR, never "0 players".
  4. Coordinated shutdown: intent → final checks → graceful stop → confirm the
     save → bounded backup → persist progress → deallocate THIS VM.

Everything it reports goes to blob `vmreport/heartbeat.json`; it reads
directives (deadline, stop requests, play requests) from `vmcontrol/`.
The independent Azure Function watchdog double-checks all of it.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import logging
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from azure_rest import Azure, AzureError  # noqa: E402

ROOT = Path(os.environ.get("MC_ROOT", "/srv/mc"))
DATA = ROOT / "data"
RELEASES = ROOT / "releases"
STATE = ROOT / "state"
MANAGED = ROOT / "managed"
MODCACHE = ROOT / "mod-cache"
BACKUPS = ROOT / "backups"
SMOKE = ROOT / "smoke"
RUN = ROOT / "run"
ENV_FILE = Path("/etc/mc/agent.env")

POLL_SECONDS = 30
READY_TIMEOUT = 20 * 60          # first boot downloads Minecraft + loader
SMOKE_TIMEOUT = 15 * 60
QUERY_FAIL_SHUTDOWN = 10 * 60    # unanswered player queries for this long → unresponsive
MAX_CRASH_RESTARTS = 2
BACKUP_DEADLINE = 20 * 60
STOP_TIMEOUT = 240
KEEP_LOCAL_BACKUPS = 2
INTENT_WAIT = 45

log = logging.getLogger("mc-agent")


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def iso(t: dt.datetime | None = None) -> str:
    return (t or utcnow()).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(s: str | None) -> dt.datetime | None:
    """UTC ISO-8601 with or without fractional seconds. The control function writes
    JavaScript's toISOString() ("...:59.000Z") for stop/play requests; rejecting the
    milliseconds made every owner stop and every late /play silently ignored."""
    if not s:
        return None
    for fmt in ("%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S.%fZ"):
        try:
            return dt.datetime.strptime(s, fmt).replace(tzinfo=dt.timezone.utc)
        except ValueError:
            pass
    return None


def atomic_write(path: Path, data: str | bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data.encode() if isinstance(data, str) else data)
    with tmp.open("rb") as fh:
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def read_json(path: Path, default=None):
    try:
        return json.loads(path.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def sh(cmd: list[str], timeout: int = 120, check: bool = True, capture: bool = True) -> subprocess.CompletedProcess:
    log.debug("run %s", cmd)
    return subprocess.run(cmd, timeout=timeout, check=check, text=True,
                          stdout=subprocess.PIPE if capture else None, stderr=subprocess.STDOUT if capture else None)


def load_env() -> dict:
    env = {}
    for line in ENV_FILE.read_text().splitlines():
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip()
    return env


# ───────────────────────────── reporting ─────────────────────────────────────
class Reporter:
    def __init__(self, az: Azure, container: str, boot_id: str):
        self.az, self.container, self.boot_id = az, container, boot_id
        self.fields: dict = {"boot_id": boot_id, "boot_time": iso()}
        self.last_push = 0.0

    def set(self, push: bool = True, **kw) -> None:
        self.fields.update(kw)
        if "phase" in kw:
            log.info("phase → %s %s", kw["phase"], {k: v for k, v in kw.items() if k != "phase"})
        if push:
            self.push()

    def push(self) -> None:
        self.fields["ts"] = iso()
        atomic_write(STATE / "heartbeat.json", json.dumps(self.fields, indent=1, sort_keys=True))
        try:
            self.az.put_json(self.container, "heartbeat.json", self.fields)
            self.last_push = time.time()
        except Exception as e:  # noqa: BLE001 — reporting must never kill the agent
            log.warning("heartbeat upload failed: %s", e)


# ───────────────────────────── releases ──────────────────────────────────────
def manifest(release_id: str) -> dict:
    return json.loads((RELEASES / release_id / "release.json").read_text())


def release_state() -> dict:
    return read_json(STATE / "release.json", {"current": None, "previous": None, "last_known_good": None,
                                             "failed": {}, "world_release": None})


def save_release_state(s: dict) -> None:
    atomic_write(STATE / "release.json", json.dumps(s, indent=1, sort_keys=True))


def cf_server_files(m: dict) -> list[dict]:
    """CurseForge extras the server downloads itself (via itzg CURSEFORGE_FILES)."""
    return [f for f in (m.get("curseforge_extras") or {}).get("files", [])
            if f["side"] in ("both", "server") and f["download"] == "api"]


def cf_server_excludes(m: dict) -> list[int]:
    """Pack mods removed from the server: explicit excludes + pack copies replaced by a newer extra."""
    cfx = m.get("curseforge_extras") or {}
    out = [x["project"] for x in cfx.get("exclude", [])]
    out += [f["project"] for f in cfx.get("files", []) if f.get("replaces_filename") and f["side"] in ("both", "server")]
    return sorted(set(out))


def cf_sync_key(m: dict) -> str:
    """Changes whenever the CurseForge modpack, its server extras or exclusions change."""
    return hashlib.sha256(json.dumps({"modpack": m.get("modpack"), "files": [[f["project"], f["file"]] for f in cf_server_files(m)],
                                      "exclude": cf_server_excludes(m)}, sort_keys=True).encode()).hexdigest()


def world_signature(m: dict) -> dict:
    """What a world depends on: MC version, loader, server-side mod set."""
    sig = {"minecraft": m["minecraft"], "loader": [m["loader"]["type"], m["loader"]["version"]],
           "modpack": m.get("modpack"),
           "mods": sorted((x["project_id"], x["version_id"]) for x in m["server_mods"]),
           "custom": sorted((a["id"], a["sha256"]) for a in m.get("custom_artifacts", []) if a["kind"] == "mod")}
    cfx = m.get("curseforge_extras") or {}
    if cfx.get("files") or cfx.get("exclude"):
        sig["curseforge_extras"] = {"files": sorted((f["project"], f["file"]) for f in cfx.get("files", [])
                                                    if f["side"] in ("both", "server")),
                                    "exclude": cf_server_excludes(m)}
    return sig


def download_url(url: str, dest: Path, sha512: str, size: int) -> None:
    host = urllib.request.urlparse(url).hostname
    if host != "cdn.modrinth.com":
        raise RuntimeError(f"refusing download from {host}")
    tmp = dest.with_suffix(".part")
    h = hashlib.sha512()
    last = None
    for attempt in range(4):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "minecraft-azure-agent/1.0"})
            with urllib.request.urlopen(req, timeout=120) as r, tmp.open("wb") as fh:
                h = hashlib.sha512()
                while chunk := r.read(1 << 20):
                    fh.write(chunk)
                    h.update(chunk)
            break
        except OSError as e:
            last = e
            time.sleep(2 ** attempt)
    else:
        raise RuntimeError(f"download failed {url}: {last}")
    if h.hexdigest() != sha512 or tmp.stat().st_size != size:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"hash/size mismatch for {dest.name}")
    os.replace(tmp, dest)


CF_KEY_FILE = Path("/srv/mc/secrets/cf_api_key")
MC_UID = MC_GID = 1000   # the itzg container runs Minecraft as this user


def give_to_minecraft(path: Path, stop_at: Path) -> None:
    """The agent runs as root; files it creates in data/ must belong to the container user, or mods
    that rewrite their own config at startup (e.g. Mobs of Mythology via AzureLib) crash on
    "Permission denied". Also fixes the directories between stop_at and path (stop_at itself is left
    alone: itzg decides whether to re-own all of /data by looking at /data's own owner)."""
    if os.geteuid() != 0:
        return
    p = path
    while p != stop_at and stop_at in p.parents:
        os.chown(p, MC_UID, MC_GID)
        p = p.parent


def give_tree_to_minecraft(root: Path) -> None:
    """Make a whole directory tree (e.g. the smoke-test copy of the world, which copytree creates as
    root) owned by the container user, exactly like the real data directory."""
    if os.geteuid() != 0:
        return
    os.chown(root, MC_UID, MC_GID, follow_symlinks=False)
    for dirpath, dirnames, filenames in os.walk(root):
        for n in dirnames + filenames:
            os.chown(os.path.join(dirpath, n), MC_UID, MC_GID, follow_symlinks=False)


def prepare_mods(az: Azure, env: dict, m: dict) -> Path:
    """Materialise managed/<release>/mods with verified files (cache by hash)."""
    if (m.get("modpack") or {}).get("source") == "curseforge":
        # CurseForge API key lives only in a private blob; hand it to the container as a file
        key = az.get_blob(env["VMCONTROL_CONTAINER"], "secrets/curseforge.key").strip()
        CF_KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(CF_KEY_FILE, key)
        os.chown(CF_KEY_FILE, MC_UID, MC_GID)
        os.chmod(CF_KEY_FILE, 0o400)
    out = MANAGED / m["release_id"] / "mods"
    if (out.parent / ".complete").exists():
        return out
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    MODCACHE.mkdir(parents=True, exist_ok=True)
    for mod in m["server_mods"]:
        cached = MODCACHE / mod["sha512"][:32]
        if not cached.exists():
            log.info("downloading %s %s", mod["title"], mod["version_number"])
            download_url(mod["url"], cached, mod["sha512"], mod["size"])
        shutil.copy2(cached, out / mod["filename"])
    for a in m.get("custom_artifacts", []):
        if a["kind"] != "mod":
            continue
        cached = MODCACHE / f"custom-{a['sha256'][:32]}"
        if not cached.exists():
            az.download_to(env["RELEASES_CONTAINER"], f"custom/{a['id']}/{a['filename']}", cached, a["sha256"])
        shutil.copy2(cached, out / a["filename"])
    (out.parent / ".complete").write_text(iso())
    return out


def custom_mod_names(m: dict) -> list[str]:
    return sorted(a["filename"] for a in m.get("custom_artifacts", []) if a["kind"] == "mod")


def prune_custom_mods(m: dict, data_dir: Path, state_path: Path) -> None:
    """With a modpack, itzg copies /mods/* into data/mods but never removes them, and REMOVE_OLD_MODS
    would wipe the modpack. So we delete only the custom jars that WE installed earlier and that the
    current release no longer lists."""
    if not m.get("modpack"):
        return
    before = set(read_json(state_path, []) or [])
    now = set(custom_mod_names(m))
    for name in sorted(before - now):
        p = data_dir / "mods" / name
        if p.is_file():
            p.unlink()
            log.info("removed custom mod %s (no longer in the release)", name)
    atomic_write(state_path, json.dumps(sorted(now)))


def clear_stale_cf_files(m: dict, data_dir: Path) -> None:
    """itzg only manages CURSEFORGE_FILES while the variable is set. When a release drops ALL extras
    (e.g. a rollback), the jars it installed earlier would stay in mods/ next to the pack's own copies
    (duplicate GeckoLib/Fabric API = crash). Remove exactly the files its manifest lists."""
    manifest_path = data_dir / ".curseforge-files-manifest.json"
    if cf_server_files(m) or not manifest_path.exists():
        return
    man = read_json(manifest_path, {}) or {}
    for rel in man.get("files", []):
        parts = Path(rel).parts
        if len(parts) != 2 or parts[0] != "mods" or not rel.endswith(".jar"):
            log.warning("not removing unexpected manifest entry %r", rel)
            continue
        p = data_dir / rel
        if p.is_file():
            p.unlink()
            log.info("removed %s (CurseForge extra no longer in the release)", rel)
    manifest_path.unlink()


# ───────────────────────────── managed files ─────────────────────────────────
def sync_managed_files(m: dict, data_dir: Path, owned_path: Path) -> None:
    """Copy server overrides + datapacks into data_dir, tracking ownership so a
    removal in Git removes only files WE previously installed."""
    rel_dir = RELEASES / m["release_id"]
    owned = read_json(owned_path, {})
    desired: dict[str, str] = {}
    level = m["server"]["level_name"]
    for key, h in m["files"].items():
        if key.startswith("server-overrides/"):
            dest_rel = key[len("server-overrides/"):]
        elif key.startswith("datapacks/"):
            dest_rel = f"{level}/datapacks/{key[len('datapacks/'):]}"
        else:
            continue
        if ".." in Path(dest_rel).parts or dest_rel.startswith("/"):
            raise RuntimeError(f"unsafe managed path {dest_rel}")
        desired[dest_rel] = h
    for dest_rel, h in desired.items():
        src = rel_dir / (("server-overrides/" + dest_rel) if not dest_rel.startswith(f"{level}/datapacks/")
                         else "datapacks/" + dest_rel[len(f"{level}/datapacks/"):])
        dst = data_dir / dest_rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        if dst.exists() and dest_rel not in owned:
            log.warning("overriding pre-existing unmanaged file %s (now managed)", dest_rel)
        shutil.copyfile(src, dst)
        give_to_minecraft(dst, data_dir)
    for dest_rel in set(owned) - set(desired):
        p = data_dir / dest_rel
        if p.is_file() and hashlib.sha256(p.read_bytes()).hexdigest() == owned[dest_rel]:
            p.unlink()
            log.info("removed managed file %s", dest_rel)
        elif p.exists():
            log.warning("not removing %s: modified on the server since install", dest_rel)
    atomic_write(owned_path, json.dumps(desired, indent=1, sort_keys=True))


# ───────────────────────────── docker ────────────────────────────────────────
def compose_env(m: dict, cf_force_sync: bool = False) -> dict:
    s, p = m["server"], m["players"]
    props = {"player-idle-timeout": str(s["afk_kick_minutes"])}
    for k, v in sorted(s.get("extra_properties", {}).items()):
        props[k] = str(v).lower() if isinstance(v, bool) else str(v)
    env = {
        "EULA": "TRUE" if m["eula_accepted"] else "FALSE",
        "TYPE": m["loader"]["type"].upper(),
        "VERSION": m["minecraft"],
        "FABRIC_LOADER_VERSION": m["loader"]["version"],
        "FABRIC_LAUNCHER_VERSION": m["loader"]["installer_version"],
        "INIT_MEMORY": m["runtime"]["memory_initial"],
        "MAX_MEMORY": m["runtime"]["memory_max"],
        "MOTD": s["motd"],
        "DIFFICULTY": s["difficulty"],
        "MODE": s["gamemode"],
        "HARDCORE": str(s["hardcore"]).lower(),
        "PVP": str(s["pvp"]).lower(),
        "MAX_PLAYERS": str(s["max_players"]),
        "VIEW_DISTANCE": str(s["view_distance"]),
        "SIMULATION_DISTANCE": str(s["simulation_distance"]),
        "SPAWN_PROTECTION": str(s["spawn_protection"]),
        "LEVEL": s["level_name"],
        "ONLINE_MODE": "TRUE",
        "ENABLE_WHITELIST": "TRUE" if p.get("whitelist_enabled", True) else "FALSE",
        "ENFORCE_WHITELIST": "TRUE" if p.get("whitelist_enabled", True) else "FALSE",
        "EXISTING_WHITELIST_FILE": "SYNCHRONIZE",
        "EXISTING_OPS_FILE": "SYNCHRONIZE",
        "ENABLE_RCON": "TRUE",          # bound inside the container network only; random password per start
        "REMOVE_OLD_MODS": "TRUE",
        "REMOVE_OLD_MODS_INCLUDE": "*.jar",
        "STOP_DURATION": "180",
        "ENABLE_AUTOPAUSE": "FALSE",
        "ENABLE_AUTOSTOP": "FALSE",
        "CUSTOM_SERVER_PROPERTIES": "\n".join(f"{k}={v}" for k, v in props.items()),
        "TZ": "UTC",
    }
    if m.get("modpack"):
        # itzg installs the pinned modpack itself (server-side files only)
        if m["modpack"].get("source") == "curseforge":
            env["TYPE"] = "AUTO_CURSEFORGE"
            env["CF_SLUG"] = m["modpack"]["project"]
            env["CF_FILE_ID"] = m["modpack"]["version"]
            env["CF_OVERRIDES_SKIP_EXISTING"] = "TRUE"   # keep our managed config/ files (e.g. seasons.json)
            extra = cf_server_files(m)
            if extra:
                env["CURSEFORGE_FILES"] = ",".join(f"{f['project']}:{f['file']}" for f in extra)
            excl = cf_server_excludes(m)
            if excl:
                env["CF_EXCLUDE_MODS"] = ",".join(str(x) for x in excl)
            if cf_force_sync:
                # itzg ignores changed excludes on an already-installed pack unless forced. Only forced when
                # the CurseForge mod set changed, so a CurseForge API outage can't block a normal start.
                env["CF_FORCE_SYNCHRONIZE"] = "TRUE"
        else:
            env["TYPE"] = "MODRINTH"
            env["MODRINTH_MODPACK"] = m["modpack"]["project"]
            env["MODRINTH_VERSION"] = m["modpack"]["version"]
        for k in ("FABRIC_LOADER_VERSION", "FABRIC_LAUNCHER_VERSION", "REMOVE_OLD_MODS", "REMOVE_OLD_MODS_INCLUDE"):
            env.pop(k, None)
    if s.get("seed") not in (None, ""):
        env["SEED"] = str(s["seed"])
    if p["whitelist"]:
        env["WHITELIST"] = ",".join(p["whitelist"])
    if p["operators"]:
        env["OPS"] = ",".join(p["operators"])
    return env


def write_compose(m: dict, name: str, data_dir: Path, mods_dir: Path, publish: bool, cf_force_sync: bool = False) -> Path:
    # Without a modpack, /mods holds every server mod. With a modpack, itzg installs the pack itself and
    # /mods only carries our private custom jars (e.g. mods whose authors block API downloads).
    mount_mods = not m.get("modpack") or bool(custom_mod_names(m))
    svc = {
        "image": m["runtime"]["image"],
        "container_name": name,
        "environment": compose_env(m, cf_force_sync),
        "volumes": [f"{data_dir}:/data"] + ([f"{mods_dir}:/mods:ro"] if mount_mods else []),
        "stop_grace_period": "200s",
        "restart": "no",
        "stdin_open": True,
        "tty": True,
        "logging": {"driver": "json-file", "options": {"max-size": "20m", "max-file": "3"}},
    }
    if (m.get("modpack") or {}).get("source") == "curseforge":
        # "$" must be doubled or docker compose would try to interpolate it
        svc["environment"]["CF_API_KEY"] = CF_KEY_FILE.read_text().strip().replace("$", "$$")
    if publish:
        svc["ports"] = ["25565:25565/tcp"]   # game port only; RCON (25575) is never published
    doc = {"name": name, "services": {"mc": svc}}
    path = RUN / f"{name}.compose.json"
    atomic_write(path, json.dumps(doc, indent=1))
    return path


class Server:
    def __init__(self, name: str, compose: Path):
        self.name, self.compose = name, compose

    def up(self) -> None:
        sh(["docker", "compose", "-f", str(self.compose), "up", "-d", "--remove-orphans"], timeout=900)

    def stop(self) -> int | None:
        """Graceful stop (SIGTERM → wrapper sends `stop` → world save). Returns exit code."""
        try:
            sh(["docker", "compose", "-f", str(self.compose), "stop", "-t", str(STOP_TIMEOUT)], timeout=STOP_TIMEOUT + 60)
        except subprocess.SubprocessError as e:
            log.error("compose stop failed: %s", e)
        return self.exit_code()

    def down(self) -> None:
        sh(["docker", "compose", "-f", str(self.compose), "down"], timeout=300, check=False)

    def inspect(self) -> dict | None:
        r = sh(["docker", "inspect", self.name], check=False, timeout=30)
        if r.returncode != 0:
            return None
        return json.loads(r.stdout)[0]["State"]

    def running(self) -> bool:
        st = self.inspect()
        return bool(st and st.get("Running"))

    def exit_code(self) -> int | None:
        st = self.inspect()
        return None if not st or st.get("Running") else st.get("ExitCode")

    def health(self) -> bool:
        return sh(["docker", "exec", self.name, "mc-health"], check=False, timeout=30).returncode == 0

    def rcon(self, *cmd: str, timeout: int = 20) -> str:
        r = sh(["docker", "exec", self.name, "rcon-cli", *cmd], check=False, timeout=timeout)
        if r.returncode != 0:
            raise RuntimeError(f"rcon failed ({r.returncode}): {r.stdout.strip()[:200]}")
        return r.stdout

    def players(self) -> tuple[int, list[str]]:
        out = self.rcon("list")
        mm = re.search(r"There are (\d+) of a max of \d+ players online:?\s*(.*)", out)
        if not mm:
            raise RuntimeError(f"unexpected list output: {out.strip()[:200]}")
        names = [n.strip() for n in mm.group(2).split(",") if n.strip()]
        return int(mm.group(1)), names

    def say(self, msg: str) -> None:
        try:
            self.rcon("say", msg)
        except Exception as e:  # noqa: BLE001
            log.warning("say failed: %s", e)

    def logs_tail(self, n: int = 200) -> str:
        r = sh(["docker", "logs", "--tail", str(n), self.name], check=False, timeout=30)
        return r.stdout or ""

    def wait_ready(self, timeout: int, reporter: Reporter | None = None) -> bool:
        deadline = time.time() + timeout
        while time.time() < deadline:
            st = self.inspect()
            if st and not st.get("Running") and st.get("Status") == "exited":
                log.error("container exited during startup (code %s)", st.get("ExitCode"))
                return False
            if self.health():
                try:
                    self.players()
                    return True
                except Exception:  # noqa: BLE001
                    pass
            if reporter and time.time() - reporter.last_push > 60:
                reporter.push()
            time.sleep(10)
        return False


# ───────────────────────────── backups ───────────────────────────────────────
BACKUP_EXCLUDE = {"mods", "libraries", "versions", ".fabric", "logs", "crash-reports", ".cache", "debug"}


def make_backup(az: Azure, env: dict, m: dict | None, reason: str, data_dir: Path = DATA) -> dict:
    """Consistent backup of a STOPPED server. Bounded in time; returns a result dict."""
    started = time.time()
    deadline = started + BACKUP_DEADLINE
    BACKUPS.mkdir(parents=True, exist_ok=True)
    rel = m["release_id"] if m else "none"
    name = f"world-{utcnow().strftime('%Y%m%dT%H%M%SZ')}-{rel}-{reason}.tar.zst"
    local = BACKUPS / name
    items = sorted(p.name for p in data_dir.iterdir() if p.name not in BACKUP_EXCLUDE and not p.name.endswith(".jar"))
    if not items:
        return {"ok": True, "skipped": "empty data dir"}
    try:
        sh(["tar", "--zstd", "-cf", str(local), "-C", str(data_dir), *items], timeout=max(60, int(deadline - time.time())))
        sha = az.upload_file(env["BACKUPS_CONTAINER"], f"world/{name}", local, deadline,
                             metadata={"release": rel, "reason": reason, "minecraft": m["minecraft"] if m else ""})
        result = {"ok": True, "name": f"world/{name}", "bytes": local.stat().st_size, "sha256": sha,
                  "seconds": round(time.time() - started)}
    except Exception as e:  # noqa: BLE001 — backups must never keep compute running
        log.error("backup failed: %s", e)
        result = {"ok": False, "error": str(e)[:300], "local": str(local) if local.exists() else None}
    # keep only the newest local copies (data disk space)
    locals_ = sorted(BACKUPS.glob("world-*.tar.zst"))
    for old in locals_[:-KEEP_LOCAL_BACKUPS]:
        old.unlink(missing_ok=True)
    atomic_write(STATE / "last-backup.json", json.dumps({**result, "at": iso()}, indent=1))
    return result


# ───────────────────────────── the agent ─────────────────────────────────────
class Agent:
    def __init__(self, env: dict, candidate: str | None):
        self.env = env
        self.az = Azure(env["STORAGE_ACCOUNT"], env["VM_IDENTITY_CLIENT_ID"])
        self.boot_id = (Path("/proc/sys/kernel/random/boot_id").read_text().strip()
                        if Path("/proc/sys/kernel/random/boot_id").exists() else iso())
        self.rep = Reporter(self.az, env["VMREPORT_CONTAINER"], self.boot_id)
        self.candidate = candidate
        self.server: Server | None = None
        self.m: dict | None = None
        self.started_at = time.time()
        self.ready_at: float | None = None
        self.crash_restarts = 0
        self.any_player_seen = False
        self.warned: set[int] = set()
        self.shutting_down = False

    def directives(self) -> dict:
        try:
            return self.az.get_json(self.env["VMCONTROL_CONTAINER"], "directives.json", {}) or {}
        except Exception as e:  # noqa: BLE001
            log.warning("could not read directives: %s", e)
            return read_json(STATE / "directives.json", {}) or {}

    # ---- release application -------------------------------------------
    def apply_candidate(self) -> None:
        rs = release_state()
        cand = self.candidate
        if not cand or cand == rs["current"]:
            return
        if cand in rs.get("failed", {}):
            log.warning("candidate %s previously failed (%s); staying on %s", cand, rs["failed"][cand], rs["current"])
            self.rep.set(update_status=f"failed: {rs['failed'][cand]}", pending_release=cand)
            return
        new = manifest(cand)
        if not new.get("eula_accepted"):
            rs["failed"][cand] = "EULA not accepted"
            save_release_state(rs)
            return
        self.rep.set(phase="applying_update", pending_release=cand)
        try:
            prepare_mods(self.az, self.env, new)
        except Exception as e:  # noqa: BLE001
            log.error("release %s download/verify failed: %s", cand, e)
            if rs["current"]:
                self.rep.set(update_status=f"download failed: {e}"[:200])
                return  # transient: keep last good, retry next boot (not marked failed)
            raise

        level = new["server"]["level_name"]
        world_exists = (DATA / level / "level.dat").exists()
        old = manifest(rs["current"]) if rs["current"] else None
        world_affecting = old is None or world_signature(old) != world_signature(new)

        if world_exists:
            b = make_backup(self.az, self.env, old, "pre-update")
            if not b["ok"]:
                self.rep.set(update_status="pre-update backup failed; update postponed")
                return
            if world_affecting:
                ok, why = self.smoke_test(new)
                if not ok:
                    rs["failed"][cand] = f"test start on a copy of the world failed: {why}"
                    save_release_state(rs)
                    self.rep.set(update_status=rs["failed"][cand])
                    return
        rs.update(previous=rs["current"], current=cand, world_affecting_switch=world_affecting and world_exists)
        if rs.get("last_known_good") is None:
            rs["last_known_good"] = rs["previous"]
        save_release_state(rs)
        self.rep.set(update_status=f"applied {cand}", pending_release=None)

    def smoke_test(self, new: dict) -> tuple[bool, str]:
        """Start the candidate against a COPY of the world, never the real one."""
        self.rep.set(phase="testing_update")
        if SMOKE.exists():
            shutil.rmtree(SMOKE)
        sdata = SMOKE / "data"
        shutil.copytree(DATA, sdata, symlinks=True, ignore=shutil.ignore_patterns("logs", "crash-reports"))
        give_tree_to_minecraft(sdata)   # copytree runs as root; the copy must match the real ownership
        sync_managed_files(new, sdata, SMOKE / "owned.json")
        if (STATE / "custom-mods.json").exists():
            shutil.copyfile(STATE / "custom-mods.json", SMOKE / "custom-mods.json")
        prune_custom_mods(new, sdata, SMOKE / "custom-mods.json")
        clear_stale_cf_files(new, sdata)
        mods = prepare_mods(self.az, self.env, new)
        force = (read_json(STATE / "cf-sync.json", {}) or {}).get("key") != cf_sync_key(new)
        comp = write_compose(new, "mc-smoke", sdata, mods, publish=False, cf_force_sync=force)
        srv = Server("mc-smoke", comp)
        try:
            srv.up()
            ok = srv.wait_ready(SMOKE_TIMEOUT, self.rep)
            why = "" if ok else "did not become ready: " + srv.logs_tail(15).replace("\n", " | ")[-300:]
            srv.stop()
            return ok, why
        except Exception as e:  # noqa: BLE001
            return False, str(e)[:300]
        finally:
            srv.down()
            shutil.rmtree(SMOKE, ignore_errors=True)

    # ---- server lifecycle -----------------------------------------------
    def start_server(self, release_id: str) -> bool:
        m = manifest(release_id)
        self.m = m
        mods = prepare_mods(self.az, self.env, m)
        DATA.mkdir(parents=True, exist_ok=True)
        if m["players"].get("whitelist_enabled", True) and not m["players"]["whitelist"]:
            # empty list = nobody; itzg skips syncing an empty list, so clear it ourselves
            (DATA / "whitelist.json").write_text("[]\n")
        if not m["players"]["operators"]:
            (DATA / "ops.json").write_text("[]\n")
        sync_managed_files(m, DATA, STATE / "owned-files.json")
        prune_custom_mods(m, DATA, STATE / "custom-mods.json")
        clear_stale_cf_files(m, DATA)
        force = (read_json(STATE / "cf-sync.json", {}) or {}).get("key") != cf_sync_key(m)
        comp = write_compose(m, "mc", DATA, mods, publish=True, cf_force_sync=force)
        self.server = Server("mc", comp)
        self.rep.set(phase="starting_minecraft", release=release_id, minecraft=m["minecraft"])
        self.server.up()
        ok = self.server.wait_ready(READY_TIMEOUT, self.rep)
        if ok:
            if force:
                atomic_write(STATE / "cf-sync.json", json.dumps({"key": cf_sync_key(m), "release": release_id, "at": iso()}))
            self.ready_at = time.time()
            self.rep.set(phase="ready", players=0, player_names=[], ready_at=iso())
        return ok

    def os_updates(self) -> None:
        """Install Ubuntu security updates at boot, BEFORE Minecraft starts.
        The daily apt timers are off on this VM because their mid-game service
        restarts (needrestart) killed the running server. needrestart is set to
        list-only, so nothing gets restarted behind our back here either."""
        try:
            Path("/etc/needrestart/conf.d").mkdir(parents=True, exist_ok=True)
            Path("/etc/needrestart/conf.d/99-no-auto-restart.conf").write_text("$nrconf{restart} = 'l';\n")
            self.rep.set(phase="booting", note="installing OS security updates")
            sh(["apt-get", "update", "-q"], timeout=180, check=False)
            sh(["unattended-upgrade"], timeout=600, check=False)
        except Exception as e:  # never block the game on this
            log.warning("OS updates skipped: %s", e)

    def boot(self) -> None:
        for d in (STATE, RELEASES, MANAGED, BACKUPS, RUN):
            d.mkdir(parents=True, exist_ok=True)
        self.rep.set(phase="booting", candidate=self.candidate)
        self.os_updates()
        self.apply_candidate()
        rs = release_state()
        if not rs["current"]:
            self.rep.set(phase="failed", error="no usable release")
            return self.shutdown("no-release", graceful=False)
        if self.start_server(rs["current"]):
            if rs.get("previous") != rs.get("last_known_good") or rs.get("last_known_good") != rs["current"]:
                rs["last_known_good"] = rs["current"]
                save_release_state(rs)
            return self.monitor()
        # did not become ready
        tail = self.server.logs_tail(30) if self.server else ""
        log.error("minecraft failed to become ready:\n%s", tail)
        self.server and self.server.stop()
        if rs.get("previous") and rs["previous"] != rs["current"] and not rs.get("world_affecting_switch"):
            # config-only update: safe to roll back automatically
            bad = rs["current"]
            rs["failed"][bad] = "server did not start; rolled back automatically"
            rs.update(current=rs["previous"], previous=bad)
            save_release_state(rs)
            self.rep.set(update_status=f"{bad} failed to start; rolled back")
            if self.start_server(rs["current"]):
                return self.monitor()
        self.rep.set(phase="failed", error="minecraft did not become ready", log_tail=tail[-1500:])
        self.shutdown("start-failed", graceful=False)

    def monitor(self) -> None:
        idle_minutes = self.m["lifecycle"]["idle_shutdown_minutes"]
        grace_minutes = self.m["lifecycle"]["startup_grace_minutes"]
        idle_since = time.monotonic()
        query_fail_since: float | None = None
        last_directives = 0.0
        d: dict = {}
        while True:
            now_m = time.monotonic()
            # crash detection
            if not self.server.running():
                code = self.server.exit_code()
                log.error("minecraft container stopped unexpectedly (exit %s)", code)
                if self.crash_restarts < MAX_CRASH_RESTARTS:
                    self.crash_restarts += 1
                    self.rep.set(phase="restarting_after_crash", crash_restarts=self.crash_restarts)
                    self.server.up()
                    if self.server.wait_ready(READY_TIMEOUT, self.rep):
                        self.rep.set(phase="ready")
                        idle_since = time.monotonic()
                        continue
                self.rep.set(phase="failed", error=f"crashed repeatedly (exit {code})")
                return self.shutdown("crash", graceful=False)

            # player query — a failure is NOT zero players
            try:
                count, names = self.server.players()
                query_fail_since = None
                if count > 0:
                    idle_since = None
                    self.any_player_seen = True
                elif idle_since is None:
                    idle_since = now_m
                self.rep.set(push=False, players=count, player_names=names, query_error=None)
            except Exception as e:  # noqa: BLE001
                query_fail_since = query_fail_since or now_m
                self.rep.set(push=False, query_error=str(e)[:200])
                log.warning("player query failed: %s", e)
                if now_m - query_fail_since > QUERY_FAIL_SHUTDOWN:
                    self.rep.set(phase="failed", error="server unresponsive to player queries")
                    return self.shutdown("unresponsive", graceful=True)

            # idle / grace countdown
            threshold = (idle_minutes if self.any_player_seen else max(idle_minutes, grace_minutes)) * 60
            idle_for = (now_m - idle_since) if (idle_since is not None and query_fail_since is None) else 0
            self.rep.set(push=False, idle_seconds=int(idle_for), idle_threshold_seconds=threshold,
                         phase="ready" if idle_for == 0 else "idle_countdown")

            # directives (deadline, owner stop) every minute
            if time.time() - last_directives > 55:
                d = self.directives()
                atomic_write(STATE / "directives.json", json.dumps(d))
                last_directives = time.time()
            deadline = parse_iso(d.get("deadline"))
            if deadline:
                left = (deadline - utcnow()).total_seconds()
                for mins in (15, 5, 1):
                    if left <= mins * 60 and mins not in self.warned and left > 0:
                        self.warned.add(mins)
                        self.server.say(f"🥃 Se acaba el tiempo de juego en {mins} minuto(s). Ricky gei va a guardar y apagar el server.")
                if left <= 0:
                    return self.shutdown("runtime-limit", graceful=True)
            stop_at = parse_iso(d.get("stop_requested_at"))
            if stop_at and stop_at.timestamp() > self.started_at - 5:
                self.server.say("🥃 Sangugon pidió apagar el server. Se guarda y se apaga en 60 segundos.")
                time.sleep(60)
                return self.shutdown("owner-stop", graceful=True)

            if idle_for >= threshold:
                if self.shutdown_intent(d):
                    return self.shutdown("idle", graceful=True)
                idle_since = time.monotonic()  # cancelled: restart the countdown

            if time.time() - self.rep.last_push > 55:
                self.rep.push()
            time.sleep(POLL_SECONDS)

    def shutdown_intent(self, d: dict) -> bool:
        """Short intent phase so a late /play or a joining player cancels the stop."""
        intent_at = utcnow()
        self.rep.set(phase="shutdown_intent", intent_at=iso(intent_at))
        time.sleep(INTENT_WAIT)
        d = self.directives()
        play = parse_iso(d.get("play_requested_at"))
        if play and (intent_at - play).total_seconds() < 5 * 60:
            log.info("shutdown cancelled: /play at %s", d.get("play_requested_at"))
            self.rep.set(phase="ready", cancelled_shutdown=iso())
            return False
        try:
            count, _ = self.server.players()
        except Exception as e:  # noqa: BLE001
            log.warning("final player check failed (%s); postponing shutdown", e)
            self.rep.set(phase="ready")
            return False
        if count > 0:
            log.info("shutdown cancelled: %d player(s) joined", count)
            self.rep.set(phase="ready")
            return False
        return True

    def shutdown(self, reason: str, graceful: bool) -> None:
        if self.shutting_down:
            return
        self.shutting_down = True
        self.rep.set(phase="stopping", stop_reason=reason, stop_started=iso())
        clean = False
        if self.server and self.server.running():
            if graceful:
                self.server.say("🥃 Ricky gei está guardando y apagando el server. Usa /pomos-jugar en Discord para prenderlo otra vez.")
                time.sleep(3)
            code = self.server.stop()
            tail = self.server.logs_tail(80)
            clean = code == 0 and ("Saving worlds" in tail or "All dimensions are saved" in tail
                                   or "Stopping server" in tail)
            if not clean:
                log.error("could not confirm a clean save (exit %s)", code)
        elif self.server:
            clean = self.server.exit_code() == 0
        self.rep.set(phase="backing_up", clean_save=clean)
        backup = make_backup(self.az, self.env, self.m, reason if clean else f"{reason}-unclean") \
            if (DATA / (self.m["server"]["level_name"] if self.m else "world") / "level.dat").exists() \
            else {"ok": True, "skipped": "no world"}
        # Persist progress BEFORE asking Azure to deallocate us (we may vanish mid-call).
        self.rep.set(phase="deallocating", clean_save=clean, backup=backup, deallocate_requested=iso())
        atomic_write(STATE / "shutdown.json", json.dumps(self.rep.fields, indent=1))
        for attempt in range(3):
            try:
                self.az.deallocate_self()
                log.info("deallocation requested")
                break
            except Exception as e:  # noqa: BLE001
                log.error("deallocate attempt %d failed: %s", attempt + 1, e)
                time.sleep(20)
        # The external watchdog verifies the terminal state (and deallocates if we failed).
        while True:
            time.sleep(60)
            self.rep.push()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--candidate", help="release id staged by the loader")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", stream=sys.stdout)
    env = load_env()
    agent = Agent(env, args.candidate)

    def on_term(signum, frame):  # systemd stop / host shutdown: save the world first
        log.warning("received signal %s", signum)
        if agent.server and agent.server.running() and not agent.shutting_down:
            agent.server.stop()
        sys.exit(0)
    signal.signal(signal.SIGTERM, on_term)
    try:
        agent.boot()
    except Exception as e:  # noqa: BLE001
        log.exception("agent crashed")
        try:
            agent.rep.set(phase="failed", error=f"agent crashed: {e}"[:300])
        finally:
            pass
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
