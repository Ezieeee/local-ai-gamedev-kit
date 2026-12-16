@echo off
rem Puts this kit's nodes into ComfyUI, then downloads the 3D, skeleton and motion models you choose.
rem Safe to run again: finished files are skipped, interrupted ones continue.
chcp 65001 >nul
setlocal
title 3D models
set "COMFYUI=%~dp0ComfyUI\ComfyUI"
set "PY=%~dp0ComfyUI\python_embeded\python.exe"
if not exist "%PY%" (
  echo ERROR: ComfyUI was not found in %~dp0ComfyUI
  echo Unpack the portable version there first, see README, "ComfyUI".
  echo.
  pause
  exit /b 1
)
if exist "%~dp0comfyui-nodes\gamedev3d" xcopy /E /I /Y /Q "%~dp0comfyui-nodes" "%COMFYUI%\custom_nodes" >nul
"%PY%" -s "%COMFYUI%\custom_nodes\gamedev3d\download.py" %*
echo.
pause
