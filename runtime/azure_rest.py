"""Tiny Azure client for the game VM (stdlib only).

Authenticates with the VM's user-assigned managed identity via IMDS. No
personal tokens, account keys, or SAS URLs live on the VM.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

IMDS = "http://169.254.169.254/metadata"
STORAGE_VERSION = "2023-11-03"
ARM_COMPUTE_VERSION = "2024-07-01"
BLOCK = 8 * 1024 * 1024


class AzureError(Exception):
    pass


def _req(method: str, url: str, headers: dict | None = None, data: bytes | None = None, timeout: int = 60):
    req = urllib.request.Request(url, method=method, headers=headers or {}, data=data)
    return urllib.request.urlopen(req, timeout=timeout)


class Azure:
    def __init__(self, storage_account: str, client_id: str):
        self.account = storage_account
        self.client_id = client_id
        self._tokens: dict[str, tuple[str, float]] = {}
        self._meta: dict | None = None

    # ---- identity -------------------------------------------------------
    def token(self, resource: str) -> str:
        tok = self._tokens.get(resource)
        if tok and tok[1] - time.time() > 300:
            return tok[0]
        q = urllib.parse.urlencode({"api-version": "2019-08-01", "resource": resource, "client_id": self.client_id})
        last = None
        for attempt in range(6):
            try:
                with _req("GET", f"{IMDS}/identity/oauth2/token?{q}", {"Metadata": "true"}, timeout=20) as r:
                    d = json.load(r)
                self._tokens[resource] = (d["access_token"], float(d["expires_on"]))
                return d["access_token"]
            except (urllib.error.URLError, OSError) as e:
                last = e
                time.sleep(min(2 ** attempt, 15))
        raise AzureError(f"IMDS token failed: {last}")

    def instance(self) -> dict:
        if self._meta is None:
            with _req("GET", f"{IMDS}/instance/compute?api-version=2021-02-01", {"Metadata": "true"}, timeout=10) as r:
                self._meta = json.load(r)
        return self._meta

    # ---- blob -----------------------------------------------------------
    def _blob_url(self, container: str, name: str) -> str:
        return f"https://{self.account}.blob.core.windows.net/{container}/{urllib.parse.quote(name)}"

    def _sh(self, extra: dict | None = None) -> dict:
        h = {"Authorization": f"Bearer {self.token('https://storage.azure.com/')}", "x-ms-version": STORAGE_VERSION}
        h.update(extra or {})
        return h

    def _retry(self, fn, what: str, attempts: int = 5):
        last = None
        for a in range(attempts):
            try:
                return fn()
            except urllib.error.HTTPError as e:
                if e.code in (404, 403, 409, 412) or 400 <= e.code < 500 and e.code not in (408, 429):
                    raise
                last = e
            except (urllib.error.URLError, OSError, TimeoutError) as e:
                last = e
            time.sleep(min(2 ** a, 20))
        raise AzureError(f"{what} failed after {attempts} attempts: {last}")

    def get_blob(self, container: str, name: str, timeout: int = 60) -> bytes:
        def go():
            with _req("GET", self._blob_url(container, name), self._sh(), timeout=timeout) as r:
                return r.read()
        return self._retry(go, f"GET {container}/{name}")

    def get_json(self, container: str, name: str, default=None):
        try:
            return json.loads(self.get_blob(container, name))
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return default
            raise

    def download_to(self, container: str, name: str, dest: Path, sha256: str | None = None,
                    deadline: float | None = None) -> None:
        tmp = dest.with_suffix(dest.suffix + ".part")
        h = hashlib.sha256()

        def go():
            with _req("GET", self._blob_url(container, name), self._sh(), timeout=120) as r, tmp.open("wb") as fh:
                while chunk := r.read(1 << 20):
                    if deadline and time.time() > deadline:
                        raise AzureError("download deadline exceeded")
                    fh.write(chunk)
                    h.update(chunk)
        self._retry(go, f"download {container}/{name}")
        if sha256 and h.hexdigest() != sha256:
            tmp.unlink(missing_ok=True)
            raise AzureError(f"sha256 mismatch for {container}/{name}")
        os.replace(tmp, dest)

    def put_blob(self, container: str, name: str, data: bytes, content_type: str = "application/json") -> None:
        def go():
            with _req("PUT", self._blob_url(container, name),
                      self._sh({"x-ms-blob-type": "BlockBlob", "Content-Type": content_type}), data=data, timeout=60):
                pass
        self._retry(go, f"PUT {container}/{name}")

    def put_json(self, container: str, name: str, obj) -> None:
        self.put_blob(container, name, json.dumps(obj, indent=1, sort_keys=True).encode())

    def upload_file(self, container: str, name: str, path: Path, deadline: float, metadata: dict | None = None) -> str:
        """Block upload with per-block retries and an overall deadline. Returns sha256."""
        url = self._blob_url(container, name)
        ids = []
        h = hashlib.sha256()
        with path.open("rb") as fh:
            i = 0
            while chunk := fh.read(BLOCK):
                if time.time() > deadline:
                    raise AzureError("backup upload deadline exceeded")
                h.update(chunk)
                bid = base64.b64encode(f"{i:08d}".encode()).decode()
                ids.append(bid)
                q = urllib.parse.urlencode({"comp": "block", "blockid": bid})

                def go(chunk=chunk, q=q):
                    with _req("PUT", f"{url}?{q}", self._sh({"Content-Length": str(len(chunk))}), data=chunk,
                              timeout=120):
                        pass
                self._retry(go, f"put block {i}")
                i += 1
        body = ("<?xml version=\"1.0\" encoding=\"utf-8\"?><BlockList>"
                + "".join(f"<Latest>{b}</Latest>" for b in ids) + "</BlockList>").encode()
        headers = {"Content-Type": "application/xml", "x-ms-blob-content-type": "application/zstd"}
        for k, v in (metadata or {}).items():
            headers[f"x-ms-meta-{k}"] = str(v)
        headers["x-ms-meta-sha256"] = h.hexdigest()

        def commit():
            with _req("PUT", f"{url}?comp=blocklist", self._sh(headers), data=body, timeout=60):
                pass
        self._retry(commit, "commit block list")
        return h.hexdigest()

    # ---- compute --------------------------------------------------------
    def deallocate_self(self) -> None:
        rid = self.instance()["resourceId"]
        url = f"https://management.azure.com{rid}/deallocate?api-version={ARM_COMPUTE_VERSION}"

        def go():
            with _req("POST", url, {"Authorization": f"Bearer {self.token('https://management.azure.com/')}",
                                    "Content-Length": "0"}, data=b"", timeout=60):
                pass
        self._retry(go, "deallocate", attempts=6)
