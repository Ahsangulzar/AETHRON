@echo off
title AETHRON offline voice
cd /d "%~dp0"
set "PY=%~dp0..\runtime\python.exe"
if not exist "%PY%" set "PY=%~dp0..\env\Scripts\python.exe"
if not exist "%PY%" set "PY=%~dp0.venv\Scripts\python.exe"
echo Installing speech recognition that works without internet...
"%PY%" -m pip install --prefer-binary faster-whisper || (echo It did not finish. Check your internet connection. & pause & exit /b 1)
echo Done. In AETHRON choose Settings, Speech recognition, On this computer.
echo The speech model, about 480 MB, is downloaded the first time you use it.
pause
