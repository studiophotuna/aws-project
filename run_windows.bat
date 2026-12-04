@echo off
REM One-click local start for Windows. First run creates a virtual environment.
cd /d "%~dp0"
if not exist .venv (
  echo Setting up for first run...
  py -3 -m venv .venv || python -m venv .venv
  call .venv\Scripts\activate.bat
  pip install -r requirements.txt
) else (
  call .venv\Scripts\activate.bat
  pip install -q -r requirements.txt
)
if not exist .secret_key python -c "import secrets; open('.secret_key','w').write(secrets.token_hex(32))"
set /p SECRET_KEY=<.secret_key
REM The window below lists the address colleagues on the office network should open.
REM If they cannot reach it, run allow_network_windows.bat once (as administrator) or ask IT to allow port 5000.
start "" http://localhost:5000
python app.py
pause
