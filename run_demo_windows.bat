@echo off
REM Starts AWS Project with DUMMY data in a separate demo database (instance\demo.db).
REM Your real data (instance\aws_project.db) is not touched.
REM To start the demo again from scratch, delete instance\demo.db.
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
set DATABASE_URL=sqlite:///demo.db
set ADMIN_PASSWORD=demo1234
set PORT=5001
python seed_demo.py
echo.
echo DEMO running at http://localhost:5001  (close this window to stop)
echo Log in as admin, sara, jane, raj, mei or carlo - password demo1234
start "" http://localhost:5001
python app.py
pause
