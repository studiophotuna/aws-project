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
)
if not exist .secret_key python -c "import secrets; open('.secret_key','w').write(secrets.token_hex(32))"
set /p SECRET_KEY=<.secret_key
echo.
echo AWS Project running at http://localhost:5000  (close this window to stop)
start "" http://localhost:5000
python app.py
pause
