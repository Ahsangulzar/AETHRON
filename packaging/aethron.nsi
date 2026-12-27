; makensis -DAPP=<source folder> -DRUNTIME=<Windows Python 3.12 with requirements.txt installed> -DOUT=<file.exe> aethron.nsi
; the official NSIS for Windows has no 64 bit stub: add -DX86 there. The program itself stays 64 bit
!ifndef X86
Target amd64-unicode
!endif
Unicode true
!include MUI2.nsh
Name "AETHRON"
OutFile "${OUT}"
InstallDir "$LOCALAPPDATA\Programs\AETHRON"
RequestExecutionLevel user
SetCompressor /SOLID lzma
!define MUI_ICON "${APP}\aethron\ui\icon.ico"
!define MUI_UNICON "${APP}\aethron\ui\icon.ico"
!define MUI_FINISHPAGE_RUN
!define MUI_FINISHPAGE_RUN_TEXT "Start AETHRON"
!define MUI_FINISHPAGE_RUN_FUNCTION Launch
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"
!define UN "Software\Microsoft\Windows\CurrentVersion\Uninstall\AETHRON"

Function Launch
  Exec '"$INSTDIR\runtime\pythonw.exe" "$INSTDIR\app\AETHRON.pyw"'
FunctionEnd

Section
  IfFileExists "$INSTDIR\runtime\python.exe" 0 +3
    nsExec::Exec '"$INSTDIR\runtime\python.exe" "$INSTDIR\app\AETHRON.pyw" --quit'
    Sleep 1500
  RMDir /r "$INSTDIR\app"
  SetOutPath "$INSTDIR\app"
  File /r /x .git /x .github /x .venv /x __pycache__ /x .pytest_cache /x .ruff_cache /x runtime /x rt /x dist /x tests "${APP}\*.*"
  SetOutPath "$INSTDIR\runtime"
  File /r /x __pycache__ "${RUNTIME}\*.*"
  SetOutPath "$INSTDIR\app"
  DetailPrint "Preparing for a fast start..."
  nsExec::Exec '"$INSTDIR\runtime\python.exe" -m compileall -q "$INSTDIR\app\aethron" "$INSTDIR\runtime\Lib"'
  CreateShortcut "$DESKTOP\AETHRON.lnk" "$INSTDIR\runtime\pythonw.exe" '"$INSTDIR\app\AETHRON.pyw"' "$INSTDIR\app\aethron\ui\icon.ico"
  CreateShortcut "$SMPROGRAMS\AETHRON.lnk" "$INSTDIR\runtime\pythonw.exe" '"$INSTDIR\app\AETHRON.pyw"' "$INSTDIR\app\aethron\ui\icon.ico"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  WriteRegStr HKCU "${UN}" "DisplayName" "AETHRON"
  WriteRegStr HKCU "${UN}" "DisplayVersion" "2.3.0"
  WriteRegStr HKCU "${UN}" "DisplayIcon" "$INSTDIR\app\aethron\ui\icon.ico"
  WriteRegStr HKCU "${UN}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
SectionEnd

Section Uninstall
  nsExec::Exec '"$INSTDIR\runtime\python.exe" "$INSTDIR\app\AETHRON.pyw" --quit'
  Sleep 1500
  RMDir /r "$INSTDIR\app"
  RMDir /r "$INSTDIR\runtime"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
  Delete "$DESKTOP\AETHRON.lnk"
  Delete "$SMPROGRAMS\AETHRON.lnk"
  DeleteRegValue HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "AETHRON"
  DeleteRegKey HKCU "${UN}"
  ; chat, settings and keys stay in %APPDATA%\AETHRON and the Credential Manager
SectionEnd
