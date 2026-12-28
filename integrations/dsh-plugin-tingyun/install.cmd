@echo off
node "%~dp0..\local.mjs" install %*
exit /b %errorlevel%
