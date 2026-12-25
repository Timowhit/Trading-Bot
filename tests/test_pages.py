"""Every HTML page renders from templates/ without errors."""

import os
import re

import jinja2
import pytest
from test_app_security import load_app  # noqa: F401  (pytest fixture)

TEMPLATES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'templates')


def test_every_template_compiles():
    env = jinja2.Environment(loader=jinja2.FileSystemLoader(TEMPLATES))
    names = [n for n in os.listdir(TEMPLATES) if n.endswith('.html')]
    assert len(names) >= 10
    for name in names:
        env.get_template(name)


@pytest.mark.parametrize(
    'path',
    [
        '/',
        '/setup',
        '/login',
        '/setup-password',
        '/auth-robinhood',
        '/select-strategy',
        '/settings',
        '/backtests',
        '/journal',
        '/symbol/QQQ',
        '/performance',
        '/activity',
    ],
)
def test_page_renders(load_app, path):
    m, c, _ = load_app()
    r = c.get(path, follow_redirects=True)
    assert r.status_code == 200
    assert b'</html>' in r.data.lower()


def test_cloud_locked_page_renders(load_app):
    m, c, _ = load_app(cloud=True)
    r = c.get('/')
    assert r.status_code == 503
    assert b'DASHBOARD_PASSWORD' in r.data


def test_static_files_referenced_by_templates_are_served(load_app):
    import re

    m, c, _ = load_app()
    refs = set()
    for name in os.listdir(TEMPLATES):
        with open(os.path.join(TEMPLATES, name)) as f:
            refs |= set(re.findall(r"asset\('([^']+)'\)", f.read()))
    assert refs
    for ref in refs:
        r = c.get('/static/' + ref)
        assert r.status_code == 200, ref
        r.close()


@pytest.mark.parametrize(
    'path',
    [
        '/login',
        '/setup',
        '/setup-password',
        '/auth-robinhood',
        '/select-strategy',
        '/settings',
        '/backtests',
        '/journal',
        '/symbol/QQQ',
        '/performance',
        '/activity',
        '/?skip_strategy=1',
    ],
)
def test_every_page_loads_the_shared_theme_first(load_app, path):
    m, c, _ = load_app()
    html = c.get(path, follow_redirects=True).get_data(as_text=True)
    theme = html.index('css/theme.css')
    page_css = [i for i in (html.find('css/', theme + 1),) if i != -1]
    assert page_css and page_css[0] > theme  # page stylesheet comes after the theme


def test_page_stylesheets_do_not_redefine_theme_tokens():
    css_dir = os.path.join(os.path.dirname(TEMPLATES), 'static', 'css')
    for name in os.listdir(css_dir):
        if name != 'theme.css':
            with open(os.path.join(css_dir, name)) as f:
                assert ':root' not in f.read(), name


PAGES = [
    '/backtests',
    '/login',
    '/setup',
    '/setup-password',
    '/auth-robinhood',
    '/select-strategy',
    '/settings',
    '/journal',
    '/symbol/QQQ',
    '/performance',
    '/activity',
    '/?skip_strategy=1',
]
INLINE_HANDLER = re.compile(r'\son[a-z]+\s*=', re.I)


@pytest.mark.parametrize('path', PAGES)
def test_pages_have_no_inline_script_or_style_and_send_csp(load_app, path):
    """The Content-Security-Policy blocks inline code, so none may be left in a page."""
    m, c, _ = load_app()
    r = c.get(path, follow_redirects=True)
    html = r.get_data(as_text=True)
    assert not INLINE_HANDLER.search(html), INLINE_HANDLER.search(html).group(0)
    # HTML tag and attribute names are case-insensitive, so the checks are too (<SCRIPT>, STYLE=)
    assert not re.search(r'\sstyle\s*=', html, re.I), 'inline style attribute'
    assert not re.search(r'<style\b', html, re.I), 'inline <style> block'
    assert not re.search(r'<script\b(?![^>]*\ssrc\s*=)[^>]*>', html, re.I), 'inline <script> block'
    csp = r.headers['Content-Security-Policy']
    assert "script-src 'self'" in csp and "style-src 'self'" in csp and "frame-ancestors 'none'" in csp
    assert r.headers['X-Content-Type-Options'] == 'nosniff'


def test_cloud_locked_page_also_sends_csp(load_app):
    m, c, _ = load_app(cloud=True)
    r = c.get('/')
    assert r.status_code == 503 and "script-src 'self'" in r.headers['Content-Security-Policy']


def test_page_scripts_do_not_build_inline_handlers_or_styles():
    js_dir = os.path.join(os.path.dirname(TEMPLATES), 'static', 'js')
    for name in os.listdir(js_dir):
        with open(os.path.join(js_dir, name)) as f:
            source = f.read()
        assert 'style="' not in source, name
        assert not re.search(r'\son(click|change|submit|input|load)=', source), name
        assert '.style.cssText' not in source, name


def test_every_data_action_names_a_function_in_the_page_script(load_app):
    """data-click/submit/change must point at a top-level function of that page's script."""
    m, c, _ = load_app()
    static = os.path.join(os.path.dirname(TEMPLATES), 'static')
    for path in PAGES:
        html = c.get(path, follow_redirects=True).get_data(as_text=True)
        scripts = re.findall(r'<script src="/static/(js/[^"?]+)', html)
        source = ''
        for script in scripts:
            with open(os.path.join(static, script)) as f:
                source += f.read()
        for name in re.findall(r'data-(?:click|submit|change)="(\w+)"', html):
            assert re.search(rf'^(async )?function {name}\(', source, re.M), (path, name)


APP_PAGES = {
    '/?skip_strategy=1': 'Dashboard',
    '/select-strategy': 'Strategy',
    '/backtests': 'Backtests',
    '/journal': 'Journal',
    '/performance': 'Performance',
    '/activity': 'Activity',
    '/settings': 'Settings',
}


@pytest.mark.parametrize('path,current', APP_PAGES.items())
def test_app_pages_share_the_site_header(load_app, monkeypatch, path, current):
    m, c, _ = load_app()
    monkeypatch.setenv('ROBINHOOD_USERNAME', 'me')  # without credentials these pages redirect to /setup
    monkeypatch.setenv('ROBINHOOD_PASSWORD', 'pw')
    html = c.get(path).get_data(as_text=True)
    assert 'class="site-header"' in html and 'class="skip-link"' in html and 'class="site-footer"' in html
    assert re.search(rf'aria-current="page">{current}</a>', html)
    assert len(re.findall(r'aria-current="page"', html)) == 1
    assert 'id="modeBadge"' in html and '<main id="main-content">' in html


@pytest.mark.parametrize('path', ['/login', '/setup', '/setup-password', '/auth-robinhood'])
def test_sign_in_pages_have_no_site_nav(load_app, path):
    m, c, _ = load_app()
    html = c.get(path).get_data(as_text=True)
    assert 'site-header' not in html


def test_assets_are_cache_busted_with_a_content_hash(load_app, monkeypatch):
    m, c, _ = load_app()
    monkeypatch.setenv('ROBINHOOD_USERNAME', 'me')
    monkeypatch.setenv('ROBINHOOD_PASSWORD', 'pw')
    html = c.get('/settings').get_data(as_text=True)
    urls = re.findall(r'(?:href|src)="(/static/[^"]+)"', html)
    assert urls and all(re.search(r'\?v=[0-9a-f]{10}$', u) for u in urls), urls


def test_every_form_control_has_a_label(load_app, monkeypatch):
    m, c, _ = load_app()
    monkeypatch.setenv('ROBINHOOD_USERNAME', 'me')
    monkeypatch.setenv('ROBINHOOD_PASSWORD', 'pw')
    for path in PAGES:
        html = c.get(path, follow_redirects=True).get_data(as_text=True)
        labelled = set(re.findall(r'<label\b[^>]*\bfor="([^"]+)"', html))
        for tag in re.findall(r'<(?:input|select|textarea)\b[^>]*>', html):
            if 'type="hidden"' in tag or 'type="radio"' in tag or 'type="checkbox"' in tag:
                continue
            control_id = re.search(r'\bid="([^"]+)"', tag)
            assert 'aria-label=' in tag or (control_id and control_id.group(1) in labelled), (path, tag)


def signed_in_dashboard(load_app, monkeypatch, mode='PAPER'):
    m, c, _ = load_app()
    monkeypatch.setenv('ROBINHOOD_USERNAME', 'me')
    monkeypatch.setenv('ROBINHOOD_PASSWORD', 'pw')
    m.SETTINGS.update(trading_mode=mode.lower())
    return c.get('/?skip_strategy=1').get_data(as_text=True)


@pytest.mark.parametrize(
    'mode,badge,sentence',
    [
        ('PAPER', 'Paper', 'The bot trades paper money. No orders reach Robinhood.'),
        ('LIVE', 'Real account', 'The bot trades your real Robinhood account.'),
    ],
)
def test_dashboard_says_which_money_is_traded_without_javascript(load_app, monkeypatch, mode, badge, sentence):
    """data-mode also picks the page accent in theme.css, so paper and real never look the same."""
    html = signed_in_dashboard(load_app, monkeypatch, mode)
    assert f'<html lang="en" data-mode="{mode}">' in html
    assert re.search(rf'id="modeBadge"[^>]*>{badge}</span>', html)
    assert sentence in html


def test_every_element_the_dashboard_script_uses_exists(load_app, monkeypatch):
    """A renamed or removed id would stop every update after it, leaving old numbers on screen."""
    html = signed_in_dashboard(load_app, monkeypatch)
    with open(os.path.join(os.path.dirname(TEMPLATES), 'static', 'js', 'dashboard.js')) as f:
        ids = set(re.findall(r"getElementById\('(\w+)'\)", f.read()))
    assert len(ids) > 15
    assert not [i for i in ids if f'id="{i}"' not in html]


def test_starting_the_real_account_asks_first():
    """The page's data-mode decides, not the badge's wording, which a redesign can change."""
    with open(os.path.join(os.path.dirname(TEMPLATES), 'static', 'js', 'dashboard.js')) as f:
        start = f.read().split('async function startBot()')[1].split('fetch(')[0]
    assert "documentElement.dataset.mode === 'LIVE'" in start and 'confirm(' in start


def test_chart_helpers_load_before_the_scripts_that_use_them(load_app, monkeypatch):
    m, c, _ = load_app()
    for html, script in (
        (signed_in_dashboard(load_app, monkeypatch), 'js/dashboard.js'),
        (c.get('/performance').get_data(as_text=True), 'js/performance.js'),
        (c.get('/symbol/QQQ').get_data(as_text=True), 'js/symbol.js'),
    ):
        assert 0 < html.index('js/charts.js') < html.index(script)
