"""The edit hooks in .claude/hooks: which edits they refuse, and that a failure never blocks work."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
HOOKS = ROOT / '.claude' / 'hooks'


def run(script, payload):
    text = payload if isinstance(payload, str) else json.dumps(payload)
    env = {**os.environ, 'CLAUDE_PROJECT_DIR': str(ROOT)}
    done = subprocess.run([sys.executable, HOOKS / script], input=text, capture_output=True, text=True, env=env)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)['hookSpecificOutput'] if done.stdout else None


def edit(name):
    return {'tool_input': {'file_path': str(ROOT / name)}}


@pytest.mark.parametrize('name', ['.env', '.bot_secrets.json', 'bot_data.sqlite3', 'package-lock.json'])
def test_private_and_generated_files_are_refused(name):
    answer = run('pre_edit.py', edit(name))
    assert answer['permissionDecision'] == 'deny' and name in answer['permissionDecisionReason']


@pytest.mark.parametrize('name', ['.env.example', 'tradingbot/bot.py', 'bot_settings.json', '../elsewhere/.env'])
def test_other_edits_go_through(name):
    assert run('pre_edit.py', edit(name)) is None


def test_reminders_follow_the_file():
    assert 'tests/test_swing.py' in run('post_edit.py', edit('tradingbot/strategy.py'))['additionalContext']
    assert run('post_edit.py', edit('README.md')) is None


@pytest.mark.parametrize('script', ['pre_edit.py', 'post_edit.py'])
@pytest.mark.parametrize('payload', ['not json', '{}', '{"tool_input": null}'])
def test_a_broken_event_never_blocks(script, payload):
    assert run(script, payload) is None


def test_settings_point_at_the_hooks():
    settings = json.loads((ROOT / '.claude' / 'settings.json').read_text(encoding='utf-8'))
    for event in settings['hooks'].values():
        for hook in event[0]['hooks']:
            assert (HOOKS / Path(hook['args'][0]).name).exists()
