@echo off
rem Start the Slack bot. Double-click for a practice run, or:  start.bat people.xlsx
cd /d "%~dp0"
set "PY=py -3"
%PY% --version >nul 2>&1 || set "PY=python"
%PY% -c "import sys; sys.exit(sys.version_info < (3, 12))" >nul 2>&1
if errorlevel 1 (
  echo Please install Python 3.12 or newer from https://www.python.org/downloads/ and then run this again.
  pause
  exit /b 1
)
if not exist .venv\Scripts\python.exe (
  echo Setting up. This takes a minute or two, once.
  %PY% -m venv .venv
)
.venv\Scripts\python -m pip install -q --disable-pip-version-check -r requirements.txt
if errorlevel 1 (
  echo The setup did not finish. Check your internet connection and run this again.
  pause
  exit /b 1
)
.venv\Scripts\python -m pulse.bot %*
set "RESULT=%ERRORLEVEL%"
pause
exit /b %RESULT%
