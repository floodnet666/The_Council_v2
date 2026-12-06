@echo off
setlocal EnableExtensions
title The Council 2.0 - Launcher

set "LLAMA_EXE=D:\Modelos-\llama-cpp-latest\llama-server.exe"
set "MODEL_GGUF=D:\Modelos-\gguf\MiniCPM5-15B-A2.5B-IQ4_XS.gguf"
set "BACKEND_DIR=e:\The_Council_v2\backend"
set "FRONTEND_DIR=e:\The_Council_v2\frontend"

echo ==================================================
echo   THE COUNCIL 2.0 - Inicializacao Automatica
echo ==================================================

if not exist "%LLAMA_EXE%" (
    echo [ERRO] llama-server.exe nao encontrado em: %LLAMA_EXE%
    goto :fail
)
if not exist "%MODEL_GGUF%" (
    echo [ERRO] Modelo GGUF nao encontrado em: %MODEL_GGUF%
    goto :fail
)

echo [1/3] Verificando Motor LLM (127.0.0.1:8089)...
curl.exe -sf http://127.0.0.1:8089/health >nul 2>&1
if %ERRORLEVEL% NEQ 0 (
    echo       Iniciando MiniCPM5-15B-A2.5B-IQ4_XS no llama-server...
    start "The Council - LLM" /min cmd /c ""%LLAMA_EXE%" -m "%MODEL_GGUF%" -ngl 99 --n-cpu-moe 16 -fa on -ctk q8_0 -ctv q8_0 -c 8192 --cache-reuse 256 --jinja --reasoning-format deepseek --host 127.0.0.1 --port 8089"
    call :wait_http "http://127.0.0.1:8089/health" 45 "Motor LLM"
    if errorlevel 1 goto :fail
) else (
    echo       Motor LLM ja esta ativo.
)

echo [2/3] Verificando Backend FastAPI (127.0.0.1:8000)...
curl.exe -sf http://127.0.0.1:8000/health >nul 2>&1
if %ERRORLEVEL% NEQ 0 (
    echo       Iniciando FastAPI + LangGraph + Polars...
    start "The Council - Backend" /min cmd /c "set SKIP_WARMUP=1 && uv --directory "%BACKEND_DIR%" run uvicorn main:app --host 127.0.0.1 --port 8000"
    call :wait_http "http://127.0.0.1:8000/health" 30 "Backend FastAPI"
    if errorlevel 1 goto :fail
) else (
    echo       Backend FastAPI ja esta ativo.
)

echo [3/3] Verificando Frontend Next.js (127.0.0.1:3000)...
curl.exe -sf http://127.0.0.1:3000 >nul 2>&1
if %ERRORLEVEL% NEQ 0 (
    if exist "%FRONTEND_DIR%\.next\BUILD_ID" (
        echo       Iniciando Frontend em modo producao...
        start "The Council - Frontend" /min cmd /c "npm --prefix "%FRONTEND_DIR%" run start"
    ) else (
        echo       Iniciando Frontend em modo dev...
        start "The Council - Frontend" /min cmd /c "npm --prefix "%FRONTEND_DIR%" run dev"
    )
    call :wait_http "http://127.0.0.1:3000" 30 "Frontend Next.js"
    if errorlevel 1 goto :fail
) else (
    echo       Frontend Next.js ja esta ativo.
)

echo.
echo [OK] Todos os 3 servicos estao prontos!
echo      UI:      http://localhost:3000
echo      API:     http://127.0.0.1:8000/health
echo      LLM:     http://127.0.0.1:8089/health
if /I not "%~1"=="--no-browser" (
    start "" "http://localhost:3000"
    ping -n 3 127.0.0.1 >nul
)
exit /b 0

:wait_http
set "TARGET_URL=%~1"
set /a MAX_TRIES=%~2
set "SVC_NAME=%~3"
set /a COUNT=0
:wait_loop
curl.exe -sf "%TARGET_URL%" >nul 2>&1
if %ERRORLEVEL% EQU 0 (
    echo       %SVC_NAME% online!
    exit /b 0
)
set /a COUNT+=1
if %COUNT% GEQ %MAX_TRIES% (
    echo [ERRO] Timeout aguardando %SVC_NAME% em %TARGET_URL%
    exit /b 1
)
ping -n 3 127.0.0.1 >nul
goto :wait_loop

:fail
echo.
echo Falha ao iniciar The Council 2.0. Verifique as janelas minimizadas para detalhes.
if /I not "%~1"=="--no-browser" pause
exit /b 1
