# Web app and security

## Access

| Mode | Without a dashboard password | With one |
|---|---|---|
| Local | Open, but only on this computer (`HOST` is `127.0.0.1`) | Login required |
| Cloud (`PORT` is set) | Locked: every page answers 503 | Login required |

- `@require_auth` guards a route. `tests/test_route_access.py` calls every route signed out and fails unless it refuses or is on the reviewed public list.
- First-run routes (`/setup`, `/setup-password` and their APIs) have their own rules: open locally until credentials or a password exist, closed in the cloud.
- Five failed logins from one address block it for 15 minutes. The count is in memory, so a restart clears it.
- State-changing requests must come from this site: `same_origin()` checks Origin or Referer. Session cookies are HttpOnly and SameSite=Lax, and Secure in the cloud.
- The password hash is salted. Settings responses never include secrets or bot-managed state.

## Browser policy

- The Content-Security-Policy allows only this site's own scripts and styles. Inline scripts, handlers and styles do not run.
- `static/js/actions.js` wires `data-click`, `data-submit` and `data-change` to top-level functions in the page's script. List them in that script's `/* exported */` comment.
- Escape values placed in `innerHTML` with `escapeHtml()`. The CSV export neutralizes cells that start like a formula.
- The service worker caches pages for offline use and skips `/api/`. Change `CACHE_NAME` in `tradingbot/web/pwa.py` when cached content changes meaning.

## Pages and look

- App pages extend `templates/base.html` and set `{% block nav %}` to get the header; add a new page to `sections` in `templates/_site_header.html`.
- Shared tokens and components are in `static/css/theme.css`; a page's own file holds only what is specific to it and never redefines a token.
- Status is a dot plus a word, so color is never the only cue. Text keeps 4.5:1 contrast in both themes.
- `asset()` adds a content hash, so a new page never pairs with an old script.

## Errors

Log the detail on the server and answer with a plain sentence. An exception's text can hold paths, account data or tokens.

## Check by hand after a UI change

- [ ] Each changed page in light and dark, at about 390 px and at desktop width
- [ ] Keyboard only: visible focus, sensible order, every control reachable
- [ ] No errors in the browser console (CSP errors show there)
- [ ] Empty, loading, error and halted states
- [ ] The mode badge is visible and correct

## Tests

`tests/test_app_security.py`, `tests/test_route_access.py`, `tests/test_pages.py`, `tests/test_security_helpers.py`, `tests/test_robinhood_login_flow.py`.
