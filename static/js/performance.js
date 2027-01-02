/* exported load, resetPaper, earlierMonth, laterMonth, startSideBySide */
// Functions above are called from data-click/data-submit/data-change in the page (static/js/actions.js).
/* global chartBox, drawEquity, drawSeries, el, emptyChart, shareText, symbolLink */
// Those come from static/js/charts.js and site.js.

const money = (v) =>
    v == null
        ? '–'
        : (v < 0 ? '-$' : '$') +
          Math.abs(v).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const pct = (v, digits = 2) => (v == null ? '–' : (v * 100).toFixed(digits) + '%');
const signed = (v) => (v == null ? '' : v >= 0 ? 'positive' : 'negative');
const esc = (t) =>
    String(t ?? '').replace(
        /[&<>"']/g,
        (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]
    );
function drawDaily(svg, daily) {
    const days = Object.keys(daily);
    if (!days.length) return emptyChart(svg, 'No trading days recorded yet.');
    const b = chartBox(svg);
    const vals = days.map((d) => daily[d]);
    const maxAbs = Math.max(...vals.map(Math.abs), 1);
    const mid = b.top + (b.height - b.top - b.bottom) / 2;
    const half = (b.height - b.top - b.bottom) / 2;
    const slot = (b.width - b.left - b.right) / days.length;
    el('line', { x1: b.left, x2: b.width - b.right, y1: mid, y2: mid, class: 'grid' }, svg);
    el('text', { x: b.left - 8, y: b.top + 10, 'text-anchor': 'end' }, svg, money(maxAbs));
    el('text', { x: b.left - 8, y: b.height - b.bottom, 'text-anchor': 'end' }, svg, money(-maxAbs));
    days.forEach((d, i) => {
        const h = (Math.abs(vals[i]) / maxAbs) * half;
        const rect = el(
            'rect',
            {
                x: b.left + i * slot + slot * 0.15,
                width: Math.max(slot * 0.7, 1),
                y: vals[i] >= 0 ? mid - h : mid,
                height: Math.max(h, 1),
                fill: vals[i] >= 0 ? 'var(--green)' : 'var(--red)',
                rx: 2
            },
            svg
        );
        el('title', {}, rect, `${d}: ${money(vals[i])}`);
    });
    el('text', { x: b.left, y: b.height - 8 }, svg, days[0]);
    if (days.length > 1)
        el('text', { x: b.width - b.right, y: b.height - 8, 'text-anchor': 'end' }, svg, days[days.length - 1]);
}

const signedPct = (v) => (v > 0 ? '+' : '') + pct(v);
const COMPARED = [
    ['bot', 'The bot'],
    ['benchmark', 'SPY']
];

let comparison = null;
function drawComparison() {
    if (!comparison) return;
    const at = (id) => document.getElementById(id);
    const growth = (v) => signedPct(v - 1);
    drawSeries(at('compareChart'), comparison.points, COMPARED, growth, at('compareLegend'), at('compareReadout'));
}

/** SPY prices may have to come from Robinhood first, so they load after everything else. */
async function loadComparison(days) {
    const text = document.getElementById('compareText');
    let data;
    try {
        const res = await fetch('/api/performance/benchmark?days=' + days);
        if (!res.ok) throw new Error(res.status);
        data = await res.json();
    } catch {
        data = { comparison: null, message: "Couldn't load the comparison." };
    }
    if (days !== document.getElementById('days').value) return; // another period was chosen meanwhile
    comparison = data.comparison;
    document.getElementById('compare').hidden = !comparison;
    if (!comparison) {
        text.textContent = data.message;
        setTile('againstSpy', '–');
        document.getElementById('againstSpySub').textContent = '';
        return;
    }
    const c = comparison;
    const ahead = c.bot_return - c.benchmark_return;
    const through = c.points.at(-1).day;
    text.textContent =
        `Through ${through}, the bot made ${signedPct(c.bot_return)} and the same money in SPY ` +
        `${signedPct(c.benchmark_return)}, dividends left out. Largest fall at the end of a day: ` +
        `the bot ${pct(c.bot_drawdown)}, SPY ${pct(c.benchmark_drawdown)}.`;
    setTile('againstSpy', `${ahead > 0 ? '+' : ''}${(ahead * 100).toFixed(2)} pts`, signed(ahead));
    document.getElementById('againstSpySub').textContent = `SPY ${signedPct(c.benchmark_return)}`;
    drawComparison();
}

const WEEKDAYS_SHOWN = 5;
let month = null; // 'YYYY-MM' on the calendar

/** Whole dollars from $100 up, so an amount fits its cell on a phone. */
function calendarAmount(v) {
    const digits = Math.abs(v) >= 100 ? 0 : 2;
    const text = Math.abs(v).toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits });
    return `${v > 0 ? '+' : v < 0 ? '-' : ''}$${text}`;
}

function drawCalendar() {
    const daily = lastData.stats.daily_pnl;
    const months = [...new Set(Object.keys(daily).map((day) => day.slice(0, 7)))].sort();
    if (!months.includes(month)) month = months.at(-1) || null;
    const at = months.indexOf(month);
    document.getElementById('monthBefore').disabled = at <= 0;
    document.getElementById('monthAfter').disabled = at < 0 || at === months.length - 1;
    const body = document.getElementById('calendar');
    body.replaceChildren();
    if (!month) {
        document.getElementById('monthName').textContent = 'No trading days recorded yet';
        document.getElementById('monthTotal').textContent = '';
        return;
    }
    const [year, number] = month.split('-').map(Number);
    // Days are plain calendar dates, so they are handled in UTC, whatever the browser's time zone
    document.getElementById('monthName').textContent = new Date(Date.UTC(year, number - 1, 1)).toLocaleDateString(
        'en-US',
        { timeZone: 'UTC', month: 'long', year: 'numeric' }
    );
    const shown = Object.keys(daily).filter((day) => day.startsWith(month));
    const total = shown.reduce((sum, day) => sum + daily[day], 0);
    document.getElementById('monthTotal').textContent =
        `${calendarAmount(total)} over ${shown.length} day${shown.length === 1 ? '' : 's'}`;
    let week = null;
    const daysInMonth = new Date(Date.UTC(year, number, 0)).getUTCDate();
    for (let day = 1; day <= daysInMonth; day++) {
        const column = (new Date(Date.UTC(year, number - 1, day)).getUTCDay() + 6) % 7; // Monday = 0
        if (column >= WEEKDAYS_SHOWN) continue;
        if (!week || column === 0) {
            week = body.insertRow();
            for (let i = 0; i < WEEKDAYS_SHOWN; i++) week.insertCell();
        }
        const cell = week.cells[column];
        const label = document.createElement('span');
        label.className = 'calendar__day';
        label.textContent = day;
        cell.append(label);
        const amount = daily[`${month}-${String(day).padStart(2, '0')}`];
        if (amount != null) {
            const value = document.createElement('span');
            value.className = amount ? signed(amount) : '';
            value.textContent = calendarAmount(amount);
            value.title = money(amount);
            cell.append(value);
        }
    }
}

function moveMonth(step) {
    const months = [...new Set(Object.keys(lastData.stats.daily_pnl).map((day) => day.slice(0, 7)))].sort();
    month = months[months.indexOf(month) + step] || month;
    drawCalendar();
}
function earlierMonth() {
    moveMonth(-1);
}
function laterMonth() {
    moveMonth(1);
}

/** 'Less than a minute', '45 min', '3 h 5 min' or '4 days 2 h', counting nights and weekends. */
function duration(seconds) {
    if (seconds == null) return 'Unknown';
    const minutes = Math.floor(seconds / 60);
    const hours = Math.floor(minutes / 60);
    const days = Math.floor(hours / 24);
    if (!minutes) return 'Less than a minute';
    if (!hours) return `${minutes} min`;
    if (!days) return `${hours} h${minutes % 60 ? ` ${minutes % 60} min` : ''}`;
    return `${days} day${days === 1 ? '' : 's'}${hours % 24 ? ` ${hours % 24} h` : ''}`;
}

const easternTime = (ts) =>
    ts
        ? new Date(ts).toLocaleString('en-US', {
              timeZone: 'America/New_York',
              month: 'short',
              day: 'numeric',
              year: 'numeric',
              hour: 'numeric',
              minute: '2-digit'
          })
        : 'Unknown';

function showClosedTrades(data) {
    const trades = data.closed_trades;
    document.getElementById('closedNote').textContent =
        data.closed_total > trades.length
            ? `The newest ${trades.length} of ${data.closed_total}. Time held includes nights and weekends.`
            : trades.length
              ? 'Time held includes nights and weekends.'
              : '';
    document.getElementById('closedTrades').innerHTML = trades.length
        ? trades
              .map(
                  (t) => `<tr><td>${symbolLink(t.symbol)}</td><td>${esc(duration(t.held_seconds))}</td>
            <td class="${signed(t.pnl)}">${money(t.pnl)}</td><td>${esc(easternTime(t.opened))}</td>
            <td>${esc(easternTime(t.closed))}</td><td>${shareText(t.shares)}</td></tr>`
              )
              .join('')
        : '<tr><td colspan="6" class="empty">No closed trades in this period.</td></tr>';
}

function setTile(id, text, cls) {
    const node = document.getElementById(id);
    node.textContent = text;
    node.className = 'value ' + (cls || '');
}

let lastData = null;
function drawCharts() {
    drawSideBySide();
    if (!lastData) return;
    drawEquity(document.getElementById('equityChart'), lastData.equity_curve, lastData.stats.starting_value);
    drawDaily(document.getElementById('dailyChart'), lastData.stats.daily_pnl);
    drawComparison();
}

async function load() {
    const days = document.getElementById('days').value;
    let data;
    try {
        const res = await fetch('/api/performance?days=' + days);
        if (!res.ok) throw new Error(res.status);
        data = await res.json();
    } catch {
        document.getElementById('note').textContent = "Couldn't load performance data. Are you still logged in?";
        return;
    }
    const s = data.stats,
        paper = data.paper || {};
    document.getElementById('note').textContent = paper.started_at
        ? `${data.mode === 'LIVE' ? 'Real account' : 'Paper portfolio'} since ${new Date(paper.started_at).toLocaleDateString()} with ${money(paper.starting_cash)}`
        : '';

    setTile('equity', paper.initialized ? money(paper.equity) : '–');
    document.getElementById('equitySub').textContent = paper.initialized
        ? `Cash ${money(paper.cash)}`
        : 'Starts when the bot first runs';
    setTile('return', pct(s.total_return), signed(s.total_return));
    document.getElementById('returnSub').textContent = s.starting_value ? `from ${money(s.starting_value)}` : '';
    setTile('realized', money(s.realized_pnl), signed(s.realized_pnl));
    document.getElementById('realizedSub').textContent = `${s.round_trips} closed trades`;
    setTile('winRate', pct(s.win_rate, 0));
    document.getElementById('winSub').textContent =
        s.avg_win != null || s.avg_loss != null ? `avg win ${money(s.avg_win)} · avg loss ${money(s.avg_loss)}` : '';
    setTile('drawdown', pct(s.max_drawdown), s.max_drawdown > 0 ? 'negative' : '');

    lastData = data;
    drawCharts();
    drawCalendar();
    showClosedTrades(data);
    loadComparison(days);

    const positions = paper.positions || {};
    const symbols = [...new Set([...Object.keys(s.by_symbol), ...Object.keys(positions)])].sort();
    document.getElementById('bySymbol').innerHTML = symbols.length
        ? symbols
              .map((sym) => {
                  const r = s.by_symbol[sym] || { trades: 0, round_trips: 0, realized_pnl: 0, wins: 0 };
                  const pos = positions[sym];
                  return `<tr><td>${symbolLink(sym)}</td><td>${r.trades}</td><td>${r.round_trips}</td>
            <td>${r.round_trips ? pct(r.wins / r.round_trips, 0) : '–'}</td>
            <td class="${signed(r.realized_pnl)}">${money(r.realized_pnl)}</td>
            <td>${pos ? `${shareText(pos.shares)} @ ${money(pos.avg_cost)}${data.opened[sym] ? `, held ${duration((Date.now() - new Date(data.opened[sym])) / 1000)}` : ''}` : '–'}</td></tr>`;
              })
              .join('')
        : '<tr><td colspan="6" class="empty">No trades yet.</td></tr>';
}

const CHECK_RESULTS = {
    both: 'In both',
    size: 'Different size',
    paper_only: 'Only on paper',
    backtest_only: 'Only in the backtest'
};

function checkedTrade(trade) {
    return trade ? `${shareText(trade.shares)} @ ${money(trade.price)}` : '–';
}

/** The paper trades next to a backtest of the same days. Its prices may have to come from Robinhood. */
async function loadPaperCheck() {
    const text = document.getElementById('paperCheckText');
    if (!text) return; // not shown for a real account
    let data;
    try {
        const res = await fetch('/api/performance/paper-check');
        if (!res.ok) throw new Error(res.status);
        data = await res.json();
    } catch {
        text.textContent = "Couldn't load the comparison.";
        return;
    }
    text.textContent = data.message;
    const parts = [];
    if (data.days) {
        parts.push(
            `${data.first_day} to ${data.last_day}: ${data.days} trading days (${data.needed_days} needed), ` +
                `${data.paper_trades} paper trades, ${data.backtest_trades} in the backtest, ${data.matched} in both, ` +
                `${data.full_trades} bought and sold again.`
        );
    }
    if (data.missed_days) parts.push(`The bot did not decide on ${data.missed_days} other trading days in between.`);
    if (data.earlier_days) {
        parts.push(`${data.earlier_days} earlier days are not counted: the stocks or settings were different.`);
    }
    document.getElementById('paperCheckPeriod').textContent = parts.join(' ');
    document.getElementById('paperCheckTable').hidden = !data.rows.length;
    document.getElementById('paperCheckRows').replaceChildren(
        ...data.rows.map((row) => {
            const line = document.createElement('tr');
            const cells = [
                row.day,
                `${row.side === 'BUY' ? 'Buy' : 'Sell'} ${row.symbol}`,
                CHECK_RESULTS[row.result],
                checkedTrade(row.paper),
                checkedTrade(row.backtest),
                row.bot_said || '–'
            ];
            for (const cell of cells) line.insertCell().textContent = cell;
            return line;
        })
    );
}

let sideBySide = null; // the newest comparison of strategies

function drawSideBySide() {
    const points = sideBySide?.result?.points ?? [];
    document.getElementById('sideChartBox').hidden = points.length < 2;
    if (points.length < 2) return;
    const at = (id) => document.getElementById(id);
    const lines = sideBySide.result.rows.map((row) => [row.key, row.label]);
    const growth = (v) => signedPct(v - 1);
    drawSeries(at('sideChart'), points, lines, growth, at('sideLegend'), at('sideReadout'));
}

function sideStatus(shown) {
    if (!shown) return 'No comparison is running. Choose strategies below to start one.';
    if (shown.outdated) {
        return 'An update changed how results are calculated, so this comparison has stopped. Start a new one to go on.';
    }
    if (!shown.result?.days) {
        return `The comparison starts at the close on ${shown.start}. The first figures appear that evening.`;
    }
    return shown.result.message;
}

function sidePeriod(shown) {
    if (!shown) return '';
    const parts = [`${money(shown.cash)} of pretend money each, in ${shown.stocks.join(', ')}.`];
    const { days, through, waiting } = shown.result ?? {};
    if (days)
        parts.push(`${shown.start} to ${through}: ${days} trading day${days === 1 ? '' : 's'}. Dividends left out.`);
    if (waiting && shown.running) {
        parts.push(`Waiting for the closing price of ${waiting.stocks.join(', ')} on ${waiting.day}.`);
    }
    return parts.join(' ');
}

function sideRow(row) {
    const line = document.createElement('tr');
    const held = row.key === 'held';
    const cells = [
        row.label,
        signedPct(row.total_return),
        pct(row.max_drawdown),
        row.ratio == null ? 'Too early' : row.ratio.toFixed(2),
        row.trades,
        held ? '–' : row.finished
    ];
    for (const cell of cells) line.insertCell().textContent = cell;
    line.cells[1].className = signed(row.total_return);
    const setup = sideBySide.setups.find((s) => s.key === row.key);
    const about = document.createElement('small');
    about.textContent = setup ? setup.description : 'The same money in every stock, never sold';
    line.cells[0].append(about);
    return line;
}

function sideOption(option) {
    const label = document.createElement('label');
    label.className = 'side-choice';
    const box = document.createElement('input');
    Object.assign(box, { type: 'checkbox', name: 'sideStrategy', value: option.id, checked: option.suggested });
    const about = document.createElement('small');
    about.textContent = (option.id === 'current' ? 'What the bot trades now: ' : '') + option.description;
    const text = document.createElement('span');
    text.append(option.label, about);
    label.append(box, text);
    return label;
}

function earlierText(shown) {
    const rows = shown.result?.rows ?? [];
    if (!rows.length) return `Started for ${shown.start}, ended before its first day.`;
    const figures = rows.map((row) => `${row.label} ${signedPct(row.total_return)}`).join(', ');
    return `${shown.start} to ${shown.result.through} (${shown.result.days} trading days): ${figures}.`;
}

async function loadSideBySide() {
    const at = (id) => document.getElementById(id);
    let data;
    try {
        const res = await fetch('/api/comparisons');
        if (!res.ok) throw new Error(res.status);
        data = await res.json();
    } catch {
        at('sideText').textContent = "Couldn't load the comparison.";
        return;
    }
    sideBySide = data.newest;
    at('sideText').textContent = sideStatus(sideBySide);
    at('sidePeriod').textContent = sidePeriod(sideBySide);
    at('sideResult').hidden = !sideBySide?.result?.days;
    at('sideRows').replaceChildren(...(sideBySide?.result?.rows ?? []).map(sideRow));
    at('sideOptions').replaceChildren(...data.options.map(sideOption));
    at('sideEarlierBox').hidden = !data.earlier.length;
    at('sideEarlier').replaceChildren(
        ...data.earlier.map((shown) => {
            const item = document.createElement('li');
            item.textContent = earlierText(shown);
            return item;
        })
    );
    drawSideBySide();
}

async function startSideBySide(event) {
    event.preventDefault();
    const message = document.getElementById('sideMessage');
    message.textContent = '';
    const strategies = [...document.querySelectorAll('[name=sideStrategy]:checked')].map((box) => box.value);
    const replace = Boolean(sideBySide?.running);
    if (replace && !confirm('End the running comparison and start a new one? The old result stays on this page.'))
        return;
    const button = document.getElementById('sideStart');
    button.disabled = true;
    try {
        const res = await fetch('/api/comparisons', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ strategies, replace })
        });
        const data = await res.json();
        if (!data.success) {
            message.textContent = data.message;
            return;
        }
        await loadSideBySide();
    } catch {
        message.textContent = "Couldn't start the comparison. Try again.";
    } finally {
        button.disabled = false;
    }
}

async function resetPaper() {
    const value = document.getElementById('startingCash').value;
    if (!confirm('Reset the paper portfolio? Paper trades and equity history will be deleted.')) return;
    const res = await fetch('/api/paper/reset', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(value ? { starting_cash: Number(value) } : {})
    });
    const data = await res.json().catch(() => ({}));
    alert(data.message || (res.ok ? 'Done' : 'Reset failed'));
    load();
    loadPaperCheck();
}

// A chart can only be measured once its section is open
document.querySelectorAll('details.fold').forEach((fold) => fold.addEventListener('toggle', drawCharts));

let resizeTimer;
window.addEventListener('resize', () => {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(drawCharts, 150);
});
load();
loadPaperCheck();
loadSideBySide();
