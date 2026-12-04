#!/usr/bin/env bash
# Starts AWS Project with DUMMY data in a separate demo database (instance/demo.db).
# Your real data (instance/aws_project.db) is not touched.
# To start the demo again from scratch, delete instance/demo.db.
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
export SECRET_KEY="$(cat .secret_key)" DATABASE_URL="sqlite:///demo.db" ADMIN_PASSWORD="demo1234" PORT=5001
.venv/bin/python seed_demo.py
echo "DEMO running at http://localhost:5001  (Ctrl+C to stop)"
echo "Log in as admin, sara, jane, raj, mei or carlo - password demo1234"
(sleep 2; command -v open >/dev/null && open http://localhost:5001 || xdg-open http://localhost:5001 >/dev/null 2>&1 || true) &
exec .venv/bin/python app.py
