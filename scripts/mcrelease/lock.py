"""Resolve config/mods.yaml into an exact, verified lockfile.

Rules (enforced here, independently of any launcher tooling):
* Only versions whose loaders include the configured loader AND whose
  game_versions include the exact Minecraft version are accepted — even when
  the user pins an explicit version ID.
* Unpinned mods resolve to the newest *release* (stable) version.
* Required dependencies are added transitively; `incompatible` declarations
  that hit the final set are errors; nothing requested is silently dropped.
* Existing lock entries are reused when their inputs are unchanged, so builds
  are deterministic and "latest" is only looked up when something changed.
"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from .modrinth import Modrinth, ModrinthError, primary_file

LOCK_FORMAT = 1
SAFE_JAR_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+\-]{0,150}\.(jar|zip)$")


class ResolveError(Exception):
    def __init__(self, errors: list[str]):
        super().__init__("\n".join(errors))
        self.errors = errors


def _h(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:16]


def context_of(server: dict) -> dict:
    return {"minecraft": server["minecraft"]["version"], "loader": server["loader"]["type"],
            "loader_version": server["loader"]["version"]}


def _sides(project: dict, side: str, title: str) -> tuple[bool, bool, list[str]]:
    cs, ss = project.get("client_side", "unknown"), project.get("server_side", "unknown")
    errs = []
    if side.startswith("dep:"):
        # dependency: present wherever the dependent is, unless metadata says unsupported there
        want_s, want_c = side[4] == "1", side[5] == "1"
        install_server = want_s and ss != "unsupported"
        install_client = want_c and cs != "unsupported"
        if not install_server and not install_client:
            errs.append(f"{title}: required dependency cannot be installed on the side(s) that need it")
        return install_server, install_client, errs
    if side == "auto":
        if ss == "unknown" or cs == "unknown":
            errs.append(f"{title}: Modrinth does not say whether it is client/server side — set `side:` explicitly")
            return False, False, errs
        install_server = ss in ("required", "optional")
        install_client = cs == "required" or (cs == "optional" and ss == "unsupported")
    elif side == "both":
        install_server, install_client = True, True
    elif side == "server":
        install_server, install_client = True, False
    else:
        install_server, install_client = False, True
    if install_server and ss == "unsupported":
        errs.append(f"{title}: requested on the server but Modrinth marks it server-unsupported (client-only mod)")
    if install_client and cs == "unsupported":
        errs.append(f"{title}: requested on the client but Modrinth marks it client-unsupported (server-only mod)")
    if not install_server and not install_client:
        errs.append(f"{title}: would be installed nowhere")
    return install_server, install_client, errs


def _check_version(ver: dict, ctx: dict, title: str, pinned: bool) -> list[str]:
    errs = []
    if ctx["loader"] not in (ver.get("loaders") or []):
        errs.append(f"{title} {ver.get('version_number')}: does not support loader {ctx['loader']} "
                    f"(supports {', '.join(ver.get('loaders') or [])})")
    if ctx["minecraft"] not in (ver.get("game_versions") or []):
        errs.append(f"{title} {ver.get('version_number')}: not marked compatible with Minecraft {ctx['minecraft']}")
    if not pinned and ver.get("version_type") != "release":
        errs.append(f"{title} {ver.get('version_number')}: is a {ver.get('version_type')} version; pin it explicitly to accept")
    return errs


def resolve(server: dict, mods: list[dict], previous: dict | None, api: Modrinth | None = None) -> tuple[dict, list[str]]:
    """Return (lock, notes). Raises ResolveError on any problem."""
    api = api or Modrinth()
    ctx = context_of(server)
    prev_ok = previous and previous.get("format") == LOCK_FORMAT and previous.get("context") == ctx
    prev_by_pid = {m["project_id"]: m for m in (previous or {}).get("mods", [])} if prev_ok else {}
    errors: list[str] = []
    notes: list[str] = []
    entries: dict[str, dict] = {}       # project_id -> entry
    queue: list[tuple[str, str | None, str, str | None, bool]] = []  # (ref, version, side, required_by, requested)

    for m in mods:
        queue.append((m["project"], m["version"], m["side"], None, True))

    seen_requests: dict[str, dict] = {}
    while queue:
        ref, pin, side, required_by, requested = queue.pop(0)
        try:
            proj = api.project(ref)
        except ModrinthError as e:
            errors.append(f"{ref}: {e}")
            continue
        pid, title = proj["id"], proj.get("title") or proj.get("slug")
        if proj.get("project_type") not in ("mod",):
            errors.append(f"{title}: project type is {proj.get('project_type')}, only mods are supported in mods.yaml")
            continue
        input_hash = _h({"pin": pin, "side": side, "requested": requested})
        if pid in entries:
            e = entries[pid]
            if requested and not e["requested"]:
                e["requested"] = True
            if required_by and required_by not in e["required_by"]:
                e["required_by"].append(required_by)
            if side.startswith("dep:"):
                # widen a shared dependency to every side that needs it
                e["install_server"] = e["install_server"] or (side[4] == "1" and e["server_side"] != "unsupported")
                e["install_client"] = e["install_client"] or (side[5] == "1" and e["client_side"] != "unsupported")
            if pin and e["version_id"] != pin and e["version_number"] != pin:
                errors.append(f"{title}: requested at version {pin} but another mod requires {e['version_number']}")
            continue

        install_server, install_client, serr = _sides(proj, side, title)
        if serr:
            errors.extend(serr)
            continue

        prev = prev_by_pid.get(pid)
        ver = None
        if prev and prev.get("input_hash") == input_hash:
            try:
                ver = api.version(prev["version_id"])  # re-fetch to re-verify metadata/hashes
            except ModrinthError as e:
                errors.append(f"{title}: locked version {prev['version_id']} unavailable: {e}")
                continue
        elif pin:
            try:
                ver = api.project_version(pid, pin)
            except ModrinthError:
                errors.append(f"{title}: version {pin} not found")
                continue
        else:
            cands = [v for v in api.project_versions(pid, ctx["loader"], ctx["minecraft"])
                     if v.get("version_type") == "release"]
            if not cands:
                errors.append(f"{title}: no stable (release) version for {ctx['loader']} + Minecraft {ctx['minecraft']}")
                continue
            ver = sorted(cands, key=lambda v: v["date_published"], reverse=True)[0]
            notes.append(f"resolved {title} → {ver['version_number']}")

        verr = _check_version(ver, ctx, title, pinned=bool(pin))
        if verr:
            errors.extend(verr)
            continue
        if ver.get("project_id") != pid:
            errors.append(f"{title}: version {ver['id']} belongs to another project")
            continue
        try:
            f = primary_file(ver)
        except ModrinthError as e:
            errors.append(str(e))
            continue
        if not SAFE_JAR_RE.match(f["filename"]):
            errors.append(f"{title}: unsafe file name {f['filename']!r}")
            continue
        if not f.get("hashes", {}).get("sha512") or not f.get("hashes", {}).get("sha1"):
            errors.append(f"{title}: Modrinth did not provide sha512/sha1 hashes")
            continue

        entries[pid] = {
            "project_id": pid, "slug": proj.get("slug"), "title": title,
            "requested": requested, "required_by": [required_by] if required_by else [],
            "version_id": ver["id"], "version_number": ver["version_number"], "version_type": ver["version_type"],
            "filename": f["filename"], "url": f["url"], "size": f["size"],
            "sha1": f["hashes"]["sha1"], "sha512": f["hashes"]["sha512"],
            "client_side": proj.get("client_side"), "server_side": proj.get("server_side"),
            "install_server": install_server, "install_client": install_client,
            "license": (proj.get("license") or {}).get("id"),
            "input_hash": input_hash,
            "_deps": ver.get("dependencies") or [],
        }
        for d in ver.get("dependencies") or []:
            if d.get("dependency_type") != "required":
                continue
            dep_ref = d.get("project_id")
            dep_pin = d.get("version_id")
            if not dep_ref and dep_pin:
                try:
                    dep_ref = api.version(dep_pin)["project_id"]
                except ModrinthError as e:
                    errors.append(f"{title}: required dependency version {dep_pin}: {e}")
                    continue
            if not dep_ref:
                errors.append(f"{title}: declares a required dependency Modrinth cannot identify ({d.get('file_name')})")
                continue
            dep_side = f"dep:{int(install_server)}{int(install_client)}"
            queue.append((dep_ref, dep_pin, dep_side, title, False))

    # incompatibilities inside the final set
    for e in entries.values():
        for d in e["_deps"]:
            if d.get("dependency_type") == "incompatible" and d.get("project_id") in entries:
                errors.append(f"{e['title']} is incompatible with {entries[d['project_id']]['title']}")
    # duplicate filenames would overwrite each other
    names: dict[str, str] = {}
    for e in entries.values():
        if e["filename"] in names:
            errors.append(f"{e['title']} and {names[e['filename']]} have the same file name {e['filename']}")
        names[e["filename"]] = e["title"]

    if errors:
        raise ResolveError(sorted(set(errors)))

    mod_list = []
    for e in sorted(entries.values(), key=lambda x: (x["slug"] or "", x["project_id"])):
        e = {k: v for k, v in e.items() if k != "_deps"}
        e["required_by"] = sorted(e["required_by"])
        mod_list.append(e)
    lock = {
        "format": LOCK_FORMAT,
        "generated_by": "scripts/mcrelease (do not edit by hand)",
        "context": ctx,
        "loader": dict(server["loader"]),
        "runtime": {"image": server["runtime"]["image"], "java_major": server["runtime"]["java_major"]},
        "mods": mod_list,
    }
    return lock, notes


def diff_locks(old: dict | None, new: dict) -> dict:
    """Summarise what changed for the PR comment and the world-affecting flag."""
    old = old or {"mods": [], "context": None, "runtime": None}
    o = {m["project_id"]: m for m in old.get("mods", [])}
    n = {m["project_id"]: m for m in new.get("mods", [])}
    added = [n[k] for k in n.keys() - o.keys()]
    removed = [o[k] for k in o.keys() - n.keys()]
    changed = [(o[k], n[k]) for k in n.keys() & o.keys() if o[k]["version_id"] != n[k]["version_id"]
               or o[k]["install_server"] != n[k]["install_server"] or o[k]["install_client"] != n[k]["install_client"]]
    ctx_changed = old.get("context") != new.get("context")
    world_affecting = ctx_changed or any(m["install_server"] for m in added + removed) or any(
        a["install_server"] or b["install_server"] for a, b in changed)
    client_update = any(m["install_client"] for m in added + removed) or any(
        a["install_client"] or b["install_client"] for a, b in changed) or (
        (old.get("context") or {}).get("minecraft") != new["context"]["minecraft"]
        or (old.get("context") or {}).get("loader_version") != new["context"]["loader_version"])
    return {"added": added, "removed": removed, "changed": changed, "context_changed": ctx_changed,
            "world_affecting": world_affecting, "client_update_required": client_update,
            "content_mod_removed": any(m["install_server"] and m["install_client"] for m in removed)}
