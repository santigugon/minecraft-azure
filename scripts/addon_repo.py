"""Write the public "POMOS mods" download repo from a built client add-on zip.

    python3 scripts/addon_repo.py <pomos-complemento-*.zip> <repo-dir>

The public repo only ever contains: our installer scripts, the pinned list of CurseForge files
(project/file IDs, SHA-1, official CDN links) and a README. No mod jars, no modpack files
(Better MC is "All Rights Reserved") and no server address (the whitelist is off; players get
the address from /pomos-mods in Discord).
"""
from __future__ import annotations

import json
import shutil
import sys
import zipfile
from pathlib import Path

FORBIDDEN = ("cloudapp.azure.com", ".jar")


def readme(idx: dict) -> str:
    rows = []
    for f in idx["files"]:
        how = f"[página CurseForge]({f['page']}) (descarga manual)" if f["manual"] else f"[CDN oficial]({f['url']})"
        repl = f" — reemplaza `{f['replaces_filename']}`" if f.get("replaces_filename") else ""
        rows.append(f"| {f['name']} | {f['version']} | `{f['filename']}` | {how}{repl} |")
    mp = idx["modpack"]
    return f"""# POMOS Minecraft — mods nuevos (fantasía medieval)

Complemento para el server de POMOS. Se instala **encima** del modpack
**[{mp['name']}]({mp['url']})** (Minecraft {idx['minecraft']}, {idx['loader']}).

> Este repo **no** trae mods ni archivos del modpack: trae la lista exacta y un instalador que
> baja cada mod de CurseForge (su servidor oficial) y revisa su huella SHA-1.

## Instalar (5 minutos)

1. Instala la **CurseForge App** → <https://www.curseforge.com/download/app>
2. Instala el modpack **{mp['name']}** desde este link (tiene que ser **esa** versión): <{mp['url']}>
3. Cierra Minecraft.
4. Baja el complemento: **[Releases → la más nueva → `pomos-complemento-….zip`](../../releases/latest)**
   (o *Code → Download ZIP* y usa la carpeta `complemento/`).
5. Descomprime y:
   - **Windows:** doble clic en `INSTALAR-Windows.bat`
     (si sale "Windows protegió tu PC": *Más información → Ejecutar de todas formas*).
   - **Mac:** clic derecho en `instalar-mac.command` → *Abrir* → *Abrir*.
6. Un mod (Mo' Creatures Port) no permite descargas automáticas: se abre su página de CurseForge,
   dale **Download** y el instalador lo toma solito de tu carpeta *Descargas*.
7. Abre CurseForge → tu perfil de Better MC → **Play**. La dirección del server te la da
   `/pomos-mods` en el Discord de POMOS.

**Quitarlo:** `DESINSTALAR-Windows.bat` (Windows) o `bash instalar-mac.command --desinstalar` (Mac).
Lo que el instalador reemplaza se guarda en `mods-respaldo-POMOS-<fecha>` dentro de tu perfil y se regresa al desinstalar.

**No le des "Update" al modpack en CurseForge.** Cuando el server cambie, aquí sale un complemento nuevo.

## Qué instala (versión `{idx['release_id']}`)

| Mod | Versión | Archivo | De dónde |
|---|---|---|---|
{chr(10).join(rows)}

¿Prefieres hacerlo a mano? En CurseForge: tu perfil → *Add Content* → busca cada mod de la tabla y escoge
**exactamente** ese archivo. Borra de `mods/` los archivos que dice "reemplaza".

---
*English:* add-on for the POMOS server. Install the Better MC modpack version above from CurseForge, then run the
installer from the latest release. It downloads every mod from CurseForge's official CDN and checks its SHA-1;
no third-party files are redistributed here.
"""


def main() -> int:
    zpath, out = Path(sys.argv[1]), Path(sys.argv[2])
    z = zipfile.ZipFile(zpath)
    idx = json.loads(z.read("pomos-mods.json"))
    if any(n.endswith(".jar") for n in z.namelist()):
        raise SystemExit("refusing: the add-on contains a .jar")
    comp = out / "complemento"
    if comp.exists():
        shutil.rmtree(comp)
    comp.mkdir(parents=True)
    for n in z.namelist():
        if n.endswith("/"):
            continue
        dest = comp / n
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(z.read(n))
        if n.endswith((".command", ".sh")):
            dest.chmod(0o755)
    (out / "README.md").write_text(readme(idx), encoding="utf-8")
    for p in [out / "README.md", *comp.rglob("*")]:
        if p.is_file():
            text = p.read_bytes().decode("utf-8", "ignore")
            for bad in FORBIDDEN[:1]:
                if bad in text:
                    raise SystemExit(f"refusing: {p} mentions {bad}")
    print(f"wrote {out} for {idx['release_id']} ({len(idx['files'])} mods)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
