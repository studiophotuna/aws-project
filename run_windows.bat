@echo off
REM One-click local start for Windows.
REM First run: finds Python, creates a private environment (.venv) and installs the packages.
REM If this PC blocks the private environment (company security settings show "Access is denied"),
REM the packages are installed for your Windows user instead.
setlocal
cd /d "%~dp0"
title AWS Project

REM ---- 1. Find Python
set "PY="
py -3 -c "import sys" >nul 2>&1 && set "PY=py -3"
if not defined PY python -c "import sys" >nul 2>&1 && set "PY=python"
if not defined PY goto nopython
%PY% -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1 || goto oldpython

REM ---- 2. Use the private environment when this PC allows it
set "RUN="
set "USERFLAG="
if exist .venv\Scripts\python.exe .venv\Scripts\python.exe -c "import sys" >nul 2>&1 && set "RUN=.venv\Scripts\python.exe"
if defined RUN goto install
if exist .venv rmdir /s /q .venv >nul 2>&1
echo Setting up for first run...
%PY% -m venv .venv >nul 2>&1
if exist .venv\Scripts\python.exe .venv\Scripts\python.exe -c "import sys" >nul 2>&1 && set "RUN=.venv\Scripts\python.exe"
if defined RUN goto install
echo This PC does not allow a private Python environment here (this is normal on some company PCs).
echo Installing the packages for your Windows user instead...
if exist .venv rmdir /s /q .venv >nul 2>&1
set "RUN=%PY%"
set "USERFLAG=--user"

REM ---- 3. Install / update the packages, then check them
:install
%RUN% -m pip install -q --disable-pip-version-check %USERFLAG% -r requirements.txt
%RUN% -c "import flask, flask_login, flask_sqlalchemy, sqlalchemy, openpyxl, waitress" >nul 2>&1 || goto noinstall

REM ---- 4. Start
if not exist .secret_key %RUN% -c "import secrets; open('.secret_key','w').write(secrets.token_hex(32))"
set /p SECRET_KEY=<.secret_key
REM The window below lists the address colleagues on the office network should open.
REM If they cannot reach it, run allow_network_windows.bat once (as administrator) or ask IT to allow port 5000.
start "" http://localhost:5000
%RUN% app.py
pause
exit /b

:nopython
echo Python was not found on this PC.
echo Install Python 3.10 or newer from python.org (or your company's Software Center / Company Portal),
echo tick "Add python.exe to PATH" during setup, then run this file again.
pause
exit /b 1

:oldpython
echo This PC has an old Python version. AWS Project needs Python 3.10 or newer.
%PY% --version
pause
exit /b 1

:noinstall
echo.
echo The packages could not be installed (see the messages above).
echo - If your office uses a web proxy, ask IT for its address and run:
echo     %PY% -m pip install --user --proxy http://PROXY-ADDRESS:PORT -r requirements.txt
echo   then run this file again.
echo - If pip itself is blocked, send these messages to IT.
pause
exit /b 1
