@echo off
cd /d "%~dp0"
start "" "%USERPROFILE%\.wingsuit\venv\Scripts\pythonw.exe" -m wingsuit.app
