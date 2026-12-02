"""Every HTML page renders from templates/ without errors."""
import os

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


@pytest.mark.parametrize('path', ['/', '/setup', '/login', '/setup-password', '/auth-robinhood',
                                  '/select-strategy', '/settings', '/journal', '/performance'])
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
        refs |= set(re.findall(r"filename='([^']+)'", open(os.path.join(TEMPLATES, name)).read()))
    assert refs
    for ref in refs:
        r = c.get('/static/' + ref)
        assert r.status_code == 200, ref
        r.close()


@pytest.mark.parametrize('path', ['/login', '/setup', '/setup-password', '/auth-robinhood', '/select-strategy',
                                  '/settings', '/journal', '/performance', '/?skip_strategy=1'])
def test_every_page_loads_the_shared_theme_first(load_app, path):
    m, c, _ = load_app()
    html = c.get(path, follow_redirects=True).get_data(as_text=True)
    theme = html.index('css/theme.css')
    page_css = [i for i in (html.find('css/', theme + 1),) if i != -1]
    assert page_css and page_css[0] > theme      # page stylesheet comes after the theme


def test_page_stylesheets_do_not_redefine_theme_tokens():
    css_dir = os.path.join(os.path.dirname(TEMPLATES), 'static', 'css')
    for name in os.listdir(css_dir):
        if name != 'theme.css':
            assert ':root' not in open(os.path.join(css_dir, name)).read(), name
