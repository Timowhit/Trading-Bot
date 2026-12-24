/* exported runNow, applyRun, savePreferences */
// Functions above are called from data-click/data-submit in the page (static/js/actions.js).

const POLL_MS = 2000;
const SVG_NS = 'http://www.w3.org/2000/svg';
const SERIES = [
    ['tested', 'Tested approach'],
    ['current', 'Your strategy'],
    ['buy_and_hold', 'Buy and hold']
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
    macd_signal: ['MACD signal (days)', String]
};

const $ = (id) => document.getElementById(id);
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
        return row([name, 'Uses prices seconds apart, so daily prices can’t test it', '–', '–', '–', '–', '–']);
    }
    const o = part.outcomes;
    return row([
        name,
        pct(part.stats.annual_return),
        pct(part.stats.total_return),
        pct(part.stats.max_drawdown),
        pct(o.middle),
        `${pct(o.low)} / ${pct(o.high)}`,
        pct(o.chance_of_loss, 0)
    ]);
}

function svgNode(name, attrs, parent, text) {
    const node = document.createElementNS(SVG_NS, name);
    for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
    if (text != null) node.textContent = text;
    parent.appendChild(node);
    return node;
}

let chart = null; // what the crosshair needs: points, x(), svg, line

function drawGrowth(points) {
    const svg = $('growthChart');
    svg.replaceChildren();
    const width = svg.clientWidth || 800;
    const height = svg.clientHeight || 260;
    svg.setAttribute('viewBox', `0 0 ${width} ${height}`);
    const box = { left: 52, right: width - 12, top: 12, bottom: height - 28 };
    const shown = SERIES.filter(([key]) => points[0][key] != null);
    const values = points.flatMap((p) => shown.map(([key]) => p[key]));
    const pad = (Math.max(...values) - Math.min(...values)) * 0.06 || 0.01;
    const low = Math.min(...values) - pad;
    const high = Math.max(...values) + pad;
    const x = (i) => box.left + (i / (points.length - 1)) * (box.right - box.left);
    const y = (v) => box.top + ((high - v) / (high - low)) * (box.bottom - box.top);
    for (let i = 0; i <= 4; i++) {
        const value = low + ((high - low) * i) / 4;
        svgNode('line', { x1: box.left, x2: box.right, y1: y(value), y2: y(value), class: 'grid' }, svg);
        svgNode('text', { x: box.left - 8, y: y(value) + 4, 'text-anchor': 'end' }, svg, `$${value.toFixed(2)}`);
    }
    for (const [key] of shown) {
        const d = points.map((p, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(p[key]).toFixed(1)}`).join('');
        svgNode('path', { d, class: `series series-${key}` }, svg);
    }
    svgNode('text', { x: box.left, y: height - 8 }, svg, points[0].day);
    svgNode('text', { x: box.right, y: height - 8, 'text-anchor': 'end' }, svg, points.at(-1).day);
    const line = svgNode('line', { x1: 0, x2: 0, y1: box.top, y2: box.bottom, class: 'crosshair' }, svg);
    $('legend').replaceChildren(
        ...shown.map(([key, label]) => {
            const li = document.createElement('li');
            li.className = `series-${key}`;
            li.textContent = label;
            return li;
        })
    );
    chart = { points, x, box, line, shown, index: points.length - 1 };
    readAt(chart.index);
}

/** Move the crosshair to one day and show every line's value there. */
function readAt(index) {
    if (!chart) return;
    chart.index = Math.max(0, Math.min(chart.points.length - 1, index));
    const point = chart.points[chart.index];
    chart.line.setAttribute('x1', chart.x(chart.index));
    chart.line.setAttribute('x2', chart.x(chart.index));
    $('readout').textContent =
        `${point.day}: ` + chart.shown.map(([key, label]) => `${label} $${point[key].toFixed(2)}`).join(' · ');
}

function showResults(run) {
    const complete = Boolean(run && run.tested);
    $('results').hidden = !complete;
    if (!complete) return;
    $('period').textContent =
        `${run.start} to ${run.end}, ${run.symbols.join(', ')}. ${run.setups_tested} setups tried. ` +
        'Each quarter was traded with the setup that did best in the two years before it. ' +
        'The last three columns come from reshuffling those months into many possible years.';
    $('outcomes').replaceChildren(...SERIES.map(([key, label]) => outcomeRow(label, run[key])));
    $('overfit').textContent =
        `On the prices they were chosen on, these setups made ${pct(run.tested.expected_annual)} a year. ` +
        `On unseen prices they made ${pct(run.tested.stats.annual_return)}. Trust the second number.`;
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
    $('folds').replaceChildren(
        ...run.folds.map((f) =>
            row([`${f.start} to ${f.end}`, f.picked, pct(f.return), pct(f.current_return), pct(f.buy_and_hold_return)])
        )
    );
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
    if (run.missing_symbols.length) notes.push(`Left out for lack of prices: ${run.missing_symbols.join(', ')}.`);
    $('verdictNote').textContent = notes.join(' ');
}

function fillForm(data) {
    const prefs = data.preferences;
    $('risk').value = prefs.risk_tolerance;
    $('horizon').value = prefs.horizon;
    $('limit').value = prefs.max_drawdown_pct == null ? '' : +(prefs.max_drawdown_pct * 100).toFixed(2);
    for (const box of document.querySelectorAll('input[name="strategies"]')) {
        box.checked = prefs.strategies.includes(box.value);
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
            risk_tolerance: $('risk').value,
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

$('growthChart').addEventListener('pointermove', (event) => {
    if (!chart) return;
    const rect = $('growthChart').getBoundingClientRect();
    const share = (event.clientX - rect.left - chart.box.left) / (chart.box.right - chart.box.left);
    readAt(Math.round(share * (chart.points.length - 1)));
});
$('growthChart').addEventListener('keydown', (event) => {
    const step = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
    if (!chart || !step) return;
    event.preventDefault();
    readAt(chart.index + step);
});
let resizeTimer;
window.addEventListener('resize', () => {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(() => page?.latest?.chart && drawGrowth(page.latest.chart), 150);
});
refresh();
