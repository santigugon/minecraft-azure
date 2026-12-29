# POMOS Minecraft - instalador del complemento (nuevos mods) para Windows.
# Lo abre INSTALAR-Windows.bat. No contiene mods: los baja de CurseForge (CDN oficial) y revisa su huella SHA-1.
param([string]$Instancia = "", [switch]$Desinstalar)
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$aqui = Split-Path -Parent $MyInvocation.MyCommand.Path
$lista = Get-Content -Raw -Encoding UTF8 (Join-Path $aqui "pomos-mods.json") | ConvertFrom-Json

function Pausa($msg) { Write-Host ""; Read-Host $msg | Out-Null }
function Sha1($ruta) { (Get-FileHash -Algorithm SHA1 -LiteralPath $ruta).Hash.ToLower() }

Write-Host "=== POMOS Minecraft: complemento $($lista.release_id) ===" -ForegroundColor Cyan
Write-Host "Modpack base: $($lista.modpack.name) (Minecraft $($lista.minecraft))"

# 1. Encontrar la instancia de CurseForge
if (-not $Instancia) {
  $raices = @("$env:USERPROFILE\curseforge\minecraft\Instances", "$env:USERPROFILE\Documents\curseforge\minecraft\Instances")
  $candidatas = @()
  foreach ($r in $raices) { if (Test-Path $r) { $candidatas += Get-ChildItem -Directory $r | Where-Object { Test-Path (Join-Path $_.FullName "minecraftinstance.json") } } }
  $bmc = @($candidatas | Where-Object { $_.Name -like "*Better MC*" })
  if ($bmc.Count -eq 1) { $Instancia = $bmc[0].FullName }
  elseif ($candidatas.Count -gt 0) {
    Write-Host "`nEscoge tu perfil de CurseForge:"
    for ($i = 0; $i -lt $candidatas.Count; $i++) { Write-Host "  $($i+1)) $($candidatas[$i].Name)" }
    $n = [int](Read-Host "Numero")
    $Instancia = $candidatas[$n - 1].FullName
  } else {
    Write-Host "No encontre perfiles de CurseForge. En CurseForge: clic derecho en el perfil > Open Folder, y pega aqui esa ruta." -ForegroundColor Yellow
    $Instancia = (Read-Host "Ruta del perfil").Trim('"')
  }
}
$mods = Join-Path $Instancia "mods"
if (-not (Test-Path $mods)) { throw "No existe la carpeta mods en $Instancia" }
Write-Host "Perfil: $Instancia"

# 2. Revisar que sea la version correcta del modpack
try {
  $inst = Get-Content -Raw -Encoding UTF8 (Join-Path $Instancia "minecraftinstance.json") | ConvertFrom-Json
  $fid = $inst.installedModpack.installedFile.id
  if ($fid -and $fid -ne $lista.modpack.file) {
    Write-Host "OJO: tu perfil tiene otra version del modpack (archivo $fid). El server usa $($lista.modpack.url)" -ForegroundColor Yellow
    if ((Read-Host "Seguir de todos modos? (s/n)") -ne "s") { exit 1 }
  }
} catch { }

$marca = Join-Path $Instancia "pomos-instalado.json"
$respaldo = Join-Path $Instancia ("mods-respaldo-POMOS-" + (Get-Date -Format "yyyyMMdd-HHmmss"))

# Desinstalar: quita lo que puso POMOS y regresa lo que se habia movido
if ($Desinstalar) {
  if (-not (Test-Path $marca)) { Write-Host "No hay complemento POMOS instalado en este perfil."; exit 0 }
  $prev = Get-Content -Raw $marca | ConvertFrom-Json
  foreach ($f in $prev.instalados) { $p = Join-Path $mods $f; if (Test-Path $p) { Remove-Item $p; Write-Host "quitado $f" } }
  if ($prev.respaldo -and (Test-Path $prev.respaldo)) { Get-ChildItem $prev.respaldo -Filter *.jar | Move-Item -Destination $mods -Force }
  Remove-Item $marca; Write-Host "Listo: perfil regresado a como estaba." -ForegroundColor Green; Pausa "Enter para cerrar"; exit 0
}

# reusar el respaldo de la primera instalacion, para que desinstalar siempre regrese lo original
if (Test-Path $marca) { $p0 = Get-Content -Raw $marca | ConvertFrom-Json; if ($p0.respaldo -and (Test-Path $p0.respaldo)) { $respaldo = $p0.respaldo } }
New-Item -ItemType Directory -Force $respaldo | Out-Null
$instalados = @()
# 3. Quitar archivos de una version anterior del complemento que ya no se usan
if (Test-Path $marca) {
  $prev = Get-Content -Raw $marca | ConvertFrom-Json
  $ahora = @($lista.files | ForEach-Object { $_.filename })
  foreach ($f in $prev.instalados) { if ($ahora -notcontains $f -and (Test-Path (Join-Path $mods $f))) { Move-Item (Join-Path $mods $f) $respaldo -Force; Write-Host "movido a respaldo (ya no se usa): $f" } }
}
# 4. Instalar cada mod
$manuales = @()
foreach ($f in $lista.files) {
  $dest = Join-Path $mods $f.filename
  if ($f.replaces_filename) {
    $viejo = Join-Path $mods $f.replaces_filename
    if (Test-Path $viejo) { Move-Item $viejo $respaldo -Force; Write-Host "  reemplazando $($f.replaces_filename)" }
  }
  if ((Test-Path $dest) -and ((Sha1 $dest) -eq $f.sha1)) { Write-Host "  ya estaba: $($f.name) $($f.version)"; $instalados += $f.filename; continue }
  if ($f.manual) { $manuales += $f; continue }
  Write-Host "  bajando: $($f.name) $($f.version)"
  $tmp = "$dest.part"
  for ($intento = 1; $intento -le 3; $intento++) {
    try { Invoke-WebRequest -UseBasicParsing -Uri $f.url -OutFile $tmp; break } catch { if ($intento -eq 3) { throw } ; Start-Sleep 3 }
  }
  if ((Sha1 $tmp) -ne $f.sha1) { Remove-Item $tmp; throw "El archivo $($f.filename) no coincide con su huella SHA-1. No se instalo." }
  Move-Item $tmp $dest -Force
  $instalados += $f.filename
}
# 5. Mods cuyo autor no permite descargas automaticas: se bajan a mano desde CurseForge
foreach ($f in $manuales) {
  $descargas = Join-Path $env:USERPROFILE "Downloads"
  $bajado = Join-Path $descargas $f.filename
  if (-not ((Test-Path $bajado) -and ((Sha1 $bajado) -eq $f.sha1))) {
    Write-Host "`n>>> $($f.name): su autor no permite descargas automaticas." -ForegroundColor Yellow
    Write-Host "    Se va a abrir su pagina de CurseForge. Dale 'Download' y deja que se guarde en Descargas."
    Write-Host "    Archivo esperado: $($f.filename)"
    Start-Process $f.page
    $limite = (Get-Date).AddMinutes(10)
    while (-not ((Test-Path $bajado) -and ((Sha1 $bajado) -eq $f.sha1))) {
      if ((Get-Date) -gt $limite) { throw "No encontre $($f.filename) en Descargas. Bajalo y vuelve a correr el instalador." }
      Start-Sleep 3
    }
  }
  Copy-Item $bajado (Join-Path $mods $f.filename) -Force
  $instalados += $f.filename
  Write-Host "  listo: $($f.name)"
}
# 6. Configuraciones del server para jugadores (si hay)
$ov = Join-Path $aqui "overrides"
if (Test-Path $ov) { Copy-Item -Recurse -Force (Join-Path $ov "*") $Instancia }
# 7. Mundos de un jugador: con Twilight Forest, la opcion suppressGhostMushrooms de C2ME (que el modpack
#    prende) rompe chunks nuevos y puede congelar el juego. Solo se cambia esa linea; lo demas queda igual.
$c2me = Join-Path $Instancia "config\c2me.toml"
if (Test-Path $c2me) {
  $txt = [IO.File]::ReadAllText($c2me)
  $nuevo = [regex]::Replace($txt, '(?m)^([ \t]*suppressGhostMushrooms[ \t]*=[ \t]*)true\b', '${1}false')
  if ($nuevo -ne $txt) { [IO.File]::WriteAllText($c2me, $nuevo); Write-Host "  arreglado: config\c2me.toml (suppressGhostMushrooms = false)" }
}

@{ release_id = $lista.release_id; instalados = $instalados; respaldo = $respaldo; fecha = (Get-Date).ToString("s") } | ConvertTo-Json | Set-Content -Encoding UTF8 $marca
Write-Host "`nListo: $($instalados.Count) mods instalados. Lo que se reemplazo quedo en:`n  $respaldo" -ForegroundColor Green
Write-Host "Abre CurseForge, dale Play a ese perfil y entra al server."
Pausa "Enter para cerrar"
