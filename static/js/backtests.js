/* global drawSeries */
/* exported runNow, applyRun, savePreferences */
// Chart helpers come from static/js/charts.js.
// Functions above are called from data-click/data-submit in the page (static/js/actions.js).

const POLL_MS = 2000;
const SERIES = [
    ['tested', 'Tested approach'],
    ['current', 'Your strategy'],
    ['buy_and_hold', 'Buy and hold']
];
// [series, column title, field of a quarter]
const QUARTER_COLUMNS = [
    ['tested', 'Tested approach', 'return'],
    ['current', 'Your strategy', 'current_return'],
    ['buy_and_hold', 'Buy and hold', 'buy_and_hold_return']
];
const VERDICTS = {
    switch: 'A better strategy was found',
    keep: 'No change recommended',
    insufficient_data: 'Not enough price history'
};

const SETTING_LABELS = {
    timeframe: ['Trading style', String],
    strategy: ['Strategy', String],
    stop_loss_pct: ['Stop-loss', (v) => (v ? pct(v, 0) : 'off')],
    max_cash_per_stock: ['Share of cash per buy', (v) => pct(v, 0)],
    swing_sma_days: ['Average over (days)', String],
    swing_buffer: ['Buffer', (v) => pct(v)],
    rsi_period: ['RSI period (days)', String],
    rsi_buy_below: ['RSI buy below', String],
    rsi_sell_above: ['RSI sell above', String],
    bb_period: ['Band period (days)', String],
    bb_std: ['Band width (deviations)', String],
    cross_fast: ['Fast average (days)', String],
    cross_slow: ['Slow average (days)', String],
    macd_fast: ['MACD fast (days)', String],
    macd_slow: ['MACD slow (days)', String],
    macd_signal: ['MACD signal (days)', String],
    trend_slow: ['Slow average (days)', String],
    trend_buffer: ['Sell below the average by', (v) => pct(v, 0)],
    trend_rebound: ['Buy back after a rebound of', (v) => (v ? pct(v, 0) : 'off')],
    core_pct: ['Core always held', (v) => pct(v, 0)],
    mid_term_days: ['Compare with the price (days ago)', String],
    mid_term_buffer: ['Sell below that price by', (v) => pct(v, 0)],
    long_term_days: ['Compare with the price (days ago)', String],
    long_term_buffer: ['Sell below that price by', (v) => pct(v, 0)]
};

const $ = (id) => document.getElementById(id);
const dollars = (v) => `$${v.toFixed(2)}`;
const pct = (v, digits = 1) => (v == null ? '–' : `${(v * 100).toFixed(digits)}%`);

let page = null;
let pollTimer;
let formFilled = false;

/** A table row of plain text cells. */
function row(cells) {
    const tr = document.createElement('tr');
    for (const text of cells) {
        const td = document.createElement('td');
        td.textContent = text;
        tr.appendChild(td);
    }
    return tr;
}

function emptyRow(columns, text) {
    const tr = row([text]);
    tr.firstChild.colSpan = columns;
    tr.firstChild.className = 'empty';
    return tr;
}

function outcomeRow(name, part) {
    if (!part.stats) {
        return row([name, 'Uses prices seconds apart, so daily prices can’t test it', '–', '–', '–', '–', '–', '–']);
    }
    const o = part.outcomes;
    return row([
        name,
        pct(part.stats.annual_return),
        pct(part.stats.total_return),
        pct(part.stats.max_drawdown),
        part.stats.ratio == null ? '–' : part.stats.ratio.toFixed(2),
        pct(o.middle),
        `${pct(o.low)} / ${pct(o.high)}`,
        pct(o.chance_of_loss, 0)
    ]);
}

function drawGrowth(points) {
    drawSeries($('growthChart'), points, SERIES, dollars, $('legend'), $('readout'));
}

function figureRow(label, value) {
    const line = document.createElement('div');
    const name = document.createElement('dt');
    const figure = document.createElement('dd');
    name.textContent = label;
    figure.textContent = value;
    line.append(name, figure);
    return line;
}

/** '2026-07-01', '2026-09-29' -> 'Jul 1 – Sep 29, 2026' */
function dateRange(start, end) {
    const text = (day, options) =>
        new Date(`${day}T00:00:00Z`).toLocaleDateString('en-US', {
            timeZone: 'UTC',
            month: 'short',
            day: 'numeric',
            ...options
        });
    const sameYear = start.slice(0, 4) === end.slice(0, 4);
    return `${text(start, sameYear ? {} : { year: 'numeric' })} – ${text(end, { year: 'numeric' })}`;
}

/** What "unseen" means, with this run's own dates and numbers. */
function showUnseenPrices(run) {
    const last = run.folds.at(-1);
    const [known, unseen] = [run.tested.expected_annual, run.tested.stats.annual_return];
    $('unseenExample').textContent =
        `For example, the strategy for ${dateRange(last.start, last.end)} was picked using only prices from before those dates.`;
    $('unseenFigures').replaceChildren(
        figureRow('Per year on the prices used to pick', pct(known)),
        figureRow('Per year on unseen prices', pct(unseen))
    );
    $('unseenAdvice').textContent =
        (known > unseen
            ? 'The first number is higher because each strategy was picked for doing well on those prices. '
            : 'The first number usually flatters, because each strategy was picked for doing well on those prices. ') +
        'Go by the second. It is the fairer guide, but not a promise.';
}

/** '+1.2%', '-0.4%', and plain '0.0%' for anything that rounds to it. */
function signedPct(value) {
    const text = pct(Math.abs(value));
    if (text === pct(0)) return text;
    return `${value < 0 ? '-' : '+'}${text}`;
}

/** One result: the figure, and a bar left (loss) or right (gain) of a zero line, on a scale all quarters share. */
function resultCell(key, label, value, scale) {
    const cell = document.createElement('td');
    cell.className = `quarter__result series-${key}`;
    cell.setAttribute('role', 'cell');
    const name = document.createElement('span');
    name.className = 'quarter__label';
    name.setAttribute('aria-hidden', 'true'); // the column header already says it
    name.textContent = label;
    const figure = document.createElement('span');
    figure.className = 'quarter__figure';
    figure.textContent = signedPct(value);
    const track = document.createElement('span');
    track.className = 'quarter__track';
    const bar = document.createElement('span');
    bar.className = value < 0 ? 'quarter__bar quarter__bar--loss' : 'quarter__bar';
    bar.style.width = `${(Math.abs(value) / scale) * 50}%`; // half the track is gains, half losses
    track.append(bar);
    cell.append(name, figure, track);
    return cell;
}

function quarterRow(fold, before, columns, scale) {
    const tr = document.createElement('tr');
    tr.setAttribute('role', 'row');
    const head = document.createElement('th');
    head.scope = 'row';
    head.setAttribute('role', 'rowheader');
    const [name, details] = splitSetup(fold.picked);
    const kept = before && before.picked === fold.picked;
    const lines = [
        ['quarter__dates', dateRange(fold.start, fold.end)],
        ['quarter__name', name],
        ['quarter__details', kept ? 'Same as the quarter before' : details]
    ];
    head.append(
        ...lines.map(([className, text]) => {
            const line = document.createElement('span');
            line.className = className;
            line.textContent = text;
            return line;
        })
    );
    tr.append(head, ...columns.map(([key, label, field]) => resultCell(key, label, fold[field], scale)));
    return tr;
}

/** 'RSI oversold / overbought, 14 days, 8% stop-loss' -> its name and its numbers. */
function splitSetup(text) {
    // Names can hold commas, so the ones in the preferences form say where the numbers start
    const names = [...document.querySelectorAll('input[name="strategies"]')].map((box) =>
        box.parentElement.textContent.trim()
    );
    const name = names.find((known) => text.startsWith(`${known}, `));
    return name ? [name, text.slice(name.length + 2)] : [text, ''];
}

function showQuarters(folds) {
    const columns = QUARTER_COLUMNS.filter(([, , field]) => folds[0][field] != null);
    const scale = Math.max(0.01, ...folds.flatMap((f) => columns.map(([, , field]) => Math.abs(f[field]))));
    const count = (test) => `${folds.filter(test).length} of ${folds.length}`;
    $('quarterFacts').replaceChildren(
        figureRow(
            'Quarters that made money',
            count((f) => f.return > 0)
        ),
        figureRow(
            'Quarters ahead of buy and hold',
            count((f) => f.return > f.buy_and_hold_return)
        ),
        figureRow(
            'Times the pick changed',
            String(folds.filter((f, i) => i && f.picked !== folds[i - 1].picked).length)
        )
    );
    $('quarterHead').replaceChildren(
        ...['Quarter and strategy picked', ...columns.map(([, label]) => label)].map((label) => {
            const th = document.createElement('th');
            th.scope = 'col';
            th.setAttribute('role', 'columnheader');
            th.textContent = label;
            return th;
        })
    );
    $('folds').replaceChildren(...folds.map((f, i) => quarterRow(f, folds[i - 1], columns, scale)).reverse());
}

function showResults(run) {
    const complete = Boolean(run && run.tested);
    $('results').hidden = !complete;
    $('yearly').hidden = !complete;
    if (!complete) return;
    $('period').textContent =
        `${dateRange(run.start, run.end)}, ${run.symbols.join(', ')}. ${run.setups_tested} setups tried. ` +
        'Your strategy and buy and hold are measured over the same days.';
    // The three numbers that matter most; the full table is under Full test results
    $('yearlyRows').replaceChildren(
        ...SERIES.map(([key, label]) =>
            figureRow(label, run[key].stats ? pct(run[key].stats.annual_return) : 'Not testable')
        )
    );
    showUnseenPrices(run);
    $('outcomes').replaceChildren(...SERIES.map(([key, label]) => outcomeRow(label, run[key])));
    $('checks').replaceChildren(
        ...run.checks.map((check) => {
            const li = document.createElement('li');
            const result = document.createElement('strong');
            result.className = check.passed ? 'positive' : 'negative';
            result.textContent = check.passed ? 'Passed' : 'Failed';
            li.append(result, check.label);
            return li;
        })
    );
    showQuarters(run.folds);
    drawGrowth(run.chart);
}

/** Only the settings that would really change, so a new stop-loss or position size can't go unnoticed. */
function changeRows(run) {
    return Object.entries(run.recommendation.changes)
        .filter(([key, value]) => run.settings[key] !== value)
        .map(([key, value]) => {
            const [label, format] = SETTING_LABELS[key];
            return row([label, format(run.settings[key]), format(value)]);
        });
}

function showVerdict(data) {
    const run = data.latest;
    const canApply = Boolean(run && run.verdict === 'switch' && data.latest_is_current);
    $('applyButton').hidden = !canApply;
    $('changes').hidden = !canApply;
    $('changeRows').replaceChildren(...(canApply ? changeRows(run) : []));
    if (!run) {
        $('verdictTitle').textContent = 'No test has finished yet';
        $('verdictText').textContent = 'The first one runs by itself once Robinhood is connected.';
        $('verdictNote').textContent = '';
        return;
    }
    $('verdictTitle').textContent = VERDICTS[run.verdict];
    $('verdictText').textContent = run.summary;
    const notes = [`Prices through ${run.tested_through}.`];
    if (!data.latest_is_current) notes.push('Your setup changed since this test; a new one is due.');
    if (data.next_decision && data.next_decision > run.tested_through) {
        notes.push(`The bot next considers a switch on ${data.next_decision}. You can change the strategy any time.`);
    }
    if (run.missing_symbols.length) notes.push(`Left out for lack of prices: ${run.missing_symbols.join(', ')}.`);
    $('verdictNote').textContent = notes.join(' ');
}

function fillForm(data) {
    const prefs = data.preferences;
    $('goal').value = prefs.goal;
    $('risk').value = prefs.risk_tolerance;
    $('confidence').value = +(prefs.confidence * 100).toFixed(2);
    $('decideEvery').value = prefs.decide_every;
    $('horizon').value = prefs.horizon;
    $('limit').value = prefs.max_drawdown_pct == null ? '' : +(prefs.max_drawdown_pct * 100).toFixed(2);
    for (const box of document.querySelectorAll('input[name="strategies"]')) {
        box.checked = prefs.strategies === null || prefs.strategies.includes(box.value);
    }
    $('autoTest').checked = data.auto_backtest;
    $('autoApply').checked = data.auto_apply_backtest;
}

async function refresh() {
    clearTimeout(pollTimer);
    let data;
    try {
        const res = await fetch('/api/backtests');
        if (!res.ok) throw new Error(res.status);
        data = await res.json();
    } catch {
        $('status').textContent = "Couldn't load the tests. Are you still logged in?";
        return;
    }
    const changed = !page || page.latest?.id !== data.latest?.id;
    page = data;
    $('status').textContent = data.status.running
        ? 'Testing strategies now…'
        : data.status.error
          ? `The last test failed. ${data.status.error}`
          : '';
    $('runButton').disabled = data.status.running;
    showVerdict(data);
    if (changed) {
        showResults(data.latest);
        $('history').replaceChildren(
            ...(data.history.length
                ? data.history.map((run) =>
                      row([
                          run.tested_through,
                          VERDICTS[run.verdict],
                          pct(run.annual_return),
                          pct(run.max_drawdown),
                          run.applied ? (run.applied.automatic ? 'Automatically' : 'By you') : ''
                      ])
                  )
                : [emptyRow(5, 'No tests yet.')])
        );
    }
    if (!formFilled) {
        fillForm(data); // once, so polling never overwrites what is being edited
        formFilled = true;
    }
    if (data.status.running) pollTimer = setTimeout(refresh, POLL_MS);
}

async function post(url, body) {
    try {
        const res = await fetch(url, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body)
        });
        const data = await res.json();
        return { ok: res.ok && data.success, message: data.message || 'Something went wrong. Try again.' };
    } catch {
        return { ok: false, message: "Couldn't reach the bot. Try again." };
    }
}

async function runNow() {
    const result = await post('/api/backtests/run', {});
    await refresh();
    if (!result.ok) $('status').textContent = result.message;
}

async function applyRun() {
    const run = page.latest;
    if (!confirm(`Use this strategy?\n\n${run.recommendation.description}`)) return;
    const result = await post('/api/backtests/apply', { run_id: run.id });
    await refresh();
    $('status').textContent = result.message;
}

async function savePreferences(event) {
    event.preventDefault();
    const limit = $('limit').value;
    const result = await post('/api/settings', {
        preferences: {
            goal: $('goal').value,
            risk_tolerance: $('risk').value,
            confidence: Number($('confidence').value) / 100,
            decide_every: $('decideEvery').value,
            horizon: $('horizon').value,
            max_drawdown_pct: limit === '' ? null : Number(limit) / 100,
            strategies: [...document.querySelectorAll('input[name="strategies"]:checked')].map((box) => box.value)
        },
        auto_backtest: $('autoTest').checked,
        auto_apply_backtest: $('autoApply').checked
    });
    $('saveNote').textContent = result.ok ? 'Saved. A new test will use these.' : result.message;
    if (result.ok) {
        if ($('autoTest').checked) await post('/api/backtests/run', {});
        refresh();
    }
}

// A chart can only be measured once its section is open
$('results').addEventListener('toggle', () => page?.latest?.chart && drawGrowth(page.latest.chart));

let resizeTimer;
window.addEventListener('resize', () => {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(() => page?.latest?.chart && drawGrowth(page.latest.chart), 150);
});
refresh();
