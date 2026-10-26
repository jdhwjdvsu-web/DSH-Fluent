@echo off
cd /d "%~dp0"
"D:\dsh-fluent\release-prep\release-01b-20261021T080518Z-e5cd4254\test-env\Scripts\python.exe" -I -B -X utf8 "D:\dsh-fluent\workspace\manual-live\manual-4bb77b467020\launch_local.py"
if errorlevel 1 pause

