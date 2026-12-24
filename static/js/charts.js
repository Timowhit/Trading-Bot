/* exported drawEquity */
// SVG chart helpers shared by the dashboard and the performance page. Load before the page script.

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
