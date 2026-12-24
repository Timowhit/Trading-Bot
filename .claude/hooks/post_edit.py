"""PostToolUse hook: reports unformatted Python and adds cross-system reminders. Feedback only."""

import json
import os
import subprocess
import sys

try:
    from rules import edit_reminders, project_path

    root = os.environ.get('CLAUDE_PROJECT_DIR') or os.getcwd()
    file = project_path(root, (json.load(sys.stdin).get('tool_input') or {}).get('file_path'))
    notes = edit_reminders(file) if file else []
    if file and file.endswith('.py'):
        try:
            check = subprocess.run(['ruff', 'format', '--check', file], cwd=root, capture_output=True, timeout=10)
            if check.returncode == 1:
                notes.insert(0, f'{file} is not formatted; run: ruff format {file}')
        except (OSError, subprocess.TimeoutExpired):
            pass  # ruff isn't installed here; CI checks formatting
    if notes:
        output = {'hookEventName': 'PostToolUse', 'additionalContext': '\n'.join(notes)}
        print(json.dumps({'hookSpecificOutput': output}))
except Exception:
    pass  # feedback only: never affects the edit
