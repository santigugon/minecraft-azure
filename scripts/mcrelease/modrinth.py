"""Minimal Modrinth v2 API client (stdlib only)."""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.modrinth.com/v2"
USER_AGENT = "minecraft-azure-release-builder/1.0"
ALLOWED_DOWNLOAD_HOSTS = {"cdn.modrinth.com"}


class ModrinthError(Exception):
    pass


class Modrinth:
    def __init__(self, api: str = API):
        self.api = api
        self._cache: dict[str, object] = {}

    def _get(self, path: str, params: dict | None = None):
        url = self.api + path
        if params:
            url += "?" + urllib.parse.urlencode({k: json.dumps(v) if isinstance(v, list) else v
                                                 for k, v in params.items()})
        if url in self._cache:
            return self._cache[url]
        last = None
        for attempt in range(5):
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    data = json.load(r)
                    self._cache[url] = data
                    return data
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    raise ModrinthError(f"not found on Modrinth: {path}") from e
                if e.code == 429 or e.code >= 500:
                    last = e
                    time.sleep(min(2 ** attempt, 20))
                    continue
                raise ModrinthError(f"Modrinth API error {e.code} for {path}") from e
            except urllib.error.URLError as e:
                last = e
                time.sleep(min(2 ** attempt, 20))
        raise ModrinthError(f"Modrinth API unavailable for {path}: {last}")

    def project(self, ref: str) -> dict:
        return self._get(f"/project/{urllib.parse.quote(ref, safe='')}")

    def project_versions(self, project_id: str, loader: str, game_version: str) -> list[dict]:
        return self._get(f"/project/{project_id}/version",
                         {"loaders": [loader], "game_versions": [game_version]})

    def version(self, version_id: str) -> dict:
        return self._get(f"/version/{urllib.parse.quote(version_id, safe='')}")

    def project_version(self, project_id: str, id_or_number: str) -> dict:
        return self._get(f"/project/{project_id}/version/{urllib.parse.quote(id_or_number, safe='')}")


def primary_file(version: dict) -> dict:
    files = version.get("files") or []
    prim = [f for f in files if f.get("primary")] or files[:1]
    if not prim:
        raise ModrinthError(f"version {version.get('id')} has no files")
    f = prim[0]
    host = urllib.parse.urlparse(f["url"]).hostname
    if host not in ALLOWED_DOWNLOAD_HOSTS:
        raise ModrinthError(f"version {version['id']} download host {host} is not allowed")
    return f
