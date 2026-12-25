"""PreToolUse hook: refuses edits to private and generated files. Never blocks on its own failure."""

import json
import os
import sys

try:
    from rules import edit_refusal, project_path

    tool_input = json.load(sys.stdin).get('tool_input') or {}
    file = project_path(os.environ.get('CLAUDE_PROJECT_DIR') or os.getcwd(), tool_input.get('file_path'))
    reason = file and edit_refusal(file)
    if reason:
        decision = {
            'hookEventName': 'PreToolUse',
            'permissionDecision': 'deny',
            'permissionDecisionReason': reason,
        }
        print(json.dumps({'hookSpecificOutput': decision}))
except Exception:
    pass  # a broken hook must not stop work; CI still checks
