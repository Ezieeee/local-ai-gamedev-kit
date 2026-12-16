@echo off
rem Local AI menu: start/switch colibri models, image to 3D (ComfyUI), stop.
rem Runs free local models only; never calls a paid API.
chcp 65001 >nul
setlocal
title Local AI (colibri)
set "COLI=%~dp0colibri\c\coli"
set "COMFY=powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0comfy.ps1""
rem Every model answers to the same name, so Kismet, Continue and Blender keep working after a switch.
set "COLI_MODEL_ID=colibri"

:menu
cls
echo ============================================
echo   LOCAL AI  (runs only on your PC)
echo ============================================
echo.
echo   1  Qwen4-35B       USE THIS: Unreal/Kismet, Blender, VS Code agent, Unity, reads images too
echo   2  Qwen3-Coder     simple code chat only (not for Kismet, Blender or agent mode)
echo   3  Qwen-Image      image generation (textures, icons, concept art)
echo   4  Image to 3D     ComfyUI: picture -^> 3D model -^> texture -^> skeleton -^> animation, for Unreal and Blender
echo   T  Texture set     seamless textures as PNG: color, normal, roughness, height, alpha... for Unreal, Blender
echo   D  3D models       download the models for 4: shape, texture, skeleton, motion (choose which ones)
echo.
echo   5  Stop            stop everything (frees the VRAM)
echo   6  Status          what is running now
echo   7  Open chat       in the browser (colibri)
echo   8  Exit            (whatever is running keeps running in the background)
echo.
echo   Only one fits on the graphics card at a time: switching stops the other.
echo.
set "CH="
set /p "CH=Choose (1-8, T, D): "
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
goto menu

:start
echo.
echo Stopping the running model (if any)...
%COMFY% stop
py -3 "%COLI%" stop >nul 2>&1
echo Starting %MODEL% (first load: 1-2 minutes)...
py -3 "%COLI%" setup --yes --model %MODEL% --background --no-browser
py -3 "%~dp0image-sizes.py"
echo.
echo Waiting for the model to load...
py -3 "%~dp0wait-ready.py"
echo.
echo Chat:            http://127.0.0.1:8790/
echo OpenAI URL:      http://127.0.0.1:8000/v1     (model: colibri, key: local)
echo Anthropic URL:   http://127.0.0.1:8000
echo.
pause
goto menu

:comfy
echo.
echo Stopping colibri (3D needs the whole graphics card)...
py -3 "%COLI%" stop >nul 2>&1
%COMFY% start
echo.
echo In the browser: Workflows on the left, then "3D 0 - ALL IN ONE". Four green boxes: shape, mesh, texture, motion.
echo "3D 2": several views of the same object. "3D 4": skeleton and motion for a model you already have.
echo Finished models:   %~dp0ComfyUI\ComfyUI\output\3d
echo.
pause
goto menu

:stop
echo.
%COMFY% stop
py -3 "%COLI%" stop
echo.
pause
goto menu

:status
echo.
py -3 "%COLI%" status
%COMFY% status
echo.
nvidia-smi --query-gpu=memory.used,memory.total --format=csv
echo.
pause
goto menu

:textures
echo.
py -3 "%~dp0texture-maker.py" --ready
if not errorlevel 1 goto draw
echo The image model is not running. Starting Qwen-Image (first load: 1-2 minutes)...
%COMFY% stop
py -3 "%COLI%" stop >nul 2>&1
py -3 "%COLI%" setup --yes --model qwen-image-2.1-turbo --background --no-browser
py -3 "%~dp0image-sizes.py"
py -3 "%~dp0wait-ready.py"
:draw
echo.
py -3 "%~dp0texture-maker.py"
echo.
pause
goto menu
