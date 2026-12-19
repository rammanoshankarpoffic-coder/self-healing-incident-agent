#!/usr/bin/env sh
# One-command run for Linux / macOS.
#   ./run.sh path/to/incident_bundle        (or:  INCIDENT_PATH=... ./run.sh)
# Optional env: OUTPUT_DIR (default output), AGENT_ENTRY (default src.agent), SKIP_INSTALL=1
set -eu

# Resolve the incident path relative to where the user is standing, BEFORE changing directory.
if [ -n "${1:-}" ]; then INCIDENT_PATH="$1"; fi
if [ -f "$(dirname "$0")/.env" ]; then
  # load simple KEY=VALUE lines, but never let .env override an explicit argument
  _arg="${INCIDENT_PATH:-}"
  set -a; . "$(dirname "$0")/.env"; set +a
  if [ -n "$_arg" ]; then INCIDENT_PATH="$_arg"; fi
fi
if [ -z "${INCIDENT_PATH:-}" ]; then
  echo "Usage: ./run.sh path/to/incident_bundle   (or set INCIDENT_PATH)" >&2
  exit 1
fi
if [ ! -e "$INCIDENT_PATH" ]; then
  echo "Incident path not found: $INCIDENT_PATH" >&2
  exit 1
fi
INCIDENT_PATH="$(cd "$(dirname "$INCIDENT_PATH")" && pwd)/$(basename "$INCIDENT_PATH")"

cd "$(dirname "$0")"
OUTPUT_DIR="${OUTPUT_DIR:-output}"
AGENT_ENTRY="${AGENT_ENTRY:-src.agent}"

if [ "${SKIP_INSTALL:-0}" != "1" ]; then
  PY="$(command -v python3 || command -v python || true)"
  if [ -z "$PY" ]; then echo "Python 3.10+ was not found." >&2; exit 1; fi
  [ -d .venv ] || "$PY" -m venv .venv
  . .venv/bin/activate
  python -m pip install -q -r requirements.txt
fi

python -m "$AGENT_ENTRY" --incident "$INCIDENT_PATH" --out "$OUTPUT_DIR"
echo
echo "Done. Outputs are in: $OUTPUT_DIR  (open report.html inside the incident folder)"
