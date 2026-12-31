@echo off
rem ---------------------------------------------------------------------------
rem  Persian ALPR - build the two executables (nothing on the target PC
rem  needs Python):
rem
rem    dist\PersianALPR\PersianALPR.exe          the server (engine + API + web UI)
rem    dist\PersianALPR\PersianALPRLauncher.exe  the launcher window
rem
rem  Double click PersianALPRLauncher.exe, choose a port, press Start.
rem
rem  You choose which optional runtimes are shipped inside the exe:
rem    ONNX Runtime (ONNX models)  always included
rem    Torch (.pt models)          optional
rem    OpenVINO (Intel speed-up)   optional
rem
rem  Fast path, no menu:  build_windows.bat 1|2|3|4
rem ---------------------------------------------------------------------------
setlocal enabledelayedexpansion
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

rem ---- which runtimes go into the exe ---------------------------------------
rem  ONNX Runtime is always shipped - choose WHICH build of it, and whether
rem  PyTorch (.pt models) goes in too.
set "ONNX_KIND=cpu"
set "SHIP_TORCH=0"
set "SHIP_OPENVINO=0"
set "PICK=%~1"
set "PICK2=%~2"
if not "%PICK%"=="" goto :have_pick

echo  Which ONNX runtime should be shipped inside the exe?
echo.
echo    [1] onnxruntime            CPU                     ^(default, ~330 MB^)
echo    [2] onnxruntime-gpu        CUDA - NVIDIA GPU       ^(needs an NVIDIA driver on the target^)
echo    [3] onnxruntime-openvino   Intel CPU/iGPU speed-up ^(no wheel for Python 3.14^)
echo.
set "PICK="
set /p "PICK=Choose 1-3 [default 1]: "
if "%PICK%"=="" set "PICK=1"
echo.
set "PICK2="
set /p "PICK2=Ship PyTorch too ^(.pt models, +2-4 GB^)? [y/N]: "
if "%PICK2%"=="" set "PICK2=n"
echo.

:have_pick
if "%PICK%"=="2" set "ONNX_KIND=gpu"
if "%PICK%"=="3" set "ONNX_KIND=openvino"
if not "%PICK%"=="1" if not "%PICK%"=="2" if not "%PICK%"=="3" (
    echo ERROR: "%PICK%" is not one of 1-3.
    pause
    exit /b 1
)
if /i "%PICK2%"=="y" set "SHIP_TORCH=1"
if /i "%PICK2%"=="yes" set "SHIP_TORCH=1"
if /i "%PICK2%"=="1" set "SHIP_TORCH=1"
if "%ONNX_KIND%"=="openvino" set "SHIP_OPENVINO=1"

set "ALPR_SHIP=onnx"
if "%SHIP_TORCH%"=="1" set "ALPR_SHIP=onnx,torch"
if "%SHIP_OPENVINO%"=="1" if "%SHIP_TORCH%"=="1" (set "ALPR_SHIP=onnx,torch,openvino") else (set "ALPR_SHIP=onnx,openvino")
if "%ONNX_KIND%"=="gpu" if "%SHIP_TORCH%"=="1" (set "ALPR_SHIP=onnx,torch,cuda") else (set "ALPR_SHIP=onnx,cuda")
echo  shipping: %ALPR_SHIP%
echo.

if not exist ".venv\Scripts\python.exe" (
    echo [1/8] creating .venv ...
    python -m venv .venv
    if errorlevel 1 goto :failed
) else (
    echo [1/8] .venv already exists
)
set "PY=.venv\Scripts\python.exe"

echo [2/8] installing the build requirements ...
"%PY%" -m pip install --quiet "pyinstaller>=6.3"
"%PY%" -c "import fastapi, uvicorn, cv2, numpy, PIL" 2>nul
if errorlevel 1 (
    echo     installing requirements.txt ...
    "%PY%" -m pip install -q -r requirements.txt
)

echo [3/8] optional runtimes ...
if "%SHIP_TORCH%"=="1" (
    set "TORCH_VARIANT=1"
    set /p "TORCH_VARIANT=    Torch build: [1] CUDA 12.x  [2] CPU only  [default 1]: "
    if "!TORCH_VARIANT!"=="" set "TORCH_VARIANT=1"
    if "!TORCH_VARIANT!"=="2" (
        echo     installing torch ^(CPU^) + ultralytics ...
        "%PY%" -m pip install -q -r requirements-torch.txt
    ) else (
        echo     installing torch ^(CUDA 12.x cu124^) + ultralytics ...
        "%PY%" -m pip install -q torch torchvision --index-url https://download.pytorch.org/whl/cu124
        "%PY%" -m pip install -q -r requirements-torch.txt
    )
    if errorlevel 1 goto :failed
    "%PY%" -c "import torch, ultralytics" 2>nul
    if errorlevel 1 (
        echo ERROR: torch/ultralytics is not importable in .venv after the install.
        echo        Try:  .venv\Scripts\python -m pip install -r requirements-torch.txt
        goto :failed
    )
) else (
    echo     torch: not shipped
    "%PY%" -m pip uninstall -y -q torch torchvision ultralytics >nul 2>nul
)

if "%ONNX_KIND%"=="gpu" (
    echo     installing onnxruntime-gpu ^(CUDA^) ...
    "%PY%" -m pip uninstall -y -q onnxruntime onnxruntime-openvino onnxruntime-gpu >nul 2>nul
    "%PY%" -m pip install -q "onnxruntime-gpu[cuda,cudnn]"
    if errorlevel 1 goto :failed
) else if "%ONNX_KIND%"=="openvino" (
    echo     installing onnxruntime-openvino ...
    "%PY%" -m pip uninstall -y -q onnxruntime onnxruntime-gpu onnxruntime-openvino >nul 2>nul
    "%PY%" -m pip install -q -r requirements-openvino.txt
    if errorlevel 1 goto :failed
) else (
    echo     installing onnxruntime ^(CPU^) ...
    "%PY%" -m pip uninstall -y -q onnxruntime-openvino onnxruntime-gpu >nul 2>nul
    "%PY%" -m pip install -q -r requirements.txt
)
"%PY%" -c "import onnxruntime as o; print('    providers:', ', '.join(o.get_available_providers()))"
if errorlevel 1 goto :failed

rem  make sure the runtime step really left a working onnxruntime behind
"%PY%" -c "import onnxruntime" 2>nul
if errorlevel 1 (
    echo ERROR: onnxruntime does not import in .venv after the runtime step.
    echo        onnx=gpu      :  .venv\Scripts\python -m pip install "onnxruntime-gpu[cuda,cudnn]"
    echo        onnx=openvino :  .venv\Scripts\python -m pip install -r requirements-openvino.txt
    echo        onnx=cpu      :  .venv\Scripts\python -m pip install -r requirements.txt
    goto :failed
)

echo [4/8] checking the ONNX model weights ...
"%PY%" -c "import os,sys; sys.exit(0 if all(os.path.isfile(os.path.join('models', f)) for f in ('plate_yolo.onnx','ocr_crnn.onnx')) else 1)"
if errorlevel 1 call :fetch_models

echo [5/8] building the web UI ...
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

echo [6/8] building the server executable ...
rem  show which onnxruntime is frozen into the exe: the GPU one must be in .venv
"%PY%" -c "import onnxruntime as o; print('    onnxruntime', o.__version__, '->', ', '.join(o.get_available_providers()))"
"%PY%" -c "import importlib.util as u; print('    .pt (torch+ultralytics):', 'yes' if (u.find_spec('torch') and u.find_spec('ultralytics')) else 'no')"
"%PY%" -m PyInstaller --noconfirm --clean build_exe.spec
if errorlevel 1 goto :failed

echo [7/8] building the launcher executable ...
"%PY%" -m PyInstaller --noconfirm --clean launcher_exe.spec
if errorlevel 1 goto :failed

echo [8/8] copying the launcher, the models and the rest of the project ...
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
echo   shipped runtimes: %ALPR_SHIP%   ^(onnx wheel: %ONNX_KIND%^)
echo   data\, snapshots and the models sit next to the exe.
echo   Copy the whole dist\PersianALPR folder to the target PC;
echo   no Python is needed there.
echo ============================================================
if exist "dist\PersianALPR" explorer "dist\PersianALPR"
pause
exit /b 0

:fetch_models
echo     weights missing - fetching with scripts\fetch_models.py ...
set "PTFLAG="
if "%SHIP_TORCH%"=="1" set "PTFLAG=--with-pt"
"%PY%" scripts\fetch_models.py %PTFLAG%
if errorlevel 1 echo     WARNING: the model download failed; the program will not read plates.
exit /b 0

:failed
echo.
echo ERROR: the build failed - see the PyInstaller output above.
pause
exit /b 1
