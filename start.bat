@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Aladin - launcher

where docker >nul 2>nul
if errorlevel 1 (
  echo.
  echo [!] Docker ne naiden. Ustanovite Docker Desktop:
  echo     https://www.docker.com/products/docker-desktop/
  echo.
  pause
  exit /b 1
)

echo.
echo === Zapusk Aladin ===
echo Pervyy zapusk mozhet zanyat neskolko minut (sborka obrazov).
echo.

docker compose up -d --build
if errorlevel 1 (
  echo.
  echo [!] Oshibka zapuska. Ubedites, chto Docker Desktop zapushen (znachok kita v treye).
  echo.
  pause
  exit /b 1
)

echo.
echo Zhdem gotovnosti backend...
:wait
timeout /t 3 /nobreak >nul
curl -s -o nul http://localhost:8000/health
if errorlevel 1 goto wait

echo.
echo === Gotovo! Otkryvayu http://localhost:8080 ===
start "" http://localhost:8080
echo.
echo Interfeys:  http://localhost:8080
echo API/Swagger: http://localhost:8000/docs
echo.
echo Chtoby ostanovit prilozhenie - zapustite stop.bat
echo Eto okno mozhno zakryt.
pause
