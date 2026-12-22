@echo off
rem ============================================================================
rem  Persian ALPR  -  Windows launcher (double-click this file)
rem
rem  Everything runs offline: the packages come from .\wheels, the ONNX weights
rem  from .\models, the dashboard from .\frontend\dist. Nothing is downloaded.
rem
rem  The first run creates .\.venv and installs the wheels; after that the
rem  launcher window (tkinter) opens and you pick the port.
rem ============================================================================
chcp 65001 >nul
setlocal enabledelayedexpansion
title Persian ALPR - Launcher
cd /d "%~dp0"

if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" "windows\alpr_launcher.py"
    goto :eof
)

set "PY="
where py >nul 2>nul && set "PY=py"
if not defined PY (
    where python >nul 2>nul && set "PY=python"
)

if not defined PY (
    echo.
    echo   Python 3.10 - 3.13  not found on this PC.
    echo.
    echo   Install Python 3.12 (64-bit) from python.org, tick
    echo   "Add python.exe to PATH", then run RUN.bat again.
    echo.
    pause
    exit /b 1
)

echo   Starting the launcher with %PY% ...
echo   (first run: it builds .venv and installs from .\wheels - please wait)
echo.
%PY% "windows\alpr_launcher.py"
if errorlevel 1 pause
endlocal
