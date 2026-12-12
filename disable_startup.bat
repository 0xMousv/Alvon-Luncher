@echo off
rem EMERGENCY RECOVERY: removes A LUNCHER from Windows startup.
cd /d "%~dp0"
python main.py --disable-startup
pause
