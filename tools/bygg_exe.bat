@echo off
REM Bygger USB_PCB.exe (mappe: dist\USB_PCB\). Kjør fra tools-mappen.
python -m pip install -r requirements.txt pyinstaller || goto :err
python -m PyInstaller --noconfirm --clean --windowed --name USB_PCB --icon assets\icon.ico --add-data "assets;assets" ^
  --collect-all moderngl --collect-all glcontext ^
  --hidden-import glcontext ^
  --exclude-module PySide6.QtWebEngineCore --exclude-module PySide6.QtQml --exclude-module PySide6.QtQuick ^
  run_app.py || goto :err
echo.
echo Lager snarveier i Start-menyen og paa skrivebordet ...
powershell -NoProfile -Command "$exe=(Resolve-Path 'dist\USB_PCB\USB_PCB.exe').Path; $w=New-Object -ComObject WScript.Shell; foreach($d in @([Environment]::GetFolderPath('Programs'),[Environment]::GetFolderPath('Desktop'))){ $s=$w.CreateShortcut((Join-Path $d 'USB_PCB.lnk')); $s.TargetPath=$exe; $s.WorkingDirectory=Split-Path $exe; $s.Save() }"
echo Ferdig: dist\USB_PCB\USB_PCB.exe
echo Soek etter USB_PCB i Start, hoyreklikk for aa feste til oppgavelinjen.
pause
exit /b 0
:err
echo Bygging feilet.
pause
exit /b 1
