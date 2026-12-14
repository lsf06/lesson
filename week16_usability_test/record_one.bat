@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Week16 - record one session
set "PY=C:\Users\user\AppData\Local\Python310\python.exe"
if not exist "%PY%" set "PY=python"

echo.
echo   ===== Week 16 usability test: record ONE task =====
echo   Run this once per (person + task). A person with 4 tasks = 4 runs.
echo.
echo   T1 = find the latest reading and say the device time
echo   T2 = trigger a NEW collection, say new or old and why
echo   T3 = take one photo, say if the picture is usable, retake or skip
echo   T4 = voice area: usable or not, did the page explain why
echo.
echo   (offline double-state T4 from the in-person version is covered in week14)

set "P="
set "T="
set /p "P=Participant ID (e.g. P01): "
if "%P%"=="" exit /b
set "R="
set /p "R=Round (1 or 2, default 1): "
if "%R%"=="" set "R=1"
set /p "T=Task (T1/T2/T3/T4): "
if "%T%"=="" exit /b

echo.
echo   Recording: participant=%P% task=%T% round=%R%
echo   Answer the 6 questions with y / n / na, then press Enter.
echo.

"%PY%" session_tool.py --record --participant %P% --task %T% --round %R%

echo.
echo   Done. Data appended to data\sessions.jsonl
echo   Close this window when you are ready for the next one.
pause
