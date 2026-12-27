@echo off
setlocal
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0putty_keys.ps1" %*
exit /b %errorlevel%
