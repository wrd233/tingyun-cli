@echo off
node "%~dp0local.mjs" start %*
exit /b %errorlevel%
