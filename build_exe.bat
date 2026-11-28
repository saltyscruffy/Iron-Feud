@echo off
setlocal
cd /d "%~dp0"
title Building Iron Feud
echo.
echo  ===== Building Iron Feud (folder version) =====
echo.

set "PY=python"
where py >nul 2>nul && set "PY=py -3"
%PY% --version >nul 2>nul
if errorlevel 1 (
  echo  Python was not found.
  echo  Install Python 3.9 or newer from https://www.python.org/downloads/
  echo  and tick "Add python.exe to PATH" in the installer, then run this again.
  pause
  exit /b 1
)
%PY% --version

echo.
echo  Installing PyInstaller (the tool that makes the .exe)...
%PY% -m pip install --upgrade pyinstaller
if errorlevel 1 (
  echo  Could not install PyInstaller. Check your internet connection and try again.
  pause
  exit /b 1
)

rem clear out any earlier build
rmdir /s /q build >nul 2>nul
rmdir /s /q dist >nul 2>nul
del /q IronFeud.spec >nul 2>nul

echo.
echo  Building... this takes a minute.
rem --onedir builds a folder (IronFeud.exe + an _internal folder) instead of one self-unpacking file.
rem Antivirus programs flag that kind of build far less often. --noupx keeps the files uncompressed for the same reason.
%PY% -m PyInstaller --onedir --console --noupx --name IronFeud --icon ironfeud.ico --clean --noconfirm ironfeud.py
if errorlevel 1 (
  echo  The build failed - see the messages above.
  pause
  exit /b 1
)

rem Put the finished game in its own folder, keeping any settings from an earlier build
set "OUT=IronFeud_Game"
if not exist "%OUT%" mkdir "%OUT%"
if exist "%OUT%\_internal" rmdir /s /q "%OUT%\_internal"
xcopy /e /i /y /q "dist\IronFeud" "%OUT%" >nul
if not exist "%OUT%\ironfeud_config.json" copy /y "ironfeud_config.json" "%OUT%\" >nul
copy /y "README.md" "%OUT%\" >nul
copy /y ".env.example" "%OUT%\" >nul

rem tidy up build files
rmdir /s /q build >nul 2>nul
rmdir /s /q dist >nul 2>nul
del /q IronFeud.spec >nul 2>nul

echo.
echo  ===== Done! =====
echo  Your game is in the IronFeud_Game folder. Double-click IronFeud.exe to play.
echo  Keep the _internal folder next to IronFeud.exe - the game needs it.
echo  You can move or copy the whole IronFeud_Game folder anywhere.
echo.
explorer "%OUT%"
pause
