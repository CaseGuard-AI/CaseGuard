@echo off
rem Stops CaseGuard: closes the service windows, frees ports 3000/4000/8000, stops the database.
cd /d "%~dp0"
node scripts\launch.mjs stop
pause
