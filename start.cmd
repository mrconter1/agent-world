@echo off
rem Opens a new world, paused. Press Start in the page. Extra options go straight to main.py.
cd /d "%~dp0"
start "" http://127.0.0.1:8797
python main.py %*
