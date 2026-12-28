"""Command line entry point: python -m scripts.mcrelease <command>.

  validate              schema-check config/ (offline)
  lock [--check]        resolve mods.yaml -> mods.lock.json (--check: fail if it would change)
  build --out DIR       build release bundle + client pack from the committed lock
  report --base REF     markdown summary of changes vs a base lockfile (for PRs)
  add-mod URL [VER]     append a mod to mods.yaml (used by the "Request a mod" workflow)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

import yaml

from .build import build_release
from .lock import ResolveError, diff_locks, resolve
from .schema import ConfigError, load_all, parse_project_ref

REPO = Path(__file__).resolve().parents[2]


def _print_errors(title: str, errors: list[str]) -> None:
    print(f"❌ {title}", file=sys.stderr)
    for e in errors:
        print(f"  - {e}", file=sys.stderr)


def _read_lock(path: Path) -> dict | None:
    if not path.exists():
        return None
    return json.loads(path.read_text())


def _dump_lock(lock: dict) -> str:
    return json.dumps(lock, indent=2, sort_keys=True) + "\n"


def cmd_validate(args) -> int:
    try:
        load_all(args.repo / "config")
    except ConfigError as e:
        _print_errors("configuration is invalid", e.errors)
        return 1
    print("✅ configuration is valid")
    return 0


def cmd_lock(args) -> int:
    cfg_dir = args.repo / "config"
    try:
        cfg = load_all(cfg_dir)
    except ConfigError as e:
        _print_errors("configuration is invalid", e.errors)
        return 1
    lock_path = cfg_dir / "mods.lock.json"
    old = _read_lock(lock_path)
    try:
        new, notes = resolve(cfg.server, cfg.mods, old)
    except ResolveError as e:
        _print_errors("mods cannot be resolved", e.errors)
        return 1
    for n in notes:
        print(f"  {n}")
    text = _dump_lock(new)
    if old is not None and _dump_lock(old) == text:
        print("✅ lockfile is up to date")
        return 0
    if args.check:
        print("❌ config/mods.lock.json is out of date (it is regenerated automatically on merge)", file=sys.stderr)
        return 2
    lock_path.write_text(text)
    print(f"✍️  wrote {lock_path.relative_to(args.repo)}")
    return 0


def _load_custom(cfg, custom_dir: Path | None) -> dict[str, bytes]:
    out = {}
    for a in cfg.artifacts:
        if custom_dir is None:
            raise SystemExit(f"custom artifact {a['id']} needs --custom-dir")
        data = (custom_dir / a["id"] / a["filename"]).read_bytes()
        if hashlib.sha256(data).hexdigest() != a["sha256"]:
            raise SystemExit(f"custom artifact {a['id']}: sha256 mismatch — refusing to build")
        out[a["id"]] = data
    return out


def cmd_build(args) -> int:
    cfg_dir = args.repo / "config"
    try:
        cfg = load_all(cfg_dir)
    except ConfigError as e:
        _print_errors("configuration is invalid", e.errors)
        return 1
    lock = _read_lock(cfg_dir / "mods.lock.json")
    if lock is None:
        print("❌ config/mods.lock.json missing — run `lock` first", file=sys.stderr)
        return 1
    # The lock must exactly match what the current config resolves to.
    try:
        check, _ = resolve(cfg.server, cfg.mods, lock)
    except ResolveError as e:
        _print_errors("mods cannot be resolved", e.errors)
        return 1
    if _dump_lock(check) != _dump_lock(lock):
        print("❌ lockfile does not match config — run `lock`", file=sys.stderr)
        return 2
    if args.skip_custom:
        custom = {}   # CI without storage access: release ID uses only the declared sha256 values
    else:
        custom = _load_custom(cfg, Path(args.custom_dir) if args.custom_dir else None) if cfg.artifacts else {}
    rel = build_release(args.repo, cfg.server, lock, cfg.artifacts, custom, cfg.cf_extras)
    out = Path(args.out) / rel["release_id"]
    out.mkdir(parents=True, exist_ok=True)
    (out / "bundle.tar.gz").write_bytes(rel["bundle"])
    (out / "release.json").write_text(json.dumps(rel["manifest"], indent=2, sort_keys=True) + "\n")
    (out / rel["mrpack_name"]).write_bytes(rel["mrpack"])
    meta = {"release_id": rel["release_id"], "bundle_sha256": rel["bundle_sha256"],
            "mrpack_name": rel["mrpack_name"], "mrpack_sha256": rel["manifest"]["client_pack"]["sha256"]}
    (out / "build.json").write_text(json.dumps(meta, indent=2) + "\n")
    print(json.dumps(meta))
    return 0


def render_report(base: dict | None, new: dict) -> str:
    d = diff_locks(base, new)
    lines = []
    if d["context_changed"]:
        oc, nc = (base or {}).get("context") or {}, new["context"]
        lines.append(f"- ⚠️ **Minecraft/loader change**: {oc.get('minecraft')} / {oc.get('loader')} "
                     f"{oc.get('loader_version')} → {nc['minecraft']} / {nc['loader']} {nc['loader_version']}. "
                     "This upgrades the world and cannot be undone except by restoring the pre-update backup.")

    def where(m):
        return {(True, True): "server + every player", (True, False): "server only",
                (False, True): "players only"}[(m["install_server"], m["install_client"])]
    for m in d["added"]:
        why = f" (needed by {', '.join(m['required_by'])})" if m["required_by"] else ""
        lines.append(f"- ➕ **{m['title']}** {m['version_number']} — {where(m)}{why}")
    for m in d["removed"]:
        warn = " ⚠️ content mod removal: items/blocks from it will disappear from the world" if (
            m["install_server"] and m["install_client"]) else ""
        lines.append(f"- ➖ **{m['title']}** {m['version_number']} — {where(m)}{warn}")
    for a, b in d["changed"]:
        lines.append(f"- 🔁 **{b['title']}** {a['version_number']} → {b['version_number']} — {where(b)}")
    if not lines:
        lines.append("- No mod or version changes.")
    lines.append("")
    lines.append(f"**World-affecting:** {'YES — a backup is taken and a test start on a copy of the world runs before the real world is touched' if d['world_affecting'] else 'no'}")
    lines.append(f"**Players must update their client pack:** {'YES (run /pack in Discord after merge)' if d['client_update_required'] else 'no'}")
    lines.append("")
    lines.append("Changes apply the **next time the server starts** (`/play`). Nobody is kicked.")
    return "\n".join(lines)


def cmd_report(args) -> int:
    cfg_dir = args.repo / "config"
    try:
        cfg = load_all(cfg_dir)
    except ConfigError as e:
        print("### ❌ Configuration errors\n")
        for err in e.errors:
            print(f"- {err}")
        return 1
    base = json.loads(Path(args.base).read_text()) if args.base and Path(args.base).exists() else None
    current = _read_lock(cfg_dir / "mods.lock.json")
    try:
        new, _ = resolve(cfg.server, cfg.mods, current or base)
    except ResolveError as e:
        print("### ❌ These mods cannot be used\n")
        for err in e.errors:
            print(f"- {err}")
        return 1
    print("### ✅ Compatibility check passed\n")
    print(render_report(base, new))
    return 0


def cmd_add_mod(args) -> int:
    slug, url_ver = parse_project_ref(args.url)
    version = args.version or url_ver
    path = args.repo / "config" / "mods.yaml"
    data = yaml.safe_load(path.read_text()) or {}
    mods = data.get("mods") or []
    if any(str(m.get("project", "")).lower() == slug.lower() for m in mods):
        print(f"{slug} is already in mods.yaml", file=sys.stderr)
        return 3
    text = path.read_text()
    entry = f"  - project: {slug}\n"
    if version:
        entry += f"    version: \"{version}\"\n"
    entry += "    side: auto\n"
    if args.note:
        entry += f"    note: {json.dumps(args.note[:200])}\n"
    if "mods: []" in text:
        text = text.replace("mods: []", "mods:\n" + entry.rstrip("\n"), 1)
    else:
        text = text.rstrip("\n") + "\n" + entry
    path.write_text(text if text.endswith("\n") else text + "\n")
    print(f"added {slug}")
    return 0


def _cf_server_set(m: dict) -> dict | None:
    cfx = m.get("curseforge_extras") or {}
    if not (cfx.get("files") or cfx.get("exclude")):
        return None   # keeps signatures of releases without extras unchanged
    return {"files": sorted([f["project"], f["file"]] for f in cfx.get("files", []) if f["side"] in ("both", "server")),
            "exclude": sorted(x["project"] for x in cfx.get("exclude", []))}


def world_signature(m: dict) -> dict:
    sig = {"minecraft": m["minecraft"], "loader": [m["loader"]["type"], m["loader"]["version"]],
           "modpack": m.get("modpack"),
           "mods": sorted([x["project_id"], x["version_id"]] for x in m["server_mods"]),
           "custom": sorted([a["id"], a["sha256"]] for a in m.get("custom_artifacts", []) if a["kind"] == "mod")}
    if _cf_server_set(m):
        sig["curseforge_extras"] = _cf_server_set(m)
    return sig


def client_signature(m: dict) -> dict:
    sig = {"minecraft": m["minecraft"], "loader": m["loader"]["version"], "modpack": m.get("modpack"),
           "mods": sorted([x["slug"], x["version_number"]] for x in m["client_mods"])}
    cf_client = sorted([f["project"], f["file"]] for f in (m.get("curseforge_extras") or {}).get("files", [])
                       if f["side"] in ("both", "client"))
    if cf_client:
        sig["curseforge_extras"] = cf_client
    return sig


def cmd_pointer(args) -> int:
    """Create the release pointer the VM and the Discord bot read."""
    build = json.loads((Path(args.build_dir) / "build.json").read_text())
    man = json.loads((Path(args.build_dir) / "release.json").read_text())
    prev = json.loads(Path(args.previous).read_text()) if args.previous and Path(args.previous).exists() else None
    pointer = {
        "release_id": build["release_id"],
        "bundle_sha256": build["bundle_sha256"],
        "minecraft": man["minecraft"],
        "loader": {"type": man["loader"]["type"], "version": man["loader"]["version"]},
        "client_pack": {"filename": build["mrpack_name"], "sha256": build["mrpack_sha256"]},
        "client_mods": man["client_mods"],
        "modpack": man.get("modpack"),
        "client_addon": bool([f for f in (man.get("curseforge_extras") or {}).get("files", [])
                              if f["side"] in ("both", "client")]),
        "limits": man["limits"],
        "world_signature": world_signature(man),
        "client_signature": client_signature(man),
        "source_commit": args.commit,
        "published_at": args.published_at,
        "previous_release_id": prev["release_id"] if prev else None,
    }
    pointer["world_affecting"] = prev is None or prev.get("world_signature") != pointer["world_signature"]
    pointer["client_update_required"] = prev is None or prev.get("client_signature") != pointer["client_signature"]
    Path(args.out).write_text(json.dumps(pointer, indent=2, sort_keys=True) + "\n")
    print(json.dumps({k: pointer[k] for k in ("release_id", "world_affecting", "client_update_required")}))
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="mcrelease")
    ap.add_argument("--repo", type=Path, default=REPO)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("validate")
    p = sub.add_parser("lock")
    p.add_argument("--check", action="store_true")
    p = sub.add_parser("build")
    p.add_argument("--out", required=True)
    p.add_argument("--custom-dir")
    p.add_argument("--skip-custom", action="store_true",
                   help="don't read private artifacts (CI checks); fails if one must go into a client pack")
    p = sub.add_parser("report")
    p.add_argument("--base")
    p = sub.add_parser("pointer")
    p.add_argument("--build-dir", required=True)
    p.add_argument("--previous")
    p.add_argument("--commit", required=True)
    p.add_argument("--published-at", required=True)
    p.add_argument("--out", required=True)
    p = sub.add_parser("add-mod")
    p.add_argument("url")
    p.add_argument("version", nargs="?")
    p.add_argument("--note")
    args = ap.parse_args(argv)
    return {"validate": cmd_validate, "lock": cmd_lock, "build": cmd_build, "report": cmd_report,
            "add-mod": cmd_add_mod, "pointer": cmd_pointer}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
