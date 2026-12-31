@echo off
rem ---------------------------------------------------------------------------
rem  Persian ALPR - build the two executables (nothing on the target PC
rem  needs Python):
rem
rem    dist\PersianALPR\PersianALPR.exe          the server (engine + API + web UI)
rem    dist\PersianALPR\PersianALPRLauncher.exe  the launcher window
rem
rem  Double click PersianALPRLauncher.exe, choose a port, press Start.
rem ---------------------------------------------------------------------------
setlocal
cd /d "%~dp0"
chcp 65001 >nul
title Persian ALPR - build exe

echo ============================================================
echo   Persian ALPR - build server + launcher executables
echo ============================================================
echo.

where python >nul 2>nul
if errorlevel 1 (
    echo ERROR: Python was not found on THIS build machine.
    echo        Install Python 3.11+ ^(python.org^) - the target PC does not need it.
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo [1/7] creating .venv ...
    python -m venv .venv
    if errorlevel 1 goto :failed
) else (
    echo [1/7] .venv already exists
)
set "PY=.venv\Scripts\python.exe"

echo [2/7] installing the build requirements ...
"%PY%" -m pip install --quiet "pyinstaller>=6.3"
"%PY%" -c "import fastapi, uvicorn, onnxruntime, cv2, numpy, PIL" 2>nul
if errorlevel 1 (
    echo     installing requirements.txt ...
    "%PY%" -m pip install -q -r requirements.txt
)

echo [3/7] checking the ONNX model weights ...
"%PY%" -c "import os,sys; sys.exit(0 if all(os.path.isfile(os.path.join('models', f)) for f in ('plate_yolo.onnx','ocr_crnn.onnx')) else 1)"
if errorlevel 1 call :fetch_models

echo [4/7] building the web UI ...
where npm >nul 2>nul
if errorlevel 1 (
    if exist "frontend\dist\index.html" (
        echo     Node.js not found - using the existing frontend\dist
    ) else (
        echo     WARNING: no Node.js and no frontend\dist - the server would have no UI
    )
) else (
    pushd frontend
    call npm ci --no-audit --no-fund
    call npm run build
    popd
)

echo [5/7] building the server executable ...
rem  show which onnxruntime is frozen into the exe: the GPU one must be in .venv
"%PY%" -c "import onnxruntime as o; print('    onnxruntime', o.__version__, '->', ', '.join(o.get_available_providers()))"
"%PY%" -c "import importlib.util as u; print('    .pt (torch/ultralytics):', 'yes' if (u.find_spec('torch') and u.find_spec('ultralytics')) else 'no - pip install -r requirements-torch.txt')"
"%PY%" -m PyInstaller --noconfirm --clean build_exe.spec
if errorlevel 1 goto :failed

echo [6/7] building the launcher executable ...
"%PY%" -m PyInstaller --noconfirm --clean launcher_exe.spec
if errorlevel 1 goto :failed

echo [7/7] copying the launcher, the models and the rest of the project ...
if exist "dist\PersianALPRLauncher.exe" copy /y "dist\PersianALPRLauncher.exe" "dist\PersianALPR\" >nul
if not exist "dist\PersianALPR\models" mkdir "dist\PersianALPR\models"
xcopy /y /q /s /e "models\*" "dist\PersianALPR\models\" >nul
xcopy /y /q /s /e /i "frontend\dist\*" "dist\PersianALPR\frontend\dist\" >nul
xcopy /y /q /s /e /i "fonts\*" "dist\PersianALPR\fonts\" >nul
xcopy /y /q /s /e /i "assets\*" "dist\PersianALPR\assets\" >nul
xcopy /y /q /s /e /i "samples\*" "dist\PersianALPR\samples\" >nul
if exist "README.md" copy /y "README.md" "dist\PersianALPR\README.md" >nul
if not exist "dist\PersianALPR\data" mkdir "dist\PersianALPR\data"

echo.
echo ============================================================
echo   DONE - both files are in dist\PersianALPR\
echo     PersianALPRLauncher.exe   double click this one
echo     PersianALPR.exe           the server ^(started by the launcher^)
echo.
echo   data\, snapshots and the models sit next to the exe.
echo   Copy the whole dist\PersianALPR folder to the target PC;
echo   no Python is needed there.
echo ============================================================
if exist "dist\PersianALPR" explorer "dist\PersianALPR"
pause
exit /b 0

:fetch_models
echo     weights missing - fetching with scripts\fetch_models.py ...
"%PY%" scripts\fetch_models.py
if errorlevel 1 echo     WARNING: the model download failed; the program will not read plates.
exit /b 0

:failed
echo.
echo ERROR: the build failed - see the PyInstaller output above.
pause
exit /b 1
