@echo off
REM Launch the analyser from the source tree.
setlocal
cd /d "%~dp0"
python app.py %*
