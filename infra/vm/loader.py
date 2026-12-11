#!/usr/bin/env python3
"""Static boot loader for the game VM (installed once by cloud-init).

On every boot: read the desired release pointer from private Blob Storage
(managed identity), download + verify + extract it into a staging directory,
then hand over to that release's runtime/agent.py. If anything about the new
release is unavailable, fall back to the release already on disk.

Kept deliberately tiny; all real logic ships inside each release so it can be
updated without touching the VM definition.
"""
import hashlib
import json
import os
import shutil
import sys
import tarfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path("/srv/mc")
RELEASES = ROOT / "releases"
STATE = ROOT / "state"
ENV = {}
for line in Path("/etc/mc/agent.env").read_text().splitlines():
    if "=" in line and not line.startswith("#"):
        k, v = line.split("=", 1)
        ENV[k.strip()] = v.strip()


def log(msg):
    print(f"[loader] {msg}", flush=True)


def token():
    q = urllib.parse.urlencode({"api-version": "2019-08-01", "resource": "https://storage.azure.com/",
                                "client_id": ENV["VM_IDENTITY_CLIENT_ID"]})
    for a in range(8):
        try:
            req = urllib.request.Request(f"http://169.254.169.254/metadata/identity/oauth2/token?{q}",
                                         headers={"Metadata": "true"})
            with urllib.request.urlopen(req, timeout=15) as r:
                return json.load(r)["access_token"]
        except OSError as e:
            log(f"imds token attempt {a + 1}: {e}")
            time.sleep(min(2 ** a, 15))
    raise RuntimeError("no managed identity token")


def get(container, name, tok, dest=None):
    url = f"https://{ENV['STORAGE_ACCOUNT']}.blob.core.windows.net/{container}/{urllib.parse.quote(name)}"
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {tok}", "x-ms-version": "2023-11-03"})
    for a in range(5):
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                if dest is None:
                    return r.read()
                with open(dest, "wb") as fh:
                    shutil.copyfileobj(r, fh, 1 << 20)
                return None
        except urllib.error.HTTPError as e:
            if e.code < 500 and e.code != 429:
                raise
            time.sleep(2 ** a)
        except OSError:
            time.sleep(2 ** a)
    raise RuntimeError(f"download failed: {container}/{name}")


def safe_extract(tgz: Path, dest: Path):
    with tarfile.open(tgz, "r:gz") as tf:
        for m in tf.getmembers():
            p = Path(m.name)
            if p.is_absolute() or ".." in p.parts or not (m.isfile() or m.isdir()):
                raise RuntimeError(f"unsafe tar member {m.name}")
        tf.extractall(dest, filter="data")


def verify_tree(d: Path):
    man = json.loads((d / "release.json").read_text())
    for rel, h in man["files"].items():
        if hashlib.sha256((d / rel).read_bytes()).hexdigest() != h:
            raise RuntimeError(f"file hash mismatch {rel}")
    return man


def stage(pointer, tok):
    rid = pointer["release_id"]
    target = RELEASES / rid
    if (target / ".verified").exists():
        return rid
    tmp = RELEASES / f".staging-{rid}"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    tgz = tmp / "bundle.tar.gz"
    get(ENV["RELEASES_CONTAINER"], f"releases/{rid}/bundle.tar.gz", tok, tgz)
    if hashlib.sha256(tgz.read_bytes()).hexdigest() != pointer["bundle_sha256"]:
        raise RuntimeError("bundle sha256 mismatch")
    ex = tmp / "x"
    safe_extract(tgz, ex)
    man = verify_tree(ex)
    if man["release_id"] != rid:
        raise RuntimeError("release id mismatch")
    (ex / ".verified").write_text(pointer["bundle_sha256"])
    shutil.rmtree(target, ignore_errors=True)
    os.replace(ex, target)
    shutil.rmtree(tmp, ignore_errors=True)
    log(f"staged release {rid}")
    return rid


def main():
    for d in (RELEASES, STATE):
        d.mkdir(parents=True, exist_ok=True)
    rs = {}
    try:
        rs = json.loads((STATE / "release.json").read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        pass
    current = rs.get("current")
    candidate = None
    try:
        tok = token()
        pointer = json.loads(get(ENV["RELEASES_CONTAINER"], "pointers/desired.json", tok))
        candidate = stage(pointer, tok)
    except Exception as e:
        log(f"could not stage desired release ({e}); using current {current}")
    if candidate and candidate in (rs.get("failed") or {}):
        log(f"desired release {candidate} is marked failed; using current {current}")
        agent_release = current or candidate
    else:
        agent_release = candidate or current
    if not agent_release or not (RELEASES / agent_release / "runtime" / "agent.py").exists():
        log("no usable release on disk; giving up (watchdog will deallocate)")
        return 3
    args = [sys.executable, str(RELEASES / agent_release / "runtime" / "agent.py")]
    if candidate:
        args += ["--candidate", candidate]
    log(f"exec agent from {agent_release} (candidate={candidate})")
    os.execv(sys.executable, args)


if __name__ == "__main__":
    sys.exit(main())
