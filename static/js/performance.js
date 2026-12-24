/* exported load, resetPaper */
// Functions above are called from data-click/data-submit/data-change in the page (static/js/actions.js).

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
const SVG = 'http://www.w3.org/2000/svg';

function el(name, attrs, parent, text) {
    const node = document.createElementNS(SVG, name);
    for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
    if (text != null) node.textContent = text;
    parent.appendChild(node);
    return node;
}

function chartBox(svg) {
    svg.innerHTML = '';
    const width = svg.clientWidth || 800,
        height = svg.clientHeight || 260;
    svg.setAttribute('viewBox', `0 0 ${width} ${height}`);
    return { width, height, left: 70, right: 12, top: 12, bottom: 28 };
}

function emptyChart(svg, message) {
    const b = chartBox(svg);
    el('text', { x: b.width / 2, y: b.height / 2, 'text-anchor': 'middle' }, svg, message);
}

function drawEquity(svg, points, baseline) {
    if (points.length < 2)
        return emptyChart(svg, 'Not enough history yet. Snapshots are saved once a minute while the bot runs.');
    const b = chartBox(svg);
    // Points are spaced evenly (trading time), so nights and weekends don't stretch into flat lines
    const times = points.map((p) => new Date(p.ts).getTime());
    const xs = points.map((p, i) => i);
    const ys = points.map((p) => p.equity);
    let lo = Math.min(...ys, baseline ?? Infinity),
        hi = Math.max(...ys, baseline ?? -Infinity);
    if (hi === lo) {
        hi += 1;
        lo -= 1;
    }
    const pad = (hi - lo) * 0.08;
    lo -= pad;
    hi += pad;
    const x = (t) => b.left + ((t - xs[0]) / (xs[xs.length - 1] - xs[0] || 1)) * (b.width - b.left - b.right);
    const y = (v) => b.top + ((hi - v) / (hi - lo)) * (b.height - b.top - b.bottom);
    for (let i = 0; i <= 4; i++) {
        const v = lo + ((hi - lo) * i) / 4;
        el('line', { x1: b.left, x2: b.width - b.right, y1: y(v), y2: y(v), class: 'grid' }, svg);
        el('text', { x: b.left - 8, y: y(v) + 4, 'text-anchor': 'end' }, svg, '$' + Math.round(v).toLocaleString());
    }
    if (baseline != null)
        el('line', { x1: b.left, x2: b.width - b.right, y1: y(baseline), y2: y(baseline), class: 'baseline' }, svg);
    const path = points.map((p, i) => `${i ? 'L' : 'M'}${x(xs[i]).toFixed(1)},${y(p.equity).toFixed(1)}`).join('');
    el(
        'path',
        {
            d: `${path}L${x(xs[xs.length - 1]).toFixed(1)},${b.height - b.bottom}L${b.left},${b.height - b.bottom}Z`,
            class: 'area'
        },
        svg
    );
    el('path', { d: path, class: 'line' }, svg);
    const fmt = (t) =>
        new Date(t).toLocaleDateString('en-US', { timeZone: 'America/New_York', month: 'short', day: 'numeric' });
    el('text', { x: b.left, y: b.height - 8 }, svg, fmt(times[0]));
    el('text', { x: b.width - b.right, y: b.height - 8, 'text-anchor': 'end' }, svg, fmt(times[times.length - 1]));
}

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

function setTile(id, text, cls) {
    const node = document.getElementById(id);
    node.textContent = text;
    node.className = 'value ' + (cls || '');
}

let lastData = null;
function drawCharts() {
    if (!lastData) return;
    drawEquity(document.getElementById('equityChart'), lastData.equity_curve, lastData.stats.starting_value);
    drawDaily(document.getElementById('dailyChart'), lastData.stats.daily_pnl);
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

    const positions = paper.positions || {};
    const symbols = [...new Set([...Object.keys(s.by_symbol), ...Object.keys(positions)])].sort();
    document.getElementById('bySymbol').innerHTML = symbols.length
        ? symbols
              .map((sym) => {
                  const r = s.by_symbol[sym] || { trades: 0, round_trips: 0, realized_pnl: 0, wins: 0 };
                  const pos = positions[sym];
                  return `<tr><td><strong>${esc(sym)}</strong></td><td>${r.trades}</td><td>${r.round_trips}</td>
            <td>${r.round_trips ? pct(r.wins / r.round_trips, 0) : '–'}</td>
            <td class="${signed(r.realized_pnl)}">${money(r.realized_pnl)}</td>
            <td>${pos ? `${esc(pos.shares)} @ ${money(pos.avg_cost)}` : '–'}</td></tr>`;
              })
              .join('')
        : '<tr><td colspan="6" class="empty">No trades yet.</td></tr>';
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
}

let resizeTimer;
window.addEventListener('resize', () => {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(drawCharts, 150);
});
load();
