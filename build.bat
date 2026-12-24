@echo off
cd /d "%~dp0"
py -m pip install PySide6 pyinstaller || goto :fail
py -m PyInstaller --noconfirm --windowed --name MyPlayer player.py || goto :fail
dist\MyPlayer\MyPlayer.exe --register
echo Done.
pause
exit /b
:fail
echo Build failed. See the error above.
pause