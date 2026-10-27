@echo off
cd /d "D:\dsh-fluent\workspace\session-isolation\20261027\source"
"D:\dsh-fluent\workspace\chat-apply\dev-20261023T150855Z-bf985a92\envs\python\Scripts\python.exe" -I -B -X utf8 "D:\dsh-fluent\workspace\session-isolation\20261027\source\scripts\launch_primary.py"
if errorlevel 1 pause
