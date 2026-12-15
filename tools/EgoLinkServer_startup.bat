@echo off
REM Auto-start EgoLink local server at logon (silent, minimized).
REM Idempotent: start_server.ps1 skips if port 5000 is already listening.
REM To disable: delete this file from shell:startup
REM
REM 2026-12-15 入库时改：原来这里写死本机绝对路径
REM   "D:\lesson\xiaolin\lesson-main (1)\lesson-main\tools\start_server.ps1"
REM 别人 clone 到别的目录就跑不了。改用 %~dp0（本 .bat 所在目录），
REM 仓库放哪都能用。
REM
REM 用法：把本文件复制一份到
REM   %APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\
REM （注意复制到 Startup 后 %~dp0 会指向 Startup，所以建议放快捷方式而不是复制，
REM   或者把本文件留在仓库里、在 Startup 建一个指向它的快捷方式。）

start "" /min powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start_server.ps1"