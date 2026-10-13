@echo off
rem Construit Capteurs2Excel.exe et le copie dans D:\capteur arduino
cd /d "%~dp0"
python -m pip install -q -r requirements.txt pyinstaller || goto :err
python -m PyInstaller --noconfirm --clean --onefile --windowed --name Capteurs2Excel ^
  --exclude-module scipy --exclude-module statsmodels --exclude-module PyQt5 --exclude-module PyQt6 ^
  --exclude-module PySide6 --exclude-module IPython --exclude-module pytest ^
  app.py || goto :err
copy /y "dist\Capteurs2Excel.exe" "..\Capteurs2Excel.exe" || goto :err
echo.
echo OK : "%~dp0..\Capteurs2Excel.exe"
exit /b 0
:err
echo ECHEC de la construction.
exit /b 1
