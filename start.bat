@echo off
rem Starts CaseGuard: database, api and web (and the AI service unless COLAB_AI_URL is set in .env).
cd /d "%~dp0"
node scripts\launch.mjs start
if errorlevel 1 pause
