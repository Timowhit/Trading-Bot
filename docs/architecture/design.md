# Page design

How the dashboard looks and why. Tokens live in `static/css/theme.css`; a page's own CSS file holds only its layout.

## Rules

- **The accent means which money is traded:** blue for paper, amber for the real account. It follows
  `<html data-mode="PAPER|LIVE">`, set by `templates/base.html` from `trading_mode` and kept current on the
  dashboard by `updateMode()`. Never use a blue or amber accent to mean anything else.
- **Look:** cool slate ground, flat panels, no gradients, glows, blur or drop shadows. One family, Archivo
  (`static/fonts/`, self-hosted because the Content-Security-Policy blocks font hosts), expanded for titles and
  headline figures. Sentence case; no all-caps labels, no emoji in page text.
- **Old numbers never look current.** When status or account data can't be refreshed, the dashboard says so
  (`showNotice()` in `static/js/dashboard.js`). An amount that was never loaded shows as a dash, not $0.00.

## Four sections

Home, Strategy, Results and Settings, so all of them fit on a phone. A section with several pages shows them as sub-tabs
(`sections` in `templates/_site_header.html`). The addresses did not change when seven tabs became four (2026-12-26).

- **Simple first, everything still there.** A page opens on what most visits need. The rest sits in a
  `<details class="card fold">` whose title and one line about its contents always show. The trading account, the stocks and
  the three main safety limits are never folded, and the kill switch stays at the top of Home.
- **A link can open a folded section:** `/settings#alerts` (`openLinkedSection()` in `static/js/site.js`).
- **A chart in a folded section** must be drawn again on its `toggle` event, because it has no width while closed.
- **Suggested next steps** on Home come from `tradingbot/next_steps.py`: at most three, each only a link to the page where the
  owner decides. A strategy suggestion always gives buy and hold beside it.
- **Settings saves from a bar that stays in view,** with the answer next to the button.

## Home order

Bot state and controls, then the account being traded, then suggested next steps, then what the bot will do next (the watchlist, with each
price between its buy and sell triggers), then what it did. In LIVE mode the Robinhood account takes the first,
wide position and the equity chart moves into it.

`#automationText` in the market line says whether the bot keeps itself running, and why it is not trading if something is wrong (`updateAutomation()`). It hides itself when empty.

## Strategy test results

- **One term, "unseen prices",** for the days that judge a pick. The summary card says what it means and links to `#unseen`,
  which shows the moving window, this run's own dates and the return on both kinds of prices.
- **Quarter by quarter** is a table whose bars share one scale and a zero line, so a column reads as one approach over time.
  Every bar has its figure beside it. An intraday strategy can't be tested, so its column is left out.

## Shared pieces

- `static/js/charts.js`: `drawEquity()`, `drawSeries()` (several lines with a legend, a crosshair and optional buy and sell marks), `emptyChart()`, `chartBox()`, `el()`. Load it before the page script.
- `symbolLink()` in `static/js/site.js` links a stock's name to its page.
- At 760px and below, dashboard table rows become labelled blocks. Each cell needs a `data-label`.
- A `.table-wrap` that can scroll needs `role="region"`, an `aria-label` and `tabindex="0"`.

## Tests

`tests/test_pages.py`: the mode is stated without JavaScript, every id the dashboard script uses exists, and chart
helpers load first. There is no browser test in CI, so check layout, contrast (axe-core, both themes) and the
failure notices by hand when changing them.
