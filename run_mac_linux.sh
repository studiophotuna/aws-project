#!/usr/bin/env bash
# One-click local start for macOS / Linux. First run creates a virtual environment.
set -e
cd "$(dirname "$0")"
if [ ! -d .venv ]; then
  echo "Setting up for first run..."
  python3 -m venv .venv
  .venv/bin/pip install -r requirements.txt
fi
[ -f .secret_key ] || .venv/bin/python -c "import secrets; open('.secret_key','w').write(secrets.token_hex(32))"
export SECRET_KEY="$(cat .secret_key)"
echo "AWS Project running at http://localhost:5000  (Ctrl+C to stop)"
exec .venv/bin/python app.py
