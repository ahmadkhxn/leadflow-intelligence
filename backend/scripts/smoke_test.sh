#!/usr/bin/env bash
# Quick local start: PostgreSQL and Redis must already be running.
set -euo pipefail
cd "$(dirname "$0")/.."

echo "== health =="
curl -fsS http://127.0.0.1:8000/health/live && echo
curl -fsS http://127.0.0.1:8000/health/ready && echo
