@echo off
cd /d "%~dp0"
"%~dp0.venv\Scripts\python.exe" -I -B -X utf8 "%~dp0scripts\start_preview.py"
pause
