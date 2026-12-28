@echo off
rem POMOS Minecraft: instala los mods nuevos en tu perfil de Better MC (CurseForge).
rem Cierra Minecraft antes de correr esto.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0instalar.ps1" %*
if errorlevel 1 pause
