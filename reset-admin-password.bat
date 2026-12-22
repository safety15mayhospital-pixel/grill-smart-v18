@echo off
setlocal
cd /d "%~dp0"
title Grill Smart - Reset Admin Password
set "PY_CMD="
where py >nul 2>nul
if not errorlevel 1 set "PY_CMD=py -3"
if not defined PY_CMD (
  where python >nul 2>nul
  if not errorlevel 1 set "PY_CMD=python"
)
if not defined PY_CMD (
  echo Python was not found. Install Python 3.10 or newer.
  pause
  exit /b 1
)
%PY_CMD% reset-admin-password.py
pause
