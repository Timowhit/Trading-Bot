"""Nothing private is tracked by git, and the guidance files point at things that exist."""

import json
import re
import subprocess
from pathlib import Path

import pytest

from tradingbot.secret_store import SECRET_KEYS

ROOT = Path(__file__).resolve().parent.parent
PRIVATE = re.compile(
    r'(^|/)(\.env(\.(?!example$)[^/]*)?|\.bot_secrets\.json.*|settings\.local\.json)$'
    r'|\.(sqlite3?|db|pickle|pem|key|log)(-\w+)?$'
)
GUIDES = [ROOT / 'CLAUDE.md', *sorted((ROOT / 'docs').rglob('*.md')), *sorted((ROOT / '.claude').rglob('*.md'))]


def tracked():
    try:
        out = subprocess.run(['git', 'ls-files', '-z'], cwd=ROOT, capture_output=True, check=True, text=True).stdout
    except (OSError, subprocess.CalledProcessError):
        pytest.skip('not a git checkout')
    return [name for name in out.split('\0') if name]


@pytest.mark.parametrize(
    'name,private',
    [
        ('.env', True),
        ('.env.local', True),
        ('.env.example', False),
        ('data/.bot_secrets.json', True),
        ('bot_data.sqlite3-wal', True),
        ('robinhood.pickle', True),
        ('tradingbot/secret_store.py', False),
    ],
)
def test_private_file_pattern(name, private):
    assert bool(PRIVATE.search(name)) is private


def test_no_private_files_are_tracked():
    assert not [name for name in tracked() if PRIVATE.search(name)]


def test_tracked_settings_hold_no_secrets_or_halt():
    settings = json.loads((ROOT / 'bot_settings.json').read_text(encoding='utf-8'))
    assert not set(settings) & {*SECRET_KEYS, 'trading_halted', 'pdt_state'}


def test_file_names_do_not_differ_only_by_case():
    """Windows cannot check out Claude.md and CLAUDE.md side by side."""
    names = [name.lower() for name in set(tracked())]  # git lists a conflicted file three times
    assert len(names) == len(set(names))


@pytest.mark.parametrize('guide', GUIDES, ids=lambda p: str(p.relative_to(ROOT)))
def test_guides_link_to_files_that_exist(guide):
    text = guide.read_text(encoding='utf-8')
    for target in re.findall(r'\]\((?!https?:|#|mailto:)([^)#\s]+)', text):
        assert (guide.parent / target).exists(), target
    for name in re.findall(r'`((?:tests|tradingbot|scripts|static|templates|docs)/[\w./-]+\.\w+)`', text):
        assert (ROOT / name).exists(), name


def test_every_skill_has_a_name_and_a_trigger():
    skills = sorted((ROOT / '.claude' / 'skills').glob('*/SKILL.md'))
    assert skills
    contract = (ROOT / 'CLAUDE.md').read_text(encoding='utf-8')
    for skill in skills:
        text = skill.read_text(encoding='utf-8')
        assert text.startswith(f'---\nname: {skill.parent.name}\n'), skill
        assert re.search(r'^description: Use (when|during|for) ', text, re.M), skill
        assert f'`/{skill.parent.name}`' in contract, skill
