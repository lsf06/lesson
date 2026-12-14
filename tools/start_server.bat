@echo off
REM EgoLink local server launcher. Double-click this file to start the server.
REM Your own process: it survives closing terminals / agent sessions.
REM Safe when already running -- start_server.ps1 detects port 5000 and skips.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start_server.ps1" -Force
if errorlevel 1 pause
