@echo off
REM Bygger USB_PCB.exe (mappe: dist\USB_PCB\). Kjør fra tools-mappen.
python -m pip install -r requirements.txt pyinstaller || goto :err
python -m PyInstaller --noconfirm --clean --windowed --name USB_PCB ^
  --collect-all moderngl --collect-all glcontext ^
  --hidden-import glcontext ^
  --exclude-module PySide6.QtWebEngineCore --exclude-module PySide6.QtQml --exclude-module PySide6.QtQuick ^
  run_app.py || goto :err
echo.
echo Ferdig: dist\USB_PCB\USB_PCB.exe
pause
exit /b 0
:err
echo Bygging feilet.
pause
exit /b 1
