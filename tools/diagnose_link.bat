@echo off
chcp 65001 >nul
rem Double-click this to find out which link is broken:
rem   board -> local server -> public VPS
rem Keep this file ASCII-only: non-ASCII in .bat gets mojibake under cp936.

set "PY=C:\Users\user\AppData\Local\Python310\python.exe"
if not exist "%PY%" set "PY=python"

"%PY%" "%~dp0diagnose_link.py"
echo.
pause
