/* exported drawEquity, drawSeries */
// SVG chart helpers shared by the dashboard, performance and backtests pages. Load before the page script.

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

const seriesCharts = new WeakMap(); // svg -> what its crosshair needs

/**
 * Lines over the same days, with a legend and a crosshair that the pointer or arrow keys move.
 * points: [{day, <key>: value}]; series: [[key, label]], colored by the class series-<key>.
 * marks: [{day, value, kind, text}], drawn as triangles: 'buy' points up, 'sell' points down.
 */
function drawSeries(svg, points, series, format, legend, readout, marks = []) {
    const { width, height, ...margin } = chartBox(svg);
    const box = {
        left: margin.left,
        right: width - margin.right,
        top: margin.top,
        bottom: height - margin.bottom
    };
    const shown = series.filter(([key]) => points[0][key] != null);
    const days = new Map(points.map((p, i) => [p.day, i]));
    const marked = marks.filter((mark) => days.has(mark.day));
    const values = [...points.flatMap((p) => shown.map(([key]) => p[key])), ...marked.map((mark) => mark.value)];
    const pad = (Math.max(...values) - Math.min(...values)) * 0.06 || 0.01;
    const low = Math.min(...values) - pad;
    const high = Math.max(...values) + pad;
    const x = (i) => box.left + (i / (points.length - 1)) * (box.right - box.left);
    const y = (v) => box.top + ((high - v) / (high - low)) * (box.bottom - box.top);
    for (let i = 0; i <= 4; i++) {
        const value = low + ((high - low) * i) / 4;
        el('line', { x1: box.left, x2: box.right, y1: y(value), y2: y(value), class: 'grid' }, svg);
        el('text', { x: box.left - 8, y: y(value) + 4, 'text-anchor': 'end' }, svg, format(value));
    }
    for (const [key] of shown) {
        const d = points.map((p, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(p[key]).toFixed(1)}`).join('');
        el('path', { d, class: `series series-${key}` }, svg);
    }
    for (const { day, value, kind } of marked) {
        const tip = kind === 'buy' ? -6 : 6;
        const [cx, cy] = [x(days.get(day)), y(value)];
        const d = `M${cx},${cy + tip}L${cx - 6},${cy - tip * 0.8}L${cx + 6},${cy - tip * 0.8}Z`;
        el('path', { d, class: `mark mark-${kind}` }, svg);
    }
    el('text', { x: box.left, y: height - 8 }, svg, points[0].day);
    el('text', { x: box.right, y: height - 8, 'text-anchor': 'end' }, svg, points.at(-1).day);
    const line = el('line', { x1: 0, x2: 0, y1: box.top, y2: box.bottom, class: 'crosshair' }, svg);
    legend.replaceChildren(
        ...shown.map(([key, label]) => {
            const li = document.createElement('li');
            li.className = `series-${key}`;
            li.textContent = label;
            return li;
        })
    );
    if (!seriesCharts.has(svg)) listenForReading(svg);
    seriesCharts.set(svg, { points, x, box, line, shown, format, readout, marked });
    readSeriesAt(svg, points.length - 1);
}

/** Move the crosshair to one day and show every line's value there. */
function readSeriesAt(svg, index) {
    const chart = seriesCharts.get(svg);
    chart.index = Math.max(0, Math.min(chart.points.length - 1, index));
    const point = chart.points[chart.index];
    chart.line.setAttribute('x1', chart.x(chart.index));
    chart.line.setAttribute('x2', chart.x(chart.index));
    chart.readout.textContent =
        `${point.day}: ` +
        [
            ...chart.shown.map(([key, label]) => `${label} ${chart.format(point[key])}`),
            ...chart.marked.filter((mark) => mark.day === point.day).map((mark) => mark.text)
        ].join(' · ');
}

function listenForReading(svg) {
    svg.addEventListener('pointermove', (event) => {
        const { box, points } = seriesCharts.get(svg);
        const share = (event.clientX - svg.getBoundingClientRect().left - box.left) / (box.right - box.left);
        readSeriesAt(svg, Math.round(share * (points.length - 1)));
    });
    svg.addEventListener('keydown', (event) => {
        const step = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
        if (!step) return;
        event.preventDefault();
        readSeriesAt(svg, seriesCharts.get(svg).index + step);
    });
}
