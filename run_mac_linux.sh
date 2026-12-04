#!/usr/bin/env bash
# One-click local start for macOS / Linux. First run creates a virtual environment.
set -e
cd "$(dirname "$0")"
if [ ! -d .venv ]; then
  echo "Setting up for first run..."
  python3 -m venv .venv
  .venv/bin/pip install -r requirements.txt
else
  .venv/bin/pip install -q -r requirements.txt
fi
[ -f .secret_key ] || .venv/bin/python -c "import secrets; open('.secret_key','w').write(secrets.token_hex(32))"
export SECRET_KEY="$(cat .secret_key)"
echo "Starting AWS Project (Ctrl+C to stop). The addresses colleagues can open are listed below."
exec .venv/bin/python app.py
