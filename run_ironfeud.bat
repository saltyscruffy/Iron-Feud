@echo off
rem Runs Iron Feud straight from the Python file (no .exe needed).
cd /d "%~dp0"
set "PY=python"
where py >nul 2>nul && set "PY=py -3"
%PY% ironfeud.py %*
if errorlevel 1 pause
