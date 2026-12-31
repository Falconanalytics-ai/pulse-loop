#!/usr/bin/env bash
# Start the Slack bot:  bash start.sh practice    or    bash start.sh people.xlsx
set -e
cd "$(dirname "$0")"
python=$(command -v python3.13 || command -v python3.12 || command -v python3) || { echo "Please install Python 3.12 or newer from python.org, then run this again."; exit 1; }
"$python" -c 'import sys; sys.exit(sys.version_info < (3, 12))' || { echo "Please install Python 3.12 or newer from python.org, then run this again."; exit 1; }
[ -d .venv ] || { echo "Setting up. This takes a minute, once."; "$python" -m venv .venv; }
.venv/bin/python -m pip install -q --disable-pip-version-check -r requirements.txt
exec .venv/bin/python -m pulse.bot "${@:-practice}"
