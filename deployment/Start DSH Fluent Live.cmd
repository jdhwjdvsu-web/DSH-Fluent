@echo off
cd /d "D:\dsh-fluent\workspace\universal-execution\20261026\source"
"D:\dsh-fluent\workspace\chat-apply\dev-20261023T150855Z-bf985a92\envs\python\Scripts\python.exe" -I -B -X utf8 "D:\dsh-fluent\workspace\universal-execution\20261026\source\scripts\launch_primary.py"
if errorlevel 1 pause
