@echo off
rem Local AI menu: start/switch colibri models, 3D models and effects (ComfyUI), stop.
rem Runs free local models only; never calls a paid API.
chcp 65001 >nul
setlocal
title Local AI (colibri)
set "COLI=%~dp0colibri\c\coli"
set "COMFY=powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0comfy.ps1""
rem Every model answers to the same name, so Kismet, Continue and Blender keep working after a switch.
set "COLI_MODEL_ID=colibri"
set "SAY=py -3 "%~dp0language.py""
set "PYTHONIOENCODING=utf-8"

:menu
cls
%SAY% menu
set "CH="
set /p "CH="
if "%CH%"=="1" (set "MODEL=qwen4-35b-iq3" & goto start)
if "%CH%"=="2" (set "MODEL=qwen3-coder" & goto start)
if "%CH%"=="3" (set "MODEL=qwen-image-2.1-turbo" & goto start)
if "%CH%"=="4" goto comfy
if "%CH%"=="5" goto stop
if "%CH%"=="6" goto status
if "%CH%"=="7" (start "" http://127.0.0.1:8790/ & goto menu)
if "%CH%"=="8" exit /b 0
if /i "%CH%"=="T" goto textures
if /i "%CH%"=="D" (call "%~dp0download-3d-models.cmd" & goto menu)
if /i "%CH%"=="L" (%SAY% switch & goto menu)
goto menu

:start
echo.
%SAY% say Stopping...
%COMFY% stop
py -3 "%COLI%" stop >nul 2>&1
echo %MODEL%
%SAY% say Starting the model (first load: 1-2 minutes)...
py -3 "%COLI%" setup --yes --model %MODEL% --background --no-browser
py -3 "%~dp0image-sizes.py"
echo.
%SAY% say Loading...
py -3 "%~dp0wait-ready.py"
echo.
%SAY% say "Chat:            http://127.0.0.1:8790/"
%SAY% say "OpenAI URL:      http://127.0.0.1:8000/v1     (model: colibri, key: local)"
%SAY% say "Anthropic URL:   http://127.0.0.1:8000"
goto back

:comfy
echo.
%SAY% say "Stopping colibri (ComfyUI needs the whole graphics card)..."
py -3 "%COLI%" stop >nul 2>&1
%COMFY% start
echo.
%SAY% comfy
goto back

:stop
echo.
%COMFY% stop
py -3 "%COLI%" stop
goto back

:status
echo.
py -3 "%COLI%" status
%COMFY% status
echo.
nvidia-smi --query-gpu=memory.used,memory.total --format=csv
goto back

:textures
echo.
py -3 "%~dp0texture-maker.py" --ready
if not errorlevel 1 goto draw
%SAY% say "The image model is not running. Starting Qwen-Image (first load: 1-2 minutes)..."
%COMFY% stop
py -3 "%COLI%" stop >nul 2>&1
py -3 "%COLI%" setup --yes --model qwen-image-2.1-turbo --background --no-browser
py -3 "%~dp0image-sizes.py"
py -3 "%~dp0wait-ready.py"
:draw
echo.
py -3 "%~dp0texture-maker.py"

:back
echo.
%SAY% say Press any key to go back to the menu.
pause >nul
goto menu
