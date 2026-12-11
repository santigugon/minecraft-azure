"""Offline tests for the release tooling (fake Modrinth API)."""
import copy
import json
import shutil
from pathlib import Path

import pytest
import yaml

from scripts.mcrelease.build import build_release
from scripts.mcrelease.lock import ResolveError, diff_locks, resolve
from scripts.mcrelease.schema import ConfigError, load_all, validate_mods, validate_server

REPO = Path(__file__).resolve().parents[1]
SERVER = yaml.safe_load((REPO / "config" / "server.yaml").read_text())
MC = SERVER["minecraft"]["version"]


def server(**patch):
    s = copy.deepcopy(SERVER)
    for path, v in patch.items():
        cur = s
        keys = path.split("__")
        for k in keys[:-1]:
            cur = cur[k]
        cur[keys[-1]] = v
    return validate_server(s)


# ───────────── schema ─────────────
def test_repo_config_is_valid():
    load_all(REPO / "config")


@pytest.mark.parametrize("patch,needle", [
    ({"server__unknown_key": 1}, "unknown key"),
    ({"minecraft__version": 26.3}, "must be str"),
    ({"server__difficulty": "insane"}, "peaceful"),
    ({"server__view_distance": 64}, "between 2 and 32"),
    ({"runtime__image": "itzg/minecraft-server:latest"}, "pinned by digest"),
    ({"runtime__memory_max": "30G"}, "between 1G and 20G"),
    ({"limits__monthly_hours": 500}, "hard ceiling"),
    ({"eula_accepted": False}, "EULA"),
    ({"players__whitelist": ["ok_name", "bad name!"]}, "not a valid Minecraft username"),
    ({"players__operators": ["Steve"], "players__whitelist_enabled": True}, "not on the whitelist"),
    ({"players__whitelist_enabled": "no"}, "must be bool"),
    ({"server__extra_properties": {"online-mode": False}}, "managed"),
])
def test_server_schema_rejects(patch, needle):
    with pytest.raises(ConfigError) as e:
        server(**patch)
    assert needle in str(e.value)


def test_mods_schema():
    assert validate_mods({"mods": [{"project": "https://modrinth.com/mod/sodium/version/abc"}]})[0] == \
        {"project": "sodium", "version": "abc", "side": "auto", "note": None}
    for bad in ({"mods": [{"project": "https://evil.example/x.jar"}]},
                {"mods": [{"project": "sodium", "side": "everywhere"}]},
                {"mods": [{"project": "sodium"}, {"project": "Sodium"}]},
                {"mods": [{"project": "sodium", "url": "x"}]}):
        with pytest.raises(ConfigError):
            validate_mods(bad)


def test_override_paths_are_restricted(tmp_path):
    cfg = tmp_path / "config"
    shutil.copytree(REPO / "config", cfg)
    (cfg / "overrides" / "server" / "world").mkdir()
    (cfg / "overrides" / "server" / "world" / "level.dat").write_text("x")
    (cfg / "overrides" / "server" / "server.properties").write_text("x")
    with pytest.raises(ConfigError) as e:
        load_all(cfg)
    assert "world/level.dat" in str(e.value) and "server.properties" in str(e.value)


# ───────────── resolver (fake Modrinth) ─────────────
def ver(pid, vid, num, gv=(MC,), loaders=("fabric",), vtype="release", deps=(), date="2026-10-01"):
    return {"id": vid, "project_id": pid, "version_number": num, "version_type": vtype, "game_versions": list(gv),
            "loaders": list(loaders), "date_published": date, "dependencies": list(deps),
            "files": [{"primary": True, "filename": f"{pid}-{num}.jar", "url": f"https://cdn.modrinth.com/data/{pid}/{vid}.jar",
                       "size": 10, "hashes": {"sha1": "a" * 40, "sha512": "b" * 128}}]}


class FakeAPI:
    def __init__(self, projects, versions):
        self.projects = projects      # slug/id -> project
        self.versions = versions      # pid -> [version]

    def project(self, ref):
        from scripts.mcrelease.modrinth import ModrinthError
        for p in self.projects.values():
            if ref in (p["id"], p["slug"]):
                return p
        raise ModrinthError("not found")

    def project_versions(self, pid, loader, gv):
        return [v for v in self.versions[pid] if loader in v["loaders"] and gv in v["game_versions"]]

    def version(self, vid):
        for vs in self.versions.values():
            for v in vs:
                if v["id"] == vid:
                    return v
        from scripts.mcrelease.modrinth import ModrinthError
        raise ModrinthError("nf")

    def project_version(self, pid, x):
        for v in self.versions[pid]:
            if x in (v["id"], v["version_number"]):
                return v
        from scripts.mcrelease.modrinth import ModrinthError
        raise ModrinthError("nf")


def proj(pid, cs="required", ss="required"):
    return {"id": pid, "slug": pid, "title": pid.title(), "project_type": "mod", "client_side": cs, "server_side": ss,
            "license": {"id": "MIT"}}


def api():
    return FakeAPI(
        {"content": proj("content"), "api": proj("api"), "perf": proj("perf", "optional", "optional"),
         "shader": proj("shader", "required", "unsupported"), "clash": proj("clash")},
        {"content": [ver("content", "c1", "1.0", deps=[{"project_id": "api", "dependency_type": "required"}]),
                     ver("content", "c2", "2.0-beta", vtype="beta", date="2026-11-01"),
                     ver("content", "c0", "0.9", gv=("1.21.1",))],
         "api": [ver("api", "a1", "0.1"), ver("api", "a2", "0.2", date="2026-11-01")],
         "perf": [ver("perf", "p1", "1")],
         "shader": [ver("shader", "s1", "1", deps=[{"project_id": "api", "dependency_type": "required"}])],
         "clash": [ver("clash", "x1", "1", deps=[{"project_id": "content", "dependency_type": "incompatible"}])]})


def mods(*entries):
    return validate_mods({"mods": [dict(e) for e in entries]})


def test_resolve_newest_stable_and_dependencies():
    lock, _ = resolve(server(), mods({"project": "content"}), None, api())
    by = {m["slug"]: m for m in lock["mods"]}
    assert by["content"]["version_id"] == "c1"          # beta c2 skipped
    assert by["api"]["version_id"] == "a2" and by["api"]["required_by"] == ["Content"]
    assert by["content"]["install_server"] and by["content"]["install_client"]


def test_sides_follow_metadata():
    lock, _ = resolve(server(), mods({"project": "perf"}, {"project": "shader"}), None, api())
    by = {m["slug"]: m for m in lock["mods"]}
    assert (by["perf"]["install_server"], by["perf"]["install_client"]) == (True, False)
    assert (by["shader"]["install_server"], by["shader"]["install_client"]) == (False, True)
    # dependency of a client-only mod stays client-only
    assert (by["api"]["install_server"], by["api"]["install_client"]) == (False, True)


def test_explicit_side_contradicting_metadata_is_rejected():
    with pytest.raises(ResolveError, match="client-only"):
        resolve(server(), mods({"project": "shader", "side": "server"}), None, api())


def test_pinned_version_still_checked_for_compatibility():
    with pytest.raises(ResolveError, match="not marked compatible"):
        resolve(server(), mods({"project": "content", "version": "c0"}), None, api())
    lock, _ = resolve(server(), mods({"project": "content", "version": "c2"}), None, api())  # pinned beta allowed
    assert {m["version_id"] for m in lock["mods"]} >= {"c2"}


def test_incompatibility_rejected_and_nothing_dropped():
    with pytest.raises(ResolveError, match="incompatible"):
        resolve(server(), mods({"project": "content"}, {"project": "clash"}), None, api())
    with pytest.raises(ResolveError, match="not found"):
        resolve(server(), mods({"project": "does-not-exist"}), None, api())


def test_lock_reuse_is_deterministic_and_mc_change_reresolves():
    a = api()
    lock1, _ = resolve(server(), mods({"project": "content"}), None, a)
    a.versions["api"].append(ver("api", "a3", "0.3", date="2026-12-01"))     # newer upstream release
    lock2, _ = resolve(server(), mods({"project": "content"}), lock1, a)
    assert lock1 == lock2, "unchanged inputs must not pick up new upstream versions"
    lock3, _ = resolve(server(), mods({"project": "content"}), None, a)
    assert {m["version_id"] for m in lock3["mods"]} == {"c1", "a3"}


def test_diff_flags():
    a = api()
    base, _ = resolve(server(), mods({"project": "content"}), None, a)
    plus_perf, _ = resolve(server(), mods({"project": "content"}, {"project": "perf"}), base, a)
    d = diff_locks(base, plus_perf)
    assert d["world_affecting"] and not d["client_update_required"]
    plus_shader, _ = resolve(server(), mods({"project": "content"}, {"project": "shader"}), base, a)
    d = diff_locks(base, plus_shader)
    assert d["client_update_required"] and not d["world_affecting"]
    removed = diff_locks(base, {**base, "mods": []})
    assert removed["content_mod_removed"] and removed["world_affecting"]


def test_build_is_deterministic_and_pack_excludes_server_only(tmp_path):
    lock, _ = resolve(server(), mods({"project": "perf"}, {"project": "shader"}), None, api())
    r1 = build_release(REPO, server(), lock, [])
    r2 = build_release(REPO, server(), lock, [])
    assert r1["bundle"] == r2["bundle"] and r1["mrpack"] == r2["mrpack"] and r1["release_id"] == r2["release_id"]
    paths = [f["path"] for f in r1["mrpack_index"]["files"]]
    assert paths == ["mods/shader-1.jar", "mods/api-0.2.jar"] or sorted(paths) == ["mods/api-0.2.jar", "mods/shader-1.jar"]
    assert all(f["env"]["server"] == "unsupported" for f in r1["mrpack_index"]["files"])
    assert [m["slug"] for m in r1["manifest"]["server_mods"]] == ["perf"]
    assert r1["mrpack_index"]["dependencies"] == {"minecraft": MC, "fabric-loader": SERVER["loader"]["version"]}
