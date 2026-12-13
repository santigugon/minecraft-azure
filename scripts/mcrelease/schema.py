"""Strict schema validation for the editable config files.

Every key is declared; unknown keys and invalid values are errors. Messages are
written for people editing YAML on the GitHub website.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

import yaml


class ConfigError(Exception):
    def __init__(self, errors: list[str]):
        super().__init__("\n".join(errors))
        self.errors = errors


MC_VERSION_RE = re.compile(r"^\d+\.\d+(\.\d+)?$")
SEMVERISH_RE = re.compile(r"^\d+\.\d+\.\d+([.+-][0-9A-Za-z.+-]+)?$")
MEM_RE = re.compile(r"^\d{1,3}[MG]$")
IMAGE_RE = re.compile(r"^itzg/minecraft-server:[A-Za-z0-9._-]+@sha256:[0-9a-f]{64}$")
MC_USER_RE = re.compile(r"^[A-Za-z0-9_]{3,16}$")
SLUG_RE = re.compile(r"^[A-Za-z0-9_.-]{2,64}$")
MODRINTH_URL_RE = re.compile(
    r"^https://modrinth\.com/(?:mod|datapack|plugin|resourcepack|shader)/([A-Za-z0-9_.-]{2,64})(?:/version/([A-Za-z0-9_.+-]{1,64}))?/?$"
)
ARTIFACT_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}$")
SAFE_FILENAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,127}$")
PROP_KEY_RE = re.compile(r"^[a-z0-9][a-z0-9.-]{0,63}$")

# server.properties keys controlled by typed settings (may not appear in extra_properties)
MANAGED_PROPS = {
    "motd", "difficulty", "gamemode", "hardcore", "pvp", "max-players", "view-distance",
    "simulation-distance", "spawn-protection", "level-name", "level-seed", "online-mode",
    "white-list", "enforce-whitelist", "enable-rcon", "rcon.password", "rcon.port",
    "server-port", "player-idle-timeout", "enable-query", "query.port", "server-ip",
}

HARD_LIMITS = {"daily_hours": 6, "session_hours": 6, "monthly_hours": 180}


def _type_name(t) -> str:
    return t.__name__ if isinstance(t, type) else "/".join(x.__name__ for x in t)


class _V:
    """Tiny path-aware validator collecting all errors."""

    def __init__(self, file: str):
        self.file = file
        self.errors: list[str] = []

    def err(self, path: str, msg: str) -> None:
        self.errors.append(f"{self.file}: `{path}`: {msg}")

    def obj(self, data: Any, path: str, required: dict, optional: dict | None = None) -> dict:
        optional = optional or {}
        if not isinstance(data, dict):
            self.err(path or "(root)", f"must be a mapping, got {type(data).__name__}")
            return {}
        for k in data:
            if k not in required and k not in optional:
                allowed = ", ".join(sorted([*required, *optional]))
                self.err(f"{path}.{k}" if path else str(k), f"unknown key (allowed: {allowed})")
        out = {}
        for k, t in required.items():
            p = f"{path}.{k}" if path else k
            if k not in data:
                self.err(p, "is required")
                continue
            out[k] = self._typed(data[k], p, t)
        for k, (t, default) in optional.items():
            p = f"{path}.{k}" if path else k
            out[k] = self._typed(data[k], p, t) if k in data else default
        return out

    def _typed(self, v: Any, p: str, t):
        if t is Any:
            return v
        ts = t if isinstance(t, tuple) else (t,)
        # bool is a subclass of int: don't accept true for an int field
        if isinstance(v, bool) and bool not in ts:
            self.err(p, f"must be {_type_name(t)}, got boolean")
            return v
        if not isinstance(v, ts):
            self.err(p, f"must be {_type_name(t)}, got {type(v).__name__ if v is not None else 'nothing'}")
        return v

    def check(self, cond: bool, path: str, msg: str) -> None:
        if not cond:
            self.err(path, msg)

    def int_range(self, v: Any, path: str, lo: int, hi: int) -> None:
        if isinstance(v, int) and not isinstance(v, bool) and not (lo <= v <= hi):
            self.err(path, f"must be between {lo} and {hi}, got {v}")


@dataclass
class Config:
    server: dict
    mods: list[dict]
    artifacts: list[dict]


def load_yaml(path: Path) -> Any:
    try:
        with path.open("r", encoding="utf-8") as fh:
            return yaml.safe_load(fh)
    except yaml.YAMLError as e:
        raise ConfigError([f"{path.name}: invalid YAML: {e}"]) from e


def validate_server(data: Any) -> dict:
    v = _V("server.yaml")
    root = v.obj(
        data, "",
        {"eula_accepted": bool, "minecraft": dict, "loader": dict, "runtime": dict,
         "server": dict, "players": dict, "lifecycle": dict, "limits": dict},
        {"modpack": ((dict, type(None)), None)},
    )
    modpack = None
    if isinstance(root.get("modpack"), dict):
        modpack = v.obj(root["modpack"], "modpack", {"project": str, "version": str, "name": str},
                        {"source": (str, "modrinth")})
        v.check(modpack.get("source") in ("modrinth", "curseforge"), "modpack.source", "modrinth or curseforge")
        if isinstance(modpack.get("project"), str):
            v.check(bool(SLUG_RE.match(modpack["project"])), "modpack.project", "modpack slug")
        if isinstance(modpack.get("version"), str):
            pat = r"^[0-9]{4,12}$" if modpack.get("source") == "curseforge" else r"^[A-Za-z0-9]{8}$"
            v.check(bool(re.match(pat, modpack["version"])), "modpack.version",
                    "exact version/file ID, so the pack is pinned")
    if root.get("eula_accepted") is False:
        v.err("eula_accepted", "the server owner must accept the Minecraft EULA (set to true)")

    mc = v.obj(root.get("minecraft", {}), "minecraft", {"version": str})
    if isinstance(mc.get("version"), str):
        v.check(bool(MC_VERSION_RE.match(mc["version"])), "minecraft.version",
                "must be an exact release version like \"26.3\" (quote it!)")

    ld = v.obj(root.get("loader", {}), "loader", {"type": str, "version": str, "installer_version": str})
    v.check(ld.get("type") in ("fabric",), "loader.type", "supported loaders: fabric")
    for k in ("version", "installer_version"):
        if isinstance(ld.get(k), str):
            v.check(bool(SEMVERISH_RE.match(ld[k])), f"loader.{k}", "must be an exact version like 0.20.1")

    rt = v.obj(root.get("runtime", {}), "runtime",
               {"image": str, "java_major": int, "memory_initial": str, "memory_max": str})
    if isinstance(rt.get("image"), str):
        v.check(bool(IMAGE_RE.match(rt["image"])), "runtime.image",
                "must be itzg/minecraft-server:<tag>@sha256:<digest> (pinned by digest)")
    v.int_range(rt.get("java_major"), "runtime.java_major", 17, 30)
    mem = {}
    for k in ("memory_initial", "memory_max"):
        val = rt.get(k)
        if isinstance(val, str):
            if not MEM_RE.match(val):
                v.err(f"runtime.{k}", "must look like 4G or 512M")
            else:
                mem[k] = int(val[:-1]) * (1024 if val[-1] == "G" else 1)
    if "memory_max" in mem:
        v.check(1024 <= mem["memory_max"] <= 20 * 1024, "runtime.memory_max",
                "must be between 1G and 20G (the VM needs the rest for the OS, native memory and backups)")
    if len(mem) == 2:
        v.check(mem["memory_initial"] <= mem["memory_max"], "runtime.memory_initial", "must be <= memory_max")

    sv = v.obj(root.get("server", {}), "server",
               {"motd": str, "difficulty": str, "gamemode": str, "hardcore": bool, "pvp": bool,
                "max_players": int, "view_distance": int, "simulation_distance": int,
                "spawn_protection": int, "level_name": str, "seed": (str, int),
                "afk_kick_minutes": int},
               {"extra_properties": (dict, {})})
    v.check(sv.get("difficulty") in ("peaceful", "easy", "normal", "hard"), "server.difficulty",
            "must be peaceful, easy, normal or hard")
    v.check(sv.get("gamemode") in ("survival", "creative", "adventure", "spectator"), "server.gamemode",
            "must be survival, creative, adventure or spectator")
    v.int_range(sv.get("max_players"), "server.max_players", 1, 100)
    v.int_range(sv.get("view_distance"), "server.view_distance", 2, 32)
    v.int_range(sv.get("simulation_distance"), "server.simulation_distance", 2, 32)
    v.int_range(sv.get("spawn_protection"), "server.spawn_protection", 0, 1000)
    v.int_range(sv.get("afk_kick_minutes"), "server.afk_kick_minutes", 0, 1440)
    if isinstance(sv.get("motd"), str):
        v.check(len(sv["motd"]) <= 120 and "\n" not in sv["motd"], "server.motd", "max 120 characters, one line")
    if isinstance(sv.get("level_name"), str):
        v.check(bool(re.match(r"^[A-Za-z0-9_-]{1,32}$", sv["level_name"])), "server.level_name",
                "letters, digits, _ and - only")
    extra = sv.get("extra_properties") or {}
    if isinstance(extra, dict):
        for k, val in extra.items():
            p = f"server.extra_properties.{k}"
            if not isinstance(k, str) or not PROP_KEY_RE.match(k):
                v.err(p, "invalid server.properties key")
            elif k in MANAGED_PROPS:
                v.err(p, "this property is managed elsewhere in server.yaml or by the system")
            if not isinstance(val, (str, int, float, bool)) or (isinstance(val, str) and "\n" in val):
                v.err(p, "value must be a single-line string, number or boolean")
        sv["extra_properties"] = extra

    pl = v.obj(root.get("players", {}), "players", {"whitelist": list, "operators": list},
               {"whitelist_enabled": (bool, True)})
    for key in ("whitelist", "operators"):
        names = pl.get(key) or []
        if isinstance(names, list):
            seen = set()
            for i, n in enumerate(names):
                if not isinstance(n, str) or not MC_USER_RE.match(n):
                    v.err(f"players.{key}[{i}]", f"{n!r} is not a valid Minecraft username")
                elif n.lower() in seen:
                    v.err(f"players.{key}[{i}]", f"{n} is listed twice")
                else:
                    seen.add(n.lower())
    if isinstance(pl.get("whitelist"), list) and isinstance(pl.get("operators"), list):
        wl = {n.lower() for n in pl["whitelist"] if isinstance(n, str)}
        for n in pl["operators"]:
            if pl.get("whitelist_enabled", True) and isinstance(n, str) and n.lower() not in wl:
                v.err("players.operators", f"{n} is an operator but not on the whitelist")

    lc = v.obj(root.get("lifecycle", {}), "lifecycle",
               {"idle_shutdown_minutes": int, "startup_grace_minutes": int})
    v.int_range(lc.get("idle_shutdown_minutes"), "lifecycle.idle_shutdown_minutes", 5, 60)
    v.int_range(lc.get("startup_grace_minutes"), "lifecycle.startup_grace_minutes", 5, 60)

    lim = v.obj(root.get("limits", {}), "limits", {"daily_hours": (int, float), "session_hours": (int, float),
                                                   "monthly_hours": (int, float)})
    for k, hard in HARD_LIMITS.items():
        val = lim.get(k)
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            v.check(0.5 <= val <= hard, f"limits.{k}", f"must be between 0.5 and the hard ceiling {hard}")

    if v.errors:
        raise ConfigError(v.errors)
    out = {"eula_accepted": root["eula_accepted"], "minecraft": mc, "loader": ld, "runtime": rt,
           "server": sv, "players": pl, "lifecycle": lc, "limits": lim}
    if modpack:
        out["modpack"] = modpack
    return out


def parse_project_ref(ref: str) -> tuple[str, str | None]:
    """Return (slug_or_id, version_from_url)."""
    m = MODRINTH_URL_RE.match(ref.strip())
    if m:
        return m.group(1), m.group(2)
    if SLUG_RE.match(ref) and "/" not in ref:
        return ref, None
    raise ValueError(f"{ref!r} is not a Modrinth slug, project ID, or https://modrinth.com/mod/<slug> URL")


def validate_mods(data: Any) -> list[dict]:
    v = _V("mods.yaml")
    root = v.obj(data, "", {"mods": (list, type(None))})
    out: list[dict] = []
    seen: set[str] = set()
    for i, entry in enumerate(root.get("mods") or []):
        p = f"mods[{i}]"
        e = v.obj(entry, p, {"project": str},
                  {"version": ((str, type(None)), None), "side": (str, "auto"), "note": ((str, type(None)), None)})
        if not isinstance(e.get("project"), str):
            continue
        try:
            slug, url_version = parse_project_ref(e["project"])
        except ValueError as ex:
            v.err(f"{p}.project", str(ex))
            continue
        version = e.get("version") or url_version
        if version is not None and not re.match(r"^[A-Za-z0-9_.+-]{1,64}$", str(version)):
            v.err(f"{p}.version", "invalid version")
        v.check(e.get("side") in ("auto", "both", "server", "client"), f"{p}.side",
                "must be auto, both, server or client")
        if slug.lower() in seen:
            v.err(f"{p}.project", f"{slug} is listed twice")
        seen.add(slug.lower())
        out.append({"project": slug, "version": version, "side": e.get("side", "auto"), "note": e.get("note")})
    if v.errors:
        raise ConfigError(v.errors)
    return out


def validate_artifacts(data: Any) -> list[dict]:
    v = _V("custom-artifacts.yaml")
    root = v.obj(data, "", {"artifacts": (list, type(None))})
    out = []
    ids: set[str] = set()
    for i, entry in enumerate(root.get("artifacts") or []):
        p = f"artifacts[{i}]"
        e = v.obj(entry, p, {"id": str, "filename": str, "sha256": str, "kind": str, "side": str},
                  {"note": ((str, type(None)), None)})
        if isinstance(e.get("id"), str):
            v.check(bool(ARTIFACT_ID_RE.match(e["id"])), f"{p}.id", "lowercase letters, digits and dashes only")
            v.check(e["id"] not in ids, f"{p}.id", "duplicate id")
            ids.add(e["id"])
        if isinstance(e.get("filename"), str):
            v.check(bool(SAFE_FILENAME_RE.match(e["filename"])), f"{p}.filename", "unsafe file name")
            if e.get("kind") == "mod":
                v.check(e["filename"].endswith(".jar"), f"{p}.filename", "mods must be .jar files")
            if e.get("kind") == "datapack":
                v.check(e["filename"].endswith(".zip"), f"{p}.filename", "datapacks must be .zip files")
        if isinstance(e.get("sha256"), str):
            v.check(bool(re.match(r"^[0-9a-f]{64}$", e["sha256"])), f"{p}.sha256", "must be 64 lowercase hex chars")
        v.check(e.get("kind") in ("mod", "datapack"), f"{p}.kind", "must be mod or datapack")
        v.check(e.get("side") in ("both", "server", "client"), f"{p}.side", "must be both, server or client")
        if e.get("kind") == "datapack":
            v.check(e.get("side") == "server", f"{p}.side", "datapacks are server-side")
        out.append(e)
    if v.errors:
        raise ConfigError(v.errors)
    return out


# Paths inside the server data dir that overrides may never touch.
FORBIDDEN_OVERRIDE_PREFIXES = (
    "world", "mods", "libraries", "versions", "logs", "crash-reports", ".rcon-cli", "server.properties",
    "whitelist.json", "ops.json", "banned-players.json", "banned-ips.json", "usercache.json", "eula.txt",
    ".fabric", ".cache", "fabric-server-launch.jar", "minecraft_server",
)


def check_override_tree(root: Path, label: str, forbid_server_paths: bool) -> list[str]:
    errors = []
    if not root.exists():
        return errors
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).as_posix()
        if p.name in (".gitkeep", ".DS_Store"):
            continue
        if p.is_symlink():
            errors.append(f"{label}/{rel}: symlinks are not allowed")
            continue
        if p.is_dir():
            continue
        parts = PurePosixPath(rel).parts
        if any(not SAFE_FILENAME_RE.match(x) for x in parts):
            errors.append(f"{label}/{rel}: unsafe path component")
        if forbid_server_paths and parts and any(
            parts[0] == f or parts[0].startswith(f + ".") or parts[0] == f.rstrip("/") for f in FORBIDDEN_OVERRIDE_PREFIXES
        ):
            errors.append(f"{label}/{rel}: this path is managed by the server and cannot be overridden")
        if p.stat().st_size > 5 * 1024 * 1024:
            errors.append(f"{label}/{rel}: larger than 5 MiB — put big files in custom-artifacts instead")
    return errors


def load_all(config_dir: Path) -> Config:
    errors: list[str] = []
    out: dict[str, Any] = {}
    for name, fn, key in (("server.yaml", validate_server, "server"), ("mods.yaml", validate_mods, "mods"),
                          ("custom-artifacts.yaml", validate_artifacts, "artifacts")):
        try:
            out[key] = fn(load_yaml(config_dir / name))
        except ConfigError as e:
            errors.extend(e.errors)
    errors += check_override_tree(config_dir / "overrides" / "server", "config/overrides/server", True)
    errors += check_override_tree(config_dir / "overrides" / "client", "config/overrides/client", False)
    dp = config_dir / "datapacks"
    if dp.exists():
        for p in sorted(dp.iterdir()):
            if p.name in (".gitkeep", ".DS_Store"):
                continue
            if not SAFE_FILENAME_RE.match(p.name):
                errors.append(f"config/datapacks/{p.name}: unsafe name")
            elif p.is_file() and not p.name.endswith(".zip"):
                errors.append(f"config/datapacks/{p.name}: datapacks must be folders or .zip files")
            elif p.is_dir() and not (p / "pack.mcmeta").exists():
                errors.append(f"config/datapacks/{p.name}: datapack folder needs a pack.mcmeta")
        errors += check_override_tree(dp, "config/datapacks", False)
    if errors:
        raise ConfigError(errors)
    return Config(server=out["server"], mods=out["mods"], artifacts=out["artifacts"])
