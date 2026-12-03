@echo off
rem Everything a change must pass before it is done (CI runs the same steps).
rem Setup once: pip install -r requirements-dev.txt ^&^& npm install
cd /d "%~dp0.."
ruff check . || exit /b 1
ruff format --check . || exit /b 1
call npx --no-install eslint . || exit /b 1
call npx --no-install prettier --check . || exit /b 1
python -m pytest -q || exit /b 1
echo All checks passed.
