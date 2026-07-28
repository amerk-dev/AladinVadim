@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Aladin - stop
echo Ostanovka Aladin...
docker compose down
echo Ostanovleno.
pause
