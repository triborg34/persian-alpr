@echo off
rem ============================================================================
rem  Build dist\Persian-ALPR-Launcher.exe with PyInstaller.
rem
rem  Run this ONCE on a machine with internet (pyinstaller + the two Persian
rem  shaping helpers are pip-installed into .venv-build). The exe itself runs
rem  fully offline.
rem
rem  Afterwards copy  dist\Persian-ALPR-Launcher.exe  into the project folder -
rem  next to backend\, engine\, models\, wheels\ and frontend\dist\ - and run it
rem  instead of RUN.bat.
rem ============================================================================
chcp 65001 >nul
setlocal enabledelayedexpansion
cd /d "%~dp0.."
title Persian ALPR - build exe

if exist ".venv-build\Scripts\python.exe" goto :have_env

set "PY="
where py >nul 2>nul && set "PY=py -3.12"
if not defined PY (
    where python >nul 2>nul && set "PY=python"
)
if not defined PY (
    echo   Python 3.11 - 3.13 not found. Install Python 3.12 64-bit and retry.
    pause
    exit /b 1
)

echo   creating build environment .venv-build ...
%PY% -m venv .venv-build || goto :err

:have_env
echo   installing pyinstaller + RTL helpers ...
".venv-build\Scripts\python.exe" -m pip install -q --disable-pip-version-check ^
    --upgrade pip pyinstaller arabic-reshaper python-bidi || goto :err

echo   building ...
".venv-build\Scripts\python.exe" -m PyInstaller "windows\alpr_launcher.spec" ^
    --noconfirm --clean || goto :err

echo.
echo   done:  %CD%\dist\Persian-ALPR-Launcher.exe
echo   copy that file into %CD%\ (next to backend\, models\, wheels\) and run it.
echo.
pause
endlocal
exit /b 0

:err
echo.
echo   build failed - read the messages above.
pause
endlocal
exit /b 1
