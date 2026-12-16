@echo off
rem Drop pictures or GLB models on this file: a texture set is made from each, in the textures folder.
py -3 "%~dp0texture-maker.py" %*
pause
