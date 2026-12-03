#!/usr/bin/env bash
# Everything a change must pass before it's done (CI runs the same steps):
# Python lint + format (ruff), CSS/JS lint + format (ESLint, Prettier), then the tests.
# Setup once: pip install -r requirements-dev.txt && npm install
set -euo pipefail
cd "$(dirname "$0")/.."

ruff check .
ruff format --check .
npx --no-install eslint .
npx --no-install prettier --check .
python -m pytest -q
