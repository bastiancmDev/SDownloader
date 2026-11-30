@echo off
setlocal
title Netflix Propio
cd /d "%~dp0"

echo ========================================
echo   Netflix Propio
echo ========================================
echo.

REM --- Python ---
set "PYTHON=python"
if exist "%USERPROFILE%\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe" set "PYTHON=%USERPROFILE%\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe"
"%PYTHON%" --version >nul 2>&1
if errorlevel 1 goto no_python

REM --- Dependencias de Python ---
"%PYTHON%" -c "import flask, requests" >nul 2>&1
if not errorlevel 1 goto deps_ok
echo [..] Instalando flask y requests...
"%PYTHON%" -m pip install --quiet flask requests
:deps_ok
echo [OK] flask + requests

yt-dlp --version >nul 2>&1
if not errorlevel 1 goto ytdlp_ok
echo [..] Instalando yt-dlp...
"%PYTHON%" -m pip install --quiet yt-dlp
:ytdlp_ok
echo [OK] yt-dlp

REM --- Playwright (navegador headless) ---
if exist "vendor\playwright" goto pw_ok
echo [..] Instalando Playwright en vendor\ ...
"%PYTHON%" install_playwright.py
:pw_ok
if not exist "vendor\playwright" goto no_playwright
echo [OK] Playwright

REM --- ffmpeg ---
if exist "bin\ffmpeg.exe" goto ff_ok
echo [..] Descargando ffmpeg...
"%PYTHON%" install_ffmpeg.py
:ff_ok
if not exist "bin\ffmpeg.exe" goto no_ffmpeg
echo [OK] ffmpeg

echo.
echo Iniciando servidor en http://localhost:5000
echo Ctrl+C para detener.
echo.
cd web
"%PYTHON%" app.py
pause
exit /b 0

:no_python
echo [ERROR] No se encontro Python 3.10+.
echo         Instalalo desde https://www.python.org/downloads/
pause
exit /b 1

:no_playwright
echo [ERROR] No se pudo instalar Playwright.
pause
exit /b 1

:no_ffmpeg
echo [ERROR] No se pudo instalar ffmpeg.
pause
exit /b 1
