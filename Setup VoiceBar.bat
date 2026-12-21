@echo off
rem Installs or repairs VoiceBar. Safe to run again.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup.ps1"
pause
