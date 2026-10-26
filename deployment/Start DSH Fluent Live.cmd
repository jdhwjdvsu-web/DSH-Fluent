@echo off
cd /d "D:\dsh-fluent\workspace\lease-handoff\20261026-lease-2a3f007e-r3\source"
"D:\dsh-fluent\workspace\chat-apply\dev-20261023T150855Z-bf985a92\envs\python\Scripts\python.exe" -I -B -X utf8 "D:\dsh-fluent\workspace\lease-handoff\20261026-lease-2a3f007e-r3\source\scripts\launch_primary.py"
if errorlevel 1 pause
