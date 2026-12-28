"""Build the immutable server release bundle and the matching client .mrpack.

Both outputs are byte-for-byte deterministic for the same inputs (sorted
entries, fixed timestamps), so the release ID is a content hash.
"""
from __future__ import annotations

import gzip
import hashlib
import io
import json
import tarfile
import urllib.parse
import zipfile
from pathlib import Path

FIXED_MTIME = 315532800  # 1980-01-01, valid for zip too
FIXED_ZIP_DT = (1980, 1, 1, 0, 0, 0)


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _files(root: Path) -> list[tuple[str, bytes]]:
    out = []
    if not root.exists():
        return out
    for p in sorted(root.rglob("*")):
        if p.is_file() and p.name not in (".gitkeep", ".DS_Store") and "__pycache__" not in p.parts:
            out.append((p.relative_to(root).as_posix(), p.read_bytes()))
    return out


def _tar_gz(entries: list[tuple[str, bytes, int]]) -> bytes:
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.PAX_FORMAT) as tf:
        for name, data, mode in sorted(entries):
            ti = tarfile.TarInfo(name)
            ti.size, ti.mtime, ti.mode = len(data), FIXED_MTIME, mode
            ti.uid = ti.gid = 0
            ti.uname = ti.gname = "root"
            tf.addfile(ti, io.BytesIO(data))
    out = io.BytesIO()
    with gzip.GzipFile(fileobj=out, mode="wb", mtime=0, compresslevel=9) as gz:
        gz.write(raw.getvalue())
    return out.getvalue()


def _zip(entries: list[tuple[str, bytes]], executable: tuple[str, ...] = ()) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in sorted(entries):
            zi = zipfile.ZipInfo(name, date_time=FIXED_ZIP_DT)
            zi.compress_type = zipfile.ZIP_DEFLATED
            if executable:
                # add-on zips only (keeps .mrpack bytes identical to earlier builds): unix regular files,
                # with the execute bit on scripts so macOS can double-click them
                zi.create_system = 3
                zi.external_attr = (0o100000 | (0o755 if name.endswith(executable) else 0o644)) << 16
            else:
                zi.external_attr = 0o644 << 16
            zf.writestr(zi, data)
    return out.getvalue()


def build_client_pack(server: dict, lock: dict, artifacts: list[dict], client_overrides: list[tuple[str, bytes]],
                      release_id: str, custom_files: dict[str, bytes]) -> tuple[bytes, dict]:
    files = []
    for m in lock["mods"]:
        if not m["install_client"]:
            continue
        files.append({
            "path": f"mods/{m['filename']}",
            "hashes": {"sha1": m["sha1"], "sha512": m["sha512"]},
            "env": {"client": "required",
                    "server": "required" if m["install_server"] else "unsupported"},
            "downloads": [m["url"]],
            "fileSize": m["size"],
        })
    deps = {"minecraft": server["minecraft"]["version"]}
    if server["loader"]["type"] == "fabric":
        deps["fabric-loader"] = server["loader"]["version"]
    index = {
        "formatVersion": 1,
        "game": "minecraft",
        "versionId": release_id,
        "name": server["server"]["motd"][:60] or "Minecraft",
        "summary": f"Client pack for release {release_id}",
        "files": sorted(files, key=lambda f: f["path"]),
        "dependencies": deps,
    }
    entries = [("modrinth.index.json", json.dumps(index, indent=2, sort_keys=True).encode())]
    entries += [(f"overrides/{rel}", data) for rel, data in client_overrides]
    for a in artifacts:
        if a["kind"] == "mod" and a["side"] in ("both", "client"):
            if a["id"] not in custom_files:
                raise SystemExit(f"custom artifact {a['id']} goes into the client pack: build needs --custom-dir")
            entries.append((f"overrides/mods/{a['filename']}", custom_files[a["id"]]))
    return _zip(entries), index


def cf_cdn_url(file_id: int, filename: str) -> str:
    """Official CurseForge CDN location of a file (same as the API's downloadUrl)."""
    return f"https://edge.forgecdn.net/files/{file_id // 1000}/{file_id % 1000}/{urllib.parse.quote(filename)}"


def build_client_addon(repo: Path, server: dict, cfx: dict, client_overrides: list[tuple[str, bytes]],
                       release_id: str) -> tuple[bytes, dict]:
    """Add-on for players who already have the CurseForge modpack installed.

    It holds NO third-party files: only a list of pinned CurseForge files (downloaded by the
    installer from CurseForge's own CDN and checked by SHA-1), our installer scripts, and our own
    client config overrides. Files whose authors block third-party downloads are opened in the
    browser for the player to download from CurseForge themselves."""
    files = []
    for f in cfx["files"]:
        if f["side"] not in ("both", "client"):
            continue
        files.append({
            "name": f["name"], "version": f["version"], "project": f["project"], "file": f["file"],
            "filename": f["filename"], "sha1": f["sha1"], "size": f["size"],
            "url": cf_cdn_url(f["file"], f["filename"]) if f["download"] == "api" else None,
            "page": f.get("page"),
            "manual": f["download"] == "manual",
            "replaces_filename": f.get("replaces_filename"),
        })
    mp = server["modpack"]
    index = {
        "format": 1,
        "release_id": release_id,
        "minecraft": server["minecraft"]["version"],
        "loader": f"{server['loader']['type']} {server['loader']['version']}",
        "modpack": {"name": mp["name"], "project": mp["project"], "file": int(mp["version"]),
                    "url": f"https://www.curseforge.com/minecraft/modpacks/{mp['project']}/files/{mp['version']}"},
        "files": sorted(files, key=lambda x: x["filename"].lower()),
        "overrides": sorted(rel for rel, _ in client_overrides),
    }
    entries = [("pomos-mods.json", json.dumps(index, indent=2, sort_keys=True).encode())]
    entries += [(f"overrides/{rel}", data) for rel, data in client_overrides]
    for rel, data in _files(repo / "client-addon"):
        if rel.endswith((".bat", ".txt")):
            data = data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")   # Windows line endings
        entries.append((rel, data))
    return _zip(entries, executable=(".command", ".sh")), index


def build_release(repo: Path, server: dict, lock: dict, artifacts: list[dict],
                  custom_files: dict[str, bytes] | None = None, cf_extras: dict | None = None) -> dict:
    """Return dict with release_id, manifest, bundle bytes, mrpack bytes."""
    custom_files = custom_files or {}
    cf_extras = cf_extras or {"exclude": [], "files": []}
    cfg = repo / "config"
    server_overrides = _files(cfg / "overrides" / "server")
    client_overrides = _files(cfg / "overrides" / "client")
    datapacks = _files(cfg / "datapacks")
    runtime_files = _files(repo / "runtime")

    content = {
        "server": server,
        "lock": lock,
        "artifacts": artifacts,
        "server_overrides": {r: sha256_bytes(d) for r, d in server_overrides},
        "client_overrides": {r: sha256_bytes(d) for r, d in client_overrides},
        "datapacks": {r: sha256_bytes(d) for r, d in datapacks},
        "runtime": {r: sha256_bytes(d) for r, d in runtime_files},
    }
    curseforge_addon = (server.get("modpack") or {}).get("source") == "curseforge" and bool(cf_extras["files"])
    if cf_extras["files"] or cf_extras["exclude"]:
        content["cf_extras"] = cf_extras   # only when used, so existing release IDs are unchanged
    if curseforge_addon:
        content["client_addon"] = {r: sha256_bytes(d) for r, d in _files(repo / "client-addon")}
    content_hash = sha256_bytes(json.dumps(content, sort_keys=True, separators=(",", ":")).encode())
    release_id = f"r-{content_hash[:12]}"

    if curseforge_addon:
        # players install the CurseForge modpack, then this add-on (no .mrpack for CurseForge packs)
        mrpack, index = build_client_addon(repo, server, cf_extras, client_overrides, release_id)
        mrpack_name = f"pomos-complemento-{release_id}.zip"
    else:
        mrpack, index = build_client_pack(server, lock, artifacts, client_overrides, release_id, custom_files)
        mrpack_name = f"minecraft-{server['minecraft']['version']}-{release_id}.mrpack"

    server_mods = [m for m in lock["mods"] if m["install_server"]]
    manifest = {
        "format": 1,
        "release_id": release_id,
        "content_hash": content_hash,
        "minecraft": server["minecraft"]["version"],
        "loader": server["loader"],
        "runtime": server["runtime"],
        "eula_accepted": server["eula_accepted"],
        "modpack": server.get("modpack"),
        "server": server["server"],
        "players": server["players"],
        "lifecycle": server["lifecycle"],
        "limits": server["limits"],
        "server_mods": [{k: m[k] for k in ("project_id", "slug", "title", "version_id", "version_number",
                                           "filename", "url", "size", "sha1", "sha512")} for m in server_mods],
        "client_mods": [{k: m[k] for k in ("slug", "title", "version_number", "install_server")}
                        for m in lock["mods"] if m["install_client"]],
        "custom_artifacts": [a for a in artifacts if a["side"] in ("both", "server")],
        "curseforge_extras": {
            "exclude": [{"project": x["project"], "name": x["name"]} for x in cf_extras["exclude"]],
            "files": [{k: f.get(k) for k in ("project", "file", "name", "version", "filename", "sha1", "size",
                                             "side", "download", "artifact", "replaces_filename")}
                      for f in cf_extras["files"]],
        },
        "files": {
            **{f"server-overrides/{r}": h for r, h in content["server_overrides"].items()},
            **{f"datapacks/{r}": h for r, h in content["datapacks"].items()},
            **{f"runtime/{r}": h for r, h in content["runtime"].items()},
        },
        "client_pack": {"filename": mrpack_name, "sha256": sha256_bytes(mrpack), "size": len(mrpack)},
    }
    entries: list[tuple[str, bytes, int]] = [
        ("release.json", json.dumps(manifest, indent=2, sort_keys=True).encode(), 0o644)]
    entries += [(f"server-overrides/{r}", d, 0o644) for r, d in server_overrides]
    entries += [(f"datapacks/{r}", d, 0o644) for r, d in datapacks]
    entries += [(f"runtime/{r}", d, 0o755 if r.endswith((".py", ".sh")) else 0o644) for r, d in runtime_files]
    bundle = _tar_gz(entries)
    return {"release_id": release_id, "manifest": manifest, "bundle": bundle,
            "bundle_sha256": sha256_bytes(bundle), "mrpack": mrpack, "mrpack_name": mrpack_name,
            "mrpack_index": index}
