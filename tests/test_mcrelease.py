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
                     ver("content", "c0", "0.9", gv=("1.20.1",))],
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


# ───────────── CurseForge extras (fantasy expansion) ─────────────
from scripts.mcrelease.schema import cross_check_cf_extras, validate_cf_extras  # noqa: E402

CFX_FILE = {"project": 388172, "file": 9938989, "name": "GeckoLib", "version": "4.9.6",
            "filename": "geckolib-fabric-1.21.1-4.9.6.jar", "sha1": "a" * 40, "size": 100, "side": "both",
            "replaces_filename": "geckolib-fabric-1.21.1-4.8.4.jar"}


def test_repo_curseforge_extras_are_pinned_and_consistent():
    cfg = load_all(REPO / "config")
    files = cfg.cf_extras["files"]
    assert len({f["project"] for f in files}) == len(files)
    assert all(f["file"] > 0 and len(f["sha1"]) == 40 for f in files)
    manual = [f for f in files if f["download"] == "manual"]
    assert all(f["page"] and f["artifact"] for f in manual)
    assert any(x["project"] == 1129768 for x in cfg.cf_extras["exclude"])   # pack-analytics breaks shutdown saves


@pytest.mark.parametrize("patch,needle", [
    ({"sha1": "XYZ"}, "40 lowercase hex"),
    ({"side": "everywhere"}, "both, server or client"),
    ({"filename": "../evil.jar"}, "safe .jar"),
    ({"download": "manual"}, "CurseForge page"),
    ({"download": "torrent"}, "api (the server"),
    ({"page": "https://evil.example/x"}, "curseforge.com/minecraft/mc-mods"),
])
def test_cf_extras_schema_rejects(patch, needle):
    with pytest.raises(ConfigError) as e:
        validate_cf_extras({"files": [{**CFX_FILE, **patch}]})
    assert needle in str(e.value)


def test_cf_extras_rejects_duplicates_and_exclude_overlap():
    with pytest.raises(ConfigError, match="listed twice"):
        validate_cf_extras({"files": [CFX_FILE, CFX_FILE]})
    with pytest.raises(ConfigError, match="both excluded and added"):
        validate_cf_extras({"files": [CFX_FILE], "exclude": [{"project": 388172, "name": "g", "reason": "r"}]})


def test_cf_extras_cross_checks():
    cfx = validate_cf_extras({"files": [{**CFX_FILE, "download": "manual", "artifact": "nope",
                                         "page": "https://www.curseforge.com/minecraft/mc-mods/x/files/1"}]})
    assert any("not in custom-artifacts" in e for e in cross_check_cf_extras(SERVER_V(), [], cfx))
    no_pack = SERVER_V()
    no_pack.pop("modpack", None)
    assert any("only works with a CurseForge modpack" in e for e in cross_check_cf_extras(no_pack, [], cfx))


def SERVER_V():
    return validate_server(copy.deepcopy(SERVER))


def test_client_addon_has_no_third_party_files_and_lists_everything(tmp_path):
    import io
    import zipfile
    cfg = load_all(REPO / "config")
    lock = json.loads((REPO / "config" / "mods.lock.json").read_text())
    custom = {a["id"]: b"jar" for a in cfg.artifacts}
    rel = build_release(REPO, cfg.server, lock, cfg.artifacts, custom, cfg.cf_extras)
    assert rel["mrpack_name"].startswith("pomos-complemento-") and rel["mrpack_name"].endswith(".zip")
    z = zipfile.ZipFile(io.BytesIO(rel["mrpack"]))
    names = z.namelist()
    assert not [n for n in names if n.endswith(".jar")], "the add-on must never contain mod files"
    assert {"pomos-mods.json", "INSTALAR-Windows.bat", "instalar-mac.command", "instalar.ps1", "LEEME.txt"} <= set(names)
    assert (z.getinfo("instalar-mac.command").external_attr >> 16) & 0o111
    index = json.loads(z.read("pomos-mods.json"))
    client = [f for f in cfg.cf_extras["files"] if f["side"] in ("both", "client")]
    assert len(index["files"]) == len(client)
    for f in index["files"]:
        assert (f["url"] or "").startswith("https://edge.forgecdn.net/files/") or (f["manual"] and f["page"])
    # deterministic
    assert build_release(REPO, cfg.server, lock, cfg.artifacts, custom, cfg.cf_extras)["mrpack"] == rel["mrpack"]


def test_world_and_client_signatures_follow_cf_extras():
    from scripts.mcrelease.cli import client_signature, world_signature
    base = {"minecraft": "1.21.1", "loader": {"type": "fabric", "version": "0.19.2"}, "modpack": {"x": 1},
            "server_mods": [], "client_mods": [], "custom_artifacts": []}
    plain = world_signature(base)
    assert "curseforge_extras" not in plain              # releases without extras keep their signature
    with_extra = {**base, "curseforge_extras": {"files": [{**CFX_FILE, "download": "api"}], "exclude": []}}
    assert world_signature(with_extra) != plain
    assert client_signature(with_extra) != client_signature(base)
    client_only = {**base, "curseforge_extras": {"files": [{**CFX_FILE, "side": "client", "download": "api"}], "exclude": []}}
    assert world_signature(client_only)["curseforge_extras"]["files"] == []


def _agent():
    import importlib.util
    spec = importlib.util.spec_from_file_location("agent", REPO / "runtime" / "agent.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _manifest_for_agent():
    cfg = load_all(REPO / "config")
    lock = json.loads((REPO / "config" / "mods.lock.json").read_text())
    return build_release(REPO, cfg.server, lock, cfg.artifacts, {a["id"]: b"jar" for a in cfg.artifacts},
                         cfg.cf_extras)["manifest"]


def test_agent_compose_env_maps_cf_extras():
    agent = _agent()
    m = _manifest_for_agent()
    env = agent.compose_env(m)
    files = env["CURSEFORGE_FILES"].split(",")
    assert "388172:9938989" in files and "306612:10034317" in files
    assert not any(x.startswith("1599218:") for x in files)          # manual download → private artifact
    excl = env["CF_EXCLUDE_MODS"].split(",")
    assert {"1129768", "388172", "306612"} <= set(excl)                # pack-analytics + replaced pack libs
    assert "CF_FORCE_SYNCHRONIZE" not in env
    assert agent.compose_env(m, cf_force_sync=True)["CF_FORCE_SYNCHRONIZE"] == "TRUE"
    assert "REMOVE_OLD_MODS" not in env                                 # would wipe the modpack
    # sync key changes with the mod set, not with unrelated settings
    k = agent.cf_sync_key(m)
    m2 = copy.deepcopy(m)
    m2["server"]["motd"] = "other"
    assert agent.cf_sync_key(m2) == k
    m2["curseforge_extras"]["files"] = m2["curseforge_extras"]["files"][:-1]
    assert agent.cf_sync_key(m2) != k


def test_agent_mounts_custom_jars_with_modpack_and_prunes_only_its_own(tmp_path, monkeypatch):
    agent = _agent()
    monkeypatch.setattr(agent, "RUN", tmp_path / "run")
    key = tmp_path / "cf_api_key"
    key.write_text("k$y")
    monkeypatch.setattr(agent, "CF_KEY_FILE", key)
    m = _manifest_for_agent()
    comp = json.loads(agent.write_compose(m, "mc", tmp_path / "data", tmp_path / "mods", publish=False).read_text())
    assert f"{tmp_path / 'mods'}:/mods:ro" in comp["services"]["mc"]["volumes"]
    assert comp["services"]["mc"]["environment"]["CF_API_KEY"] == "k$$y"
    mods = tmp_path / "data" / "mods"
    mods.mkdir(parents=True)
    for n in ("old-custom.jar", "pack-mod.jar", "mocreatures-1.6-fabric-1.21.1.jar"):
        (mods / n).write_text("x")
    state = tmp_path / "custom-mods.json"
    state.write_text(json.dumps(["old-custom.jar", "mocreatures-1.6-fabric-1.21.1.jar"]))
    agent.prune_custom_mods(m, tmp_path / "data", state)
    assert sorted(p.name for p in mods.iterdir()) == ["mocreatures-1.6-fabric-1.21.1.jar", "pack-mod.jar"]
    assert json.loads(state.read_text()) == ["mocreatures-1.6-fabric-1.21.1.jar"]


def test_agent_clears_itzg_extras_only_when_release_drops_them(tmp_path):
    agent = _agent()
    m = _manifest_for_agent()
    data = tmp_path / "data"
    (data / "mods").mkdir(parents=True)
    for n in ("geckolib-fabric-1.21.1-4.9.6.jar", "pack-mod.jar"):
        (data / "mods" / n).write_text("x")
    man = data / ".curseforge-files-manifest.json"
    man.write_text(json.dumps({"files": ["mods/geckolib-fabric-1.21.1-4.9.6.jar", "../escape.jar", "config/x.jar"]}))
    agent.clear_stale_cf_files(m, data)                    # release still has extras → untouched
    assert man.exists() and (data / "mods" / "geckolib-fabric-1.21.1-4.9.6.jar").exists()
    rollback = copy.deepcopy(m)
    rollback["curseforge_extras"] = {"files": [], "exclude": []}
    (tmp_path / "escape.jar").write_text("keep")
    agent.clear_stale_cf_files(rollback, data)
    assert sorted(p.name for p in (data / "mods").iterdir()) == ["pack-mod.jar"]
    assert not man.exists() and (tmp_path / "escape.jar").exists()
    assert agent.cf_sync_key(rollback) != agent.cf_sync_key(m)  # → forced sync restores the pack's own copies


def test_agent_hands_managed_files_to_the_container_user(tmp_path, monkeypatch):
    """Found in testing: as root, new override files were root-owned → Mobs of Mythology crashed on
    'Permission denied' when rewriting its config (itzg only re-owns /data when /data itself isn't)."""
    agent = _agent()
    rel = tmp_path / "releases" / "r-x"
    (rel / "server-overrides" / "config" / "graveyard").mkdir(parents=True)
    (rel / "server-overrides" / "config" / "graveyard" / "graveyard.json5").write_text("{}")
    (rel / "datapacks" / "pack").mkdir(parents=True)
    (rel / "datapacks" / "pack" / "pack.mcmeta").write_text("{}")
    monkeypatch.setattr(agent, "RELEASES", tmp_path / "releases")
    data = tmp_path / "data"
    data.mkdir()
    owned_calls = []
    monkeypatch.setattr(agent.os, "geteuid", lambda: 0)
    monkeypatch.setattr(agent.os, "chown", lambda p, u, g: owned_calls.append((Path(p), u, g)))
    m = {"release_id": "r-x", "server": {"level_name": "world"},
         "files": {"server-overrides/config/graveyard/graveyard.json5": "h1", "datapacks/pack/pack.mcmeta": "h2"}}
    agent.sync_managed_files(m, data, tmp_path / "owned.json")
    owned = {p for p, u, g in owned_calls if (u, g) == (1000, 1000)}
    assert data / "config" / "graveyard" / "graveyard.json5" in owned
    assert data / "config" / "graveyard" in owned and data / "config" in owned      # new dirs too
    assert data / "world" / "datapacks" / "pack" / "pack.mcmeta" in owned
    assert all(data in p.parents for p, _, _ in owned_calls)                       # never outside data/
    assert data not in owned        # /data's own owner tells itzg whether to re-own everything: leave it
    owned_calls.clear()
    monkeypatch.setattr(agent.os, "geteuid", lambda: 1000)                          # not root: no-op
    agent.sync_managed_files(m, data, tmp_path / "owned.json")
    assert owned_calls == []


def test_skip_custom_build_matches_and_refuses_to_embed_missing_private_files():
    """CI (no storage access) builds with --skip-custom: same release, but a private jar that would have
    to go INTO a client pack must fail loudly instead of producing a broken pack."""
    from scripts.mcrelease.build import build_client_pack
    cfg = load_all(REPO / "config")
    lock = json.loads((REPO / "config" / "mods.lock.json").read_text())
    real = build_release(REPO, cfg.server, lock, cfg.artifacts, {a["id"]: b"jar" for a in cfg.artifacts}, cfg.cf_extras)
    skipped = build_release(REPO, cfg.server, lock, cfg.artifacts, {}, cfg.cf_extras)
    assert real["release_id"] == skipped["release_id"] and real["bundle"] == skipped["bundle"]
    client_art = [{"id": "x", "filename": "x.jar", "sha256": "0" * 64, "kind": "mod", "side": "client"}]
    with pytest.raises(SystemExit, match="needs --custom-dir"):
        build_client_pack(cfg.server, lock, client_art, [], "r-test", {})


def test_agent_smoke_copy_is_owned_like_the_real_world(tmp_path, monkeypatch):
    """Found in production: the smoke-test copy (copytree as root) stayed root-owned once /data itself was
    chowned, so itzg skipped its re-own and the test start failed on /data/.rcon-cli.env."""
    agent = _agent()
    src = tmp_path / "copy"
    (src / "world" / "region").mkdir(parents=True)
    (src / ".rcon-cli.env").write_text("x")
    (src / "world" / "region" / "r.0.0.mca").write_text("x")
    calls = []
    monkeypatch.setattr(agent.os, "geteuid", lambda: 0)
    monkeypatch.setattr(agent.os, "chown", lambda p, u, g, follow_symlinks=True: calls.append((Path(p), u, g)))
    agent.give_tree_to_minecraft(src)
    owned = {p for p, u, g in calls if (u, g) == (1000, 1000)}
    assert {src, src / ".rcon-cli.env", src / "world", src / "world" / "region",
            src / "world" / "region" / "r.0.0.mca"} <= owned
    import inspect
    body = inspect.getsource(agent.Agent.smoke_test) if hasattr(agent, "Agent") else ""
    if body:
        assert body.index("give_tree_to_minecraft(sdata)") < body.index("sync_managed_files(new, sdata")


def test_agent_parses_control_timestamps_with_milliseconds():
    """Regression: /stop and /play write toISOString() (with .000Z); they were ignored."""
    import datetime as dt
    agent = _agent()
    want = dt.datetime(2026, 12, 30, 6, 45, 59, tzinfo=dt.timezone.utc)
    assert agent.parse_iso("2026-12-30T06:45:59Z") == want
    assert agent.parse_iso("2026-12-30T06:45:59.000Z") == want
    assert agent.parse_iso("2026-12-30T06:45:59.123Z") == want.replace(microsecond=123000)
    assert agent.parse_iso(None) is None and agent.parse_iso("garbage") is None
