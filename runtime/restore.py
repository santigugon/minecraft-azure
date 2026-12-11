#!/usr/bin/env python3
"""Backup listing / restore tool (run on the VM via Azure Run Command).

  restore.py list                         newest backups in Blob Storage
  restore.py test   <blob-name>           restore into /srv/mc/restore-test/<ts> and verify (safe)
  restore.py apply  <blob-name> --i-understand
        Restore into the live server. Only when Minecraft is stopped. The
        current data is MOVED aside to /srv/mc/pre-restore-<ts>, never deleted.
"""
import argparse
import datetime as dt
import json
import shutil
import subprocess
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from agent import DATA, ROOT, load_env  # noqa: E402
from azure_rest import Azure  # noqa: E402


def list_backups(az: Azure, container: str) -> list[dict]:
    url = (f"https://{az.account}.blob.core.windows.net/{container}?restype=container&comp=list&prefix=world/"
           "&include=metadata")
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {az.token('https://storage.azure.com/')}",
                                               "x-ms-version": "2023-11-03"})
    with urllib.request.urlopen(req, timeout=60) as r:
        root = ET.fromstring(r.read())
    out = []
    for b in root.iter("Blob"):
        props = b.find("Properties")
        out.append({"name": b.findtext("Name"), "bytes": int(props.findtext("Content-Length")),
                    "modified": props.findtext("Last-Modified")})
    return sorted(out, key=lambda x: x["name"])


def fetch_and_extract(az: Azure, container: str, name: str, dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=False)
    tmp = dest.parent / (dest.name + ".tar.zst")
    az.download_to(container, name, tmp)
    subprocess.run(["tar", "--zstd", "-xf", str(tmp), "-C", str(dest)], check=True, timeout=3600)
    tmp.unlink()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["list", "test", "apply"])
    ap.add_argument("name", nargs="?")
    ap.add_argument("--i-understand", action="store_true")
    a = ap.parse_args()
    env = load_env()
    az = Azure(env["STORAGE_ACCOUNT"], env["VM_IDENTITY_CLIENT_ID"])
    c = env["BACKUPS_CONTAINER"]
    if a.cmd == "list":
        for b in list_backups(az, c)[-30:]:
            print(json.dumps(b))
        return 0
    if not a.name:
        print("backup name required", file=sys.stderr)
        return 2
    ts = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    if a.cmd == "test":
        dest = ROOT / "restore-test" / ts
        fetch_and_extract(az, c, a.name, dest)
        levels = [p.parent.name for p in dest.glob("*/level.dat")]
        print(json.dumps({"restored_to": str(dest), "worlds_with_level_dat": levels,
                          "files": sum(1 for _ in dest.rglob("*"))}))
        return 0 if levels else 1
    if not a.i_understand:
        print("refusing: pass --i-understand to restore into the live server", file=sys.stderr)
        return 2
    r = subprocess.run(["docker", "inspect", "-f", "{{.State.Running}}", "mc"], capture_output=True, text=True)
    if r.stdout.strip() == "true":
        print("refusing: Minecraft is running; stop it first", file=sys.stderr)
        return 2
    staged = ROOT / f"restore-staged-{ts}"
    fetch_and_extract(az, c, a.name, staged)
    aside = ROOT / f"pre-restore-{ts}"
    shutil.move(str(DATA), str(aside))
    shutil.move(str(staged), str(DATA))
    for keep in ("mods", "libraries", "versions", ".fabric"):
        if (aside / keep).exists() and not (DATA / keep).exists():
            shutil.copytree(aside / keep, DATA / keep, symlinks=True)
    print(json.dumps({"restored": a.name, "previous_data_moved_to": str(aside)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
