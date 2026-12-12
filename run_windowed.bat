@echo off
rem Recovery / debugging: start in a normal window.
cd /d "%~dp0"
python main.py --windowed --allow-multiple
