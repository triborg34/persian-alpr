@echo off
rem ============================================================================
rem  Build a SELF-CONTAINED folder: dist\Persian-ALPR\  (no Python needed)
rem
rem  Everything goes inside _internal\ : python, tkinter, onnxruntime, opencv,
rem  fastapi/uvicorn, the dashboard and models\. Copy the folder to the target PC
rem  and double-click Persian-ALPR.exe - nothing to install, nothing to download.
rem
rem  Needs internet ONCE (this build machine only): pyinstaller + the app
rem  requirements are installed into .venv-build.
rem ============================================================================
chcp 65001 >nul
setlocal enabledelayedexpansion
cd /d "%~dp0.."
title Persian ALPR - build self-contained folder

if not exist ".venv-build\Scripts\python.exe" goto :make_env

:install
echo   installing requirements + pyinstaller into .venv-build ...
".venv-build\Scripts\python.exe" -m pip install -q --disable-pip-version-check ^
    --upgrade pip || goto :err
".venv-build\Scripts\python.exe" -m pip install -q --disable-pip-version-check ^
    -r requirements.txt -r requirements-launcher.txt pyinstaller || goto :err

echo   building (takes 2-5 minutes, ~350 MB output) ...
".venv-build\Scripts\python.exe" -m PyInstaller "windows\persian_alpr_fat.spec" ^
    --noconfirm --clean || goto :err

echo.
echo   done:  %CD%\dist\Persian-ALPR\Persian-ALPR.exe
echo   copy the whole  dist\Persian-ALPR  folder - that is the program.
echo.
pause
endlocal
exit /b 0

:make_env
set "PY="
where py >nul 2>nul && set "PY=py -3.12"
if not defined PY (
    where python >nul 2>nul && set "PY=python"
)
if not defined PY (
    echo   Python 3.11 - 3.13 not found on the BUILD machine (needed to build).
    pause
    exit /b 1
)
echo   creating build environment .venv-build ...
%PY% -m venv .venv-build || goto :err
goto :install

:err
echo.
echo   build failed - read the messages above.
pause
endlocal
exit /b 1
