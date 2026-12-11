@echo off
rem ============================================================
rem  enable_public_mic.bat - open the course page with the mic
rem  restriction lifted for that one origin, so "hold to talk"
rem  really works on the plain-http public URL.
rem
rem  Why this file exists
rem    The public page is served over plain http on a non-localhost
rem    host, so the browser treats it as a non-secure context and
rem    refuses to expose navigator.mediaDevices at all. No server
rem    change can fix that - it is a browser rule. Chrome gives one
rem    escape hatch: mark a specific origin as trustworthy.
rem    Measured 2026-12-11: with this flag the page reports
rem    isSecureContext=true, getUserMedia returns a live track, and
rem    hold-to-talk round-trips through the server-side Vosk ASR
rem    (recognised "现在几点了", engine=public-vosk, elapsed 7.657s).
rem
rem  Two details that silently break a naive version of this script
rem    1. The flag only matches scheme+host+port. Passing the full
rem       URL with a path ( .../groups/linsufan ) does nothing.
rem    2. If Chrome is already running, a new launch reuses that
rem       process and IGNORES all command-line flags. Hence the
rem       separate --user-data-dir below: it forces a real new
rem       browser instance whose flags are actually applied.
rem ============================================================
setlocal
set "ORIGIN=http://123.58.43.162"
set "TARGET=%ORIGIN%/groups/linsufan/"
set "PROFILE=%LOCALAPPDATA%\LessonMicProfile"

set "CHROME=%ProgramFiles%\Google\Chrome\Application\chrome.exe"
if not exist "%CHROME%" set "CHROME=%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"
if not exist "%CHROME%" set "CHROME=%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"
if not exist "%CHROME%" set "CHROME="

if not defined CHROME (
  echo [ERROR] chrome.exe not found in the usual places.
  echo         Edit this file and set CHROME to your chrome.exe path.
  pause
  exit /b 2
)

echo Chrome : %CHROME%
echo Origin : %ORIGIN%   ^(flag matches this string only^)
echo Target : %TARGET%
echo Profile: %PROFILE%  ^(separate instance so flags take effect^)
echo.
echo NOTE: the page is behind basic auth - the browser will ask for the
echo       course account once. Use the same linsufan account you always use.
echo.
echo Opening... press and hold the mic button on the page once it loads.
echo.

start "" "%CHROME%" --user-data-dir="%PROFILE%" --unsafely-treat-insecure-origin-as-secure=%ORIGIN% --no-first-run --no-default-browser-check "%TARGET%"
exit /b 0
