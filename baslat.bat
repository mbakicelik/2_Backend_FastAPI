@echo off
setlocal EnableExtensions
chcp 65001 >nul
title Akilli Depo - FastAPI Backend (MSSQL)
cd /d "%~dp0"

set "VENV_DIR=.venv"
set "VENV_PY=%VENV_DIR%\Scripts\python.exe"
set "REQ_FILE=requirements.txt"
set "REQ_STAMP=%VENV_DIR%\.requirements.sha256"

echo.
echo ====================================================================
echo   Akilli Depo Backend (MSSQL + MobileSAM + DepthAnythingV2)
echo ====================================================================
echo.

if not exist ".env" (
    if exist ".env.example" (
        copy /y ".env.example" ".env" >nul
        echo [BILGI] .env dosyasi olusturuldu ^(.env.example sablonundan^).
        echo         Farkli bir MSSQL sunucusu kullaniyorsaniz .env dosyasini duzenleyin.
        echo.
    )
)

if exist "%VENV_PY%" goto :check_deps

echo [1/4] Sistemde Python 3.10+ araniyor...
call :find_python
if not defined SYS_PY (
    echo.
    echo [HATA] Python 3.10 veya uzeri bulunamadi!
    echo        Lutfen https://www.python.org/downloads/ adresinden Python 3.12 kurun
    echo        ve kurulumda "Add Python to PATH" secenegini isaretleyin.
    echo.
    pause
    exit /b 1
)

echo [2/4] Sanal ortam (.venv) olusturuluyor...
%SYS_PY% -m venv "%VENV_DIR%"
if errorlevel 1 (
    echo [HATA] .venv sanal ortami olusturulamadi.
    pause
    exit /b 1
)

echo [3/4] Gerekli Python paketleri kuruluyor (ilk calistirmada 1-2 dakika surebilir)...
"%VENV_PY%" -m pip install --upgrade pip >nul 2>&1
"%VENV_PY%" -m pip install -r "%REQ_FILE%"
if errorlevel 1 (
    echo.
    echo [HATA] Paket kurulumu basarisiz oldu. Internet baglantinizi kontrol edip tekrar deneyin.
    echo.
    pause
    exit /b 1
)
call :save_req_hash
goto :check_models

:check_deps
"%VENV_PY%" -c "import hashlib, pathlib, sys; cur=hashlib.sha256(pathlib.Path(sys.argv[1]).read_bytes()).hexdigest(); old=pathlib.Path(sys.argv[2]).read_text(encoding='utf-8').strip() if pathlib.Path(sys.argv[2]).is_file() else ''; sys.exit(0 if cur==old else 2)" "%REQ_FILE%" "%REQ_STAMP%"
if errorlevel 1 (
    echo [BILGI] requirements.txt degismis veya eksik; paketler guncelleniyor...
    "%VENV_PY%" -m pip install -r "%REQ_FILE%"
    if errorlevel 1 (
        echo.
        echo [HATA] Paket guncellemesi basarisiz oldu.
        echo.
        pause
        exit /b 1
    )
    call :save_req_hash
)

:check_models
if not exist "models\mobile_sam.encoder.onnx" goto :download_models
if not exist "models\mobile_sam.decoder.onnx" goto :download_models
if not exist "models\depth_anything_v2_small.onnx" goto :download_models
goto :start_server

:download_models
echo [4/4] Zorunlu yapay zeka modelleri indiriliyor (MobileSAM + DepthAnythingV2)...
"%VENV_PY%" -m tools.download_mobilesam
if errorlevel 1 (
    echo.
    echo [HATA] Yapay zeka modelleri indirilemedi. Internet baglantinizi kontrol edip tekrar deneyin.
    echo.
    pause
    exit /b 1
)

:start_server
"%VENV_PY%" -m tools.launcher
set "EXIT_CODE=%ERRORLEVEL%"
if not "%EXIT_CODE%"=="0" (
    echo.
    echo [HATA] Sunucu beklenmedik sekilde sonlandi (Hata kodu: %EXIT_CODE%).
    echo.
    pause
)
exit /b %EXIT_CODE%

:find_python
set "SYS_PY="
for %%C in ("py -3.12" "py -3.11" "py -3.10" "py -3" "python") do (
    %%~C -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
    if not errorlevel 1 (
        set "SYS_PY=%%~C"
        goto :eof
    )
)
goto :eof

:save_req_hash
"%VENV_PY%" -c "import hashlib, pathlib, sys; h=hashlib.sha256(pathlib.Path(sys.argv[1]).read_bytes()).hexdigest(); pathlib.Path(sys.argv[2]).write_text(h, encoding='utf-8')" "%REQ_FILE%" "%REQ_STAMP%"
goto :eof
