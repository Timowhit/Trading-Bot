/* exported load */
// Functions above are called from data-click/data-submit/data-change in the page (static/js/actions.js).
/* global shareText, symbolLink */
// That comes from static/js/site.js.

const money = (v) =>
    v == null
        ? '–'
        : (v < 0 ? '-$' : '$') +
          Math.abs(v).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const esc = (t) =>
    String(t ?? '').replace(
        /[&<>"']/g,
        (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]
    );
const etTime = (ts) =>
    new Date(ts).toLocaleString('en-US', {
        timeZone: 'America/New_York',
        month: 'short',
        day: 'numeric',
        hour: 'numeric',
        minute: '2-digit'
    });

async function load() {
    const params = new URLSearchParams();
    const symbol = document.getElementById('symbol').value.trim().toUpperCase();
    const side = document.getElementById('side').value;
    if (symbol) params.set('symbol', symbol);
    if (side) params.set('side', side);
    document.getElementById('csvLink').href = '/api/journal.csv?' + params;
    const rows = document.getElementById('rows');
    try {
        const res = await fetch('/api/journal?' + params);
        if (!res.ok) throw new Error(res.status);
        const { trades } = await res.json();
        if (!trades.length) {
            rows.innerHTML =
                '<tr><td colspan="8" class="empty">No trades yet. Start the bot from the dashboard; every paper trade shows up here with the reason it was made.</td></tr>';
            document.getElementById('summary').textContent = '';
            return;
        }
        const realized = trades.filter((t) => t.pnl != null).reduce((a, t) => a + t.pnl, 0);
        document.getElementById('summary').textContent = `${trades.length} trades · realized P/L ${money(realized)}`;
        rows.innerHTML = trades
            .map(
                (t) => `<tr>
            <td>${esc(etTime(t.ts))}</td>
            <td>${symbolLink(t.symbol)}</td>
            <td class="side-${esc(t.side)}">${esc(t.side)}</td>
            <td>${shareText(t.shares)}</td>
            <td>${money(t.price)}</td>
            <td>${money(t.shares * t.price)}</td>
            <td class="${t.pnl == null ? '' : t.pnl >= 0 ? 'positive' : 'negative'}">${t.pnl == null ? '–' : money(t.pnl)}</td>
            <td class="reason">${esc(t.reason)}</td>
        </tr>`
            )
            .join('');
    } catch {
        rows.innerHTML =
            '<tr><td colspan="8" class="empty">Couldn\'t load the trades. Are you still logged in?</td></tr>';
    }
}
document.getElementById('symbol').addEventListener('keydown', (e) => {
    if (e.key === 'Enter') load();
});
load();
