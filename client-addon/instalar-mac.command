#!/bin/bash
# POMOS Minecraft - instalador del complemento (nuevos mods) para macOS (doble clic) o Linux (bash instalar-mac.command).
# No contiene mods: los baja de CurseForge (CDN oficial) y revisa su huella SHA-1.
# Uso: instalar-mac.command [--desinstalar] [ruta-del-perfil]
set -euo pipefail
AQUI="$(cd "$(dirname "$0")" && pwd)"
LISTA="$AQUI/pomos-mods.json"
DESINSTALAR=0; INST=""
for a in "$@"; do case "$a" in --desinstalar) DESINSTALAR=1;; *) INST="$a";; esac; done
pausa() { echo; read -r -p "$1" _ || true; }
sha1() { shasum -a 1 "$1" | awk '{print $1}'; }
# JSON -> lineas con campos separados por \x1f (no es espacio, asi los campos vacios no se pierden)
json_tsv() {
  local js='function run(a){var o=JSON.parse($.NSString.stringWithContentsOfFileEncodingError(a[0],4,null).js);var r=[];
    if(a[1]=="files"){o.files.forEach(function(f){r.push([f.filename,f.sha1,f.url||"",f.page||"",f.manual?"1":"0",f.replaces_filename||"",f.name,f.version].join("\u001f"))})}
    else if(a[1]=="instalados"){(o.instalados||[]).forEach(function(x){r.push(x)}); }
    else {r.push(String(a[1].split(".").reduce(function(v,k){return v[k]},o)))}
    return r.join("\n")}'
  if command -v osascript >/dev/null; then osascript -l JavaScript -e "$js" "$1" "$2"
  else python3 - "$1" "$2" <<'PY'
import json, sys
o = json.load(open(sys.argv[1], encoding="utf-8")); k = sys.argv[2]
if k == "files":
    for f in o["files"]:
        print("\x1f".join([f["filename"], f["sha1"], f.get("url") or "", f.get("page") or "", "1" if f.get("manual") else "0",
                         f.get("replaces_filename") or "", f["name"], f["version"]]))
elif k == "instalados":
    print("\n".join(o.get("instalados", [])))
else:
    v = o
    for part in k.split("."): v = v[part]
    print(v)
PY
  fi
}

NFILES=$(json_tsv "$LISTA" files | grep -c . || true)
[ "${NFILES:-0}" -gt 0 ] || { echo "ERROR: no pude leer pomos-mods.json (esta junto a este instalador?)"; exit 1; }
echo "=== POMOS Minecraft: complemento $(json_tsv "$LISTA" release_id) ==="
echo "Modpack base: $(json_tsv "$LISTA" modpack.name) (Minecraft $(json_tsv "$LISTA" minecraft))"

if [ -z "$INST" ]; then
  for r in "$HOME/Documents/curseforge/minecraft/Instances" "$HOME/curseforge/minecraft/Instances"; do
    [ -d "$r" ] || continue
    while IFS= read -r d; do [ -f "$d/minecraftinstance.json" ] && CANDS+=("$d"); done < <(find "$r" -mindepth 1 -maxdepth 1 -type d)
  done
  CANDS=("${CANDS[@]:-}")
  BMC=(); for d in "${CANDS[@]}"; do [[ "$(basename "$d")" == *"Better MC"* ]] && BMC+=("$d"); done
  if [ "${#BMC[@]}" -eq 1 ]; then INST="${BMC[0]}"
  elif [ -n "${CANDS[0]}" ]; then
    echo "Escoge tu perfil de CurseForge:"; i=1; for d in "${CANDS[@]}"; do echo "  $i) $(basename "$d")"; i=$((i+1)); done
    read -r -p "Numero: " n; INST="${CANDS[$((n-1))]}"
  else
    echo "No encontre perfiles. En CurseForge: clic derecho en el perfil > Open Folder, y arrastra esa carpeta aqui."
    read -r -p "Ruta del perfil: " INST; INST="${INST%\"}"; INST="${INST#\"}"; INST="${INST% }"
  fi
fi
MODS="$INST/mods"; [ -d "$MODS" ] || { echo "No existe la carpeta mods en $INST"; exit 1; }
echo "Perfil: $INST"
FID=$(grep -o '"installedFile"[^}]*"id": *[0-9]*' "$INST/minecraftinstance.json" 2>/dev/null | grep -o '[0-9]*$' | head -1 || true)
WANT=$(json_tsv "$LISTA" modpack.file)
if [ -n "$FID" ] && [ "$FID" != "$WANT" ]; then
  echo "OJO: tu perfil tiene otra version del modpack (archivo $FID). El server usa $(json_tsv "$LISTA" modpack.url)"
  read -r -p "Seguir de todos modos? (s/n) " ok; [ "$ok" = s ] || exit 1
fi
MARCA="$INST/pomos-instalado.json"

if [ $DESINSTALAR = 1 ]; then
  [ -f "$MARCA" ] || { echo "No hay complemento POMOS en este perfil."; exit 0; }
  while IFS= read -r f; do [ -n "$f" ] && rm -f "$MODS/$f" && echo "quitado $f"; done < <(json_tsv "$MARCA" instalados)
  R=$(json_tsv "$MARCA" respaldo); [ -d "$R" ] && mv -f "$R"/*.jar "$MODS"/ 2>/dev/null || true
  rm -f "$MARCA"; echo "Listo: perfil regresado a como estaba."; pausa "Enter para cerrar"; exit 0
fi

# reusar el respaldo de la primera instalacion, para que desinstalar siempre regrese lo original
RESP=""; [ -f "$MARCA" ] && RESP=$(json_tsv "$MARCA" respaldo 2>/dev/null || true)
[ -n "$RESP" ] && [ -d "$RESP" ] || RESP="$INST/mods-respaldo-POMOS-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$RESP"
INSTALADOS=()
if [ -f "$MARCA" ]; then
  AHORA=$(json_tsv "$LISTA" files | cut -d $'\x1f' -f1)
  while IFS= read -r f; do
    [ -n "$f" ] && ! grep -qxF "$f" <<<"$AHORA" && [ -f "$MODS/$f" ] && mv -f "$MODS/$f" "$RESP/" && echo "movido a respaldo (ya no se usa): $f"
  done < <(json_tsv "$MARCA" instalados)
fi
MANUALES=()
while IFS=$'\x1f' read -r fn sh url page manual repl name ver; do
  [ -n "$repl" ] && [ -f "$MODS/$repl" ] && mv -f "$MODS/$repl" "$RESP/" && echo "  reemplazando $repl"
  if [ -f "$MODS/$fn" ] && [ "$(sha1 "$MODS/$fn")" = "$sh" ]; then echo "  ya estaba: $name $ver"; INSTALADOS+=("$fn"); continue; fi
  if [ "$manual" = 1 ]; then MANUALES+=("$fn"$'\x1f'"$sh"$'\x1f'"$page"$'\x1f'"$name"); continue; fi
  echo "  bajando: $name $ver"
  curl -fsSL --retry 3 -o "$MODS/$fn.part" "$url"
  if [ "$(sha1 "$MODS/$fn.part")" != "$sh" ]; then rm -f "$MODS/$fn.part"; echo "ERROR: $fn no coincide con su huella SHA-1. No se instalo."; exit 1; fi
  mv -f "$MODS/$fn.part" "$MODS/$fn"; INSTALADOS+=("$fn")
done < <(json_tsv "$LISTA" files)

for m in "${MANUALES[@]:-}"; do
  [ -n "$m" ] || continue
  IFS=$'\x1f' read -r fn sh page name <<<"$m"
  B="$HOME/Downloads/$fn"
  if ! { [ -f "$B" ] && [ "$(sha1 "$B")" = "$sh" ]; }; then
    echo; echo ">>> $name: su autor no permite descargas automaticas."
    echo "    Se va a abrir su pagina de CurseForge. Dale 'Download' y deja que se guarde en Descargas."
    echo "    Archivo esperado: $fn"
    (open "$page" 2>/dev/null || xdg-open "$page" 2>/dev/null || echo "    Abre: $page") &
    t=0; until [ -f "$B" ] && [ "$(sha1 "$B")" = "$sh" ]; do sleep 3; t=$((t+3)); [ $t -gt 600 ] && { echo "No encontre $fn en Descargas. Bajalo y vuelve a correr esto."; exit 1; }; done
  fi
  cp -f "$B" "$MODS/$fn"; INSTALADOS+=("$fn"); echo "  listo: $name"
done
[ -d "$AQUI/overrides" ] && cp -R "$AQUI/overrides/." "$INST/"
# Mundos de un jugador: con Twilight Forest, la opcion suppressGhostMushrooms de C2ME (que el modpack
# prende) rompe chunks nuevos y puede congelar el juego. Solo se cambia esa linea; lo demas queda igual.
C2ME="$INST/config/c2me.toml"
if [ -f "$C2ME" ] && grep -Eq '^[[:space:]]*suppressGhostMushrooms[[:space:]]*=[[:space:]]*true' "$C2ME"; then
  sed -E 's/^([[:space:]]*suppressGhostMushrooms[[:space:]]*=[[:space:]]*)true/\1false/' "$C2ME" > "$C2ME.pomos-tmp" && mv -f "$C2ME.pomos-tmp" "$C2ME"
  echo "  arreglado: config/c2me.toml (suppressGhostMushrooms = false)"
fi

{ printf '{"release_id": "%s", "respaldo": "%s", "fecha": "%s", "instalados": [' "$(json_tsv "$LISTA" release_id)" "$RESP" "$(date -u +%FT%TZ)"
  sep=""; for f in "${INSTALADOS[@]}"; do printf '%s"%s"' "$sep" "$f"; sep=", "; done; printf ']}\n'; } > "$MARCA"
echo; echo "Listo: ${#INSTALADOS[@]} mods instalados. Lo que se reemplazo quedo en:"; echo "  $RESP"
echo "Abre CurseForge, dale Play a ese perfil y entra al server."
pausa "Enter para cerrar"
