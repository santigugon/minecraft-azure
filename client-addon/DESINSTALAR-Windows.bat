@echo off
rem POMOS Minecraft: quita el complemento y regresa tu perfil como estaba.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0instalar.ps1" -Desinstalar %*
pause
