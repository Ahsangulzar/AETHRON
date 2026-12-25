@echo off
setlocal
title AETHRON setup
cd /d "%~dp0"
set "PY="
for %%V in (3.13 3.12 3.11) do if not defined PY (py -%%V -c "import sys" >nul 2>&1 && set "PY=py -%%V")
if not defined PY (
  echo Python 3.11, 3.12 or 3.13 is needed. Install it from https://www.python.org/downloads/ and run SETUP again.
  pause
  exit /b 1
)
echo Creating the environment...
if not exist .venv\Scripts\python.exe %PY% -m venv .venv || goto fail
.venv\Scripts\python.exe -m pip install --upgrade pip --quiet
echo Installing components, about 200 MB...
.venv\Scripts\python.exe -m pip install -r requirements.txt || goto fail
.venv\Scripts\python.exe -m pip install -r requirements-extra.txt
powershell -NoProfile -ExecutionPolicy Bypass -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop')+'\AETHRON.lnk'); $s.TargetPath='%~dp0.venv\Scripts\pythonw.exe'; $s.Arguments='\"%~dp0AETHRON.pyw\"'; $s.WorkingDirectory='%~dp0'; $s.IconLocation='%~dp0aethron\ui\icon.ico'; $s.Save()"
echo Done. AETHRON is on your desktop.
start "" .venv\Scripts\pythonw.exe AETHRON.pyw
timeout /t 4 >nul
exit /b 0
:fail
echo Setup did not finish. Check your internet connection and the message above.
pause
exit /b 1
