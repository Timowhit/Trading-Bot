/* exported killSwitch, refreshData, resumeTrading, startBot, stopBot */
// Functions above are called from data-click/data-submit/data-change in the page (static/js/actions.js).

/* ============================================================
   JAVASCRIPT - Dashboard functionality
   ============================================================ */

// Auto-refresh settings
const autoRefresh = true;
const refreshInterval = 30000; // 30 seconds

/**
 * Format a number as currency (e.g., $1,234.56)
 */
function formatMoney(value) {
    return '$' + parseFloat(value || 0).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

/**
 * Format a number as percentage with sign (e.g., +5.23%)
 */
function formatPercent(value) {
    const num = parseFloat(value || 0);
    const sign = num >= 0 ? '+' : '';
    return sign + num.toFixed(2) + '%';
}

/**
 * Get CSS class for a trading signal
 */
function getSignalClass(signal) {
    if (!signal) return 'signal-wait';
    switch (signal.toUpperCase()) {
        case 'BUY':
            return 'signal-buy';
        case 'SELL':
            return 'signal-sell';
        case 'HOLD':
            return 'signal-hold';
        default:
            return 'signal-wait';
    }
}

/**
 * Fetch current bot status from server
 */
async function fetchStatus() {
    try {
        const response = await fetch('/api/status');
        const data = await response.json();
        updateDashboard(data);
    } catch (e) {
        console.error('Error fetching status:', e);
    }
}

/**
 * Update all dashboard elements with new data
 */
function updateDashboard(data) {
    // Update status badge and button states
    const badge = document.getElementById('statusBadge');
    const startBtn = document.getElementById('startBtn');
    const stopBtn = document.getElementById('stopBtn');

    if (data.running) {
        badge.textContent = 'RUNNING';
        badge.className = 'status-badge status-running';
        startBtn.disabled = true;
        stopBtn.disabled = false;
    } else if (data.halted) {
        badge.textContent = 'HALTED';
        badge.className = 'status-badge status-halted';
        startBtn.disabled = true;
        stopBtn.disabled = true;
    } else {
        badge.textContent = 'STOPPED';
        badge.className = 'status-badge status-stopped';
        startBtn.disabled = false;
        stopBtn.disabled = true;
    }

    updateMarketLine(data);
    updateAutomation(data);
    updatePaperCard(data.paper);

    // Update summary cards
    document.getElementById('equity').textContent = formatMoney(data.equity);
    document.getElementById('cash').textContent = formatMoney(data.cash);

    // Count active positions (stocks + options)
    let posCount = 0;
    if (data.holdings_info) {
        posCount = Object.values(data.holdings_info).filter((h) => h.quantity > 0).length;
    }
    posCount += (data.options || []).length;
    document.getElementById('positionCount').textContent = posCount;

    // Update tables
    updateHoldingsTable(data);
    updateOptionsTable(data.options || []);
    updateTradeLog(data.trade_log || []);

    // Update timestamp
    document.getElementById('lastUpdate').textContent = data.last_update || 'Never';
}

/**
 * Mode badge, market status, PDT counter, last tick and halt banner
 */
function updateMarketLine(data) {
    const mode = document.getElementById('modeBadge');
    const live = data.mode === 'LIVE';
    mode.textContent = live ? 'LIVE' : 'PAPER';
    mode.className = 'mode-badge ' + (live ? 'mode-live' : 'mode-paper');
    mode.title = live
        ? 'Real orders are being placed with Robinhood.'
        : 'Orders are simulated and logged only. No real trades are placed.';

    const m = data.market || {};
    document.getElementById('marketDot').className = 'market-dot ' + (m.open ? 'open' : 'closed');
    let text;
    const swing = data.timeframe === 'swing';
    const time = (d) => d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
    if (m.open && swing) {
        const decides = m.closes_at ? new Date(new Date(m.closes_at) - (data.swing_lead_minutes || 15) * 60000) : null;
        const done = data.swing && data.swing.decided_today;
        text =
            'Market open · daily swing · ' +
            (done ? "today's decision is done" : decides ? 'decides at ' + time(decides) : 'decides near the close');
    } else if (m.open) {
        const closes = m.closes_at ? time(new Date(m.closes_at)) : '';
        text = 'Market open' + (closes ? ' · bot stops at ' + closes : '') + (m.early_close ? ' (early close)' : '');
    } else {
        text =
            'Market closed · ' +
            (m.reason || '') +
            (m.next_open_label ? ' · next window ' + m.next_open_label : '') +
            (swing ? ' · daily swing' : '');
    }
    document.getElementById('marketText').textContent = text;

    const pdt = data.pdt;
    document.getElementById('pdtText').textContent =
        pdt && pdt.applies ? `Day trades: ${pdt.day_trades_in_window}/${pdt.limit} in 5 days` : '';
    document.getElementById('tickText').textContent = data.last_tick
        ? 'Last bot check: ' + new Date(data.last_tick).toLocaleTimeString()
        : '';

    const banner = document.getElementById('haltBanner');
    if (data.halted) {
        document.getElementById('haltReason').textContent =
            `${data.halted.reason} (${new Date(data.halted.at).toLocaleString()})`;
        banner.style.display = 'block';
    } else {
        banner.style.display = 'none';
    }
    document.getElementById('killBtn').disabled = !!data.halted;
}

/**
 * Whether the bot keeps itself running, and why it isn't trading if something is wrong
 */
function updateAutomation(data) {
    const line = document.getElementById('automationText');
    if (!line) return;
    const on = (data.automation || {}).enabled;
    let text = on ? 'Trades automatically' : '';
    if (data.error && !data.running && !data.halted) {
        text = data.error + (on ? ' · trying again by itself' : '');
    }
    line.textContent = text;
}

/**
 * Simulated portfolio the bot trades in PAPER mode
 */
function updatePaperCard(paper) {
    const big = document.getElementById('paperEquity');
    const sub = document.getElementById('paperSub');
    if (!paper || !paper.initialized) {
        big.textContent = '–';
        sub.textContent = 'Starts when the bot first runs';
        return;
    }
    big.textContent = formatMoney(paper.equity);
    const held = Object.entries(paper.positions || {})
        .map(([s, p]) => `${s} ×${p.shares}`)
        .join(', ');
    const ret = (paper.return_pct * 100).toFixed(2) + '%';
    sub.innerHTML =
        `<span class="${paper.pnl >= 0 ? 'positive' : 'negative'}">${paper.pnl >= 0 ? '+' : ''}${escapeHtml(ret)}</span>` +
        ` · cash ${escapeHtml(formatMoney(paper.cash))}` +
        (held ? ` · ${escapeHtml(held)}` : '');
}

/**
 * Plain-language explanation of what would trigger the next trade
 */
function signalHint(data, stock) {
    const t = (data.triggers || {})[stock];
    const reason = (data.decisions || {})[stock];
    if (!t) return '';
    if (t.prices_collected < t.needed) {
        return `Collecting prices ${t.prices_collected}/${t.needed}`;
    }
    // In paper mode the bot's position is the simulated one, not the real account's
    const held =
        data.mode === 'PAPER'
            ? !!((data.paper || {}).positions || {})[stock]
            : ((data.holdings_info || {})[stock] || {}).quantity > 0;
    let hint = held
        ? t.hint_sell || `Sells above ${formatMoney(t.sell_above)}`
        : t.hint_buy || `Buys below ${formatMoney(t.buy_below)}`;
    if (reason && !['Holding', 'No signal'].includes(reason)) hint += ' · ' + reason;
    return hint;
}

/**
 * Render the holdings table
 */
function updateHoldingsTable(data) {
    const container = document.getElementById('holdingsTable');
    const holdings = data.holdings_info || {};

    // Show stocks that either have holdings or are configured to monitor
    const stocks = Object.keys(holdings).filter((s) => holdings[s].quantity > 0 || holdings[s].configured);

    if (stocks.length === 0) {
        container.innerHTML = '<div class="empty-state">No holdings</div>';
        return;
    }

    // Build table HTML
    let html = `<table>
        <thead>
            <tr>
                <th>Symbol</th>
                <th>Shares</th>
                <th>Avg Price</th>
                <th>Current</th>
                <th>Equity</th>
                <th>P/L %</th>
                <th>Signal</th>
                <th>Indicator</th>
                <th>Ratio</th>
            </tr>
        </thead>
        <tbody>`;

    stocks.forEach((stock) => {
        const info = holdings[stock] || {};
        const price = data.prices ? data.prices[stock] : 0;
        const signal = data.signals ? data.signals[stock] : '';
        const sma = data.sma_values ? data.sma_values[stock] : 0;
        const indicator = ((data.triggers || {})[stock] || {}).indicator || (sma ? 'SMA ' + formatMoney(sma) : '-');
        const ratio = data.ratios ? data.ratios[stock] : 1;
        const pctClass = info.percent_change >= 0 ? 'positive' : 'negative';

        html += `<tr>
            <td><strong>${stock}</strong></td>
            <td>${info.quantity || 0}</td>
            <td>${formatMoney(info.avg_price)}</td>
            <td>${formatMoney(price)}</td>
            <td>${formatMoney(info.equity)}</td>
            <td class="${pctClass}">${formatPercent(info.percent_change)}</td>
            <td class="${getSignalClass(signal)}">${signal || '-'}<span class="signal-hint">${escapeHtml(signalHint(data, stock))}</span></td>
            <td>${escapeHtml(indicator)}</td>
            <td>${ratio ? ratio.toFixed(4) : '-'}</td>
        </tr>`;
    });

    html += '</tbody></table>';
    container.innerHTML = html;
}

/**
 * Render the options table
 */
function updateOptionsTable(options) {
    const container = document.getElementById('optionsTable');

    if (!options || options.length === 0) {
        container.innerHTML = '<div class="empty-state">No options positions</div>';
        return;
    }

    let html = `<table>
        <thead>
            <tr>
                <th>Symbol</th>
                <th>Type</th>
                <th>Strike</th>
                <th>Expiration</th>
                <th>Qty</th>
                <th>Avg Price</th>
                <th>Current</th>
                <th>Value</th>
                <th>P/L %</th>
            </tr>
        </thead>
        <tbody>`;

    options.forEach((opt) => {
        const pctClass = opt.percent_change >= 0 ? 'positive' : 'negative';
        const typeClass = opt.type === 'CALL' ? 'signal-buy' : 'signal-sell';

        html += `<tr>
            <td><strong>${opt.symbol}</strong></td>
            <td class="${typeClass}">${opt.type}</td>
            <td>${formatMoney(opt.strike)}</td>
            <td>${opt.expiration}</td>
            <td>${opt.quantity}</td>
            <td>${formatMoney(opt.avg_price)}</td>
            <td>${formatMoney(opt.current_price)}</td>
            <td>${formatMoney(opt.equity)}</td>
            <td class="${pctClass}">${formatPercent(opt.percent_change)}</td>
        </tr>`;
    });

    html += '</tbody></table>';
    container.innerHTML = html;
}

/**
 * Render the trade log
 */
function updateTradeLog(logs) {
    const container = document.getElementById('tradeLog');

    if (!logs || logs.length === 0) {
        container.innerHTML = '<div class="empty-state">No trades yet</div>';
        return;
    }

    let html = '';
    logs.forEach((log) => {
        const logClass = log.action === 'BUY' ? 'log-buy' : 'log-sell';
        html += `<div class="log-entry ${logClass}">
            <span><strong>${escapeHtml(log.stock)}</strong> ${escapeHtml(log.action)} ${escapeHtml(log.shares)} @ ${formatMoney(log.price)}</span>
            <span class="log-time">${escapeHtml(log.time)}</span>
        </div>`;
    });

    container.innerHTML = html;
}

/**
 * Start the trading bot
 */
async function startBot() {
    const real = document.getElementById('modeBadge').textContent.trim() === 'LIVE';
    if (real && !confirm('Start trading your real account? The bot will place real orders until you press Stop.'))
        return;
    try {
        const response = await fetch('/api/bot/start', { method: 'POST' });
        const data = await response.json();
        if (data.success) {
            fetchStatus(); // Refresh dashboard
        } else {
            alert(data.message || 'Failed to start bot');
        }
    } catch (e) {
        console.error('Error starting bot:', e);
        alert('Error starting bot');
    }
}

/**
 * Stop the trading bot
 */
async function killSwitch() {
    if (!confirm('Kill switch: stop the bot and keep it stopped, even after restarts, until you press Resume?')) return;
    try {
        const response = await fetch('/api/bot/halt', { method: 'POST' });
        const data = await response.json();
        if (!data.success) alert(data.message || 'Failed to halt trading');
        setTimeout(fetchStatus, 1000);
    } catch {
        alert('Error halting trading');
    }
}

async function resumeTrading() {
    if (!confirm('Clear the halt? The bot stays stopped until you press Start.')) return;
    try {
        const response = await fetch('/api/bot/resume', { method: 'POST' });
        const data = await response.json();
        if (!data.success) alert(data.message || 'Failed to resume');
        fetchStatus();
    } catch {
        alert('Error resuming');
    }
}

function escapeHtml(text) {
    return String(text).replace(
        /[&<>"']/g,
        (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]
    );
}

async function stopBot() {
    try {
        const response = await fetch('/api/bot/stop', { method: 'POST' });
        const data = await response.json();
        if (data.success) {
            setTimeout(fetchStatus, 1000); // Refresh after 1 second
        } else {
            alert(data.message || 'Failed to stop bot');
        }
    } catch (e) {
        console.error('Error stopping bot:', e);
        alert('Error stopping bot');
    }
}

/**
 * Manually refresh data from Robinhood
 */
async function refreshData() {
    const btn = document.querySelector('.btn-refresh');
    btn.textContent = 'Refreshing…';
    btn.disabled = true;

    try {
        const response = await fetch('/api/refresh');
        const data = await response.json();

        if (response.status === 401 && data.needs_auth) {
            // Show auth required message
            showMfaError(data.error);
        } else if (data.success === false) {
            console.error('Refresh failed:', data.error);
        } else {
            // Success - update dashboard
            await fetchStatus();
            hideMfaError();
        }
    } catch (e) {
        console.error('Error refreshing:', e);
    } finally {
        btn.textContent = 'Refresh';
        btn.disabled = false;
    }
}

/**
 * Show MFA required error banner
 */
function showMfaError(_message) {
    let banner = document.getElementById('mfaBanner');
    if (!banner) {
        banner = document.createElement('div');
        banner.id = 'mfaBanner';
        banner.className = 'connect-banner';
        banner.innerHTML = `
            <h2>Connect Robinhood to see your account</h2>
            <p>You need to authenticate with Robinhood to view your portfolio.</p>
            <a href="/auth-robinhood" class="connect-banner__button">Connect Robinhood</a>
            <p class="connect-banner__note">You'll approve the login on your phone - no codes needed!</p>
        `;
        document.querySelector('.container').insertBefore(banner, document.querySelector('.grid'));
    }
}

/**
 * Hide MFA error banner
 */
function hideMfaError() {
    const banner = document.getElementById('mfaBanner');
    if (banner) banner.remove();
}

/**
 * Logout and redirect to login page
 */
// Initial load: show local status (market, badges, paper portfolio) right away,
// then refresh account data from Robinhood
fetchStatus();
refreshData();

// Auto-refresh every 30 seconds
setInterval(() => {
    if (autoRefresh) fetchStatus();
}, refreshInterval);

// Register Service Worker for PWA
if ('serviceWorker' in navigator) {
    navigator.serviceWorker
        .register('/sw.js')
        .then(() => console.info('Service Worker registered'))
        .catch((err) => console.warn('Service Worker registration failed:', err));
}

// Closing or leaving this page doesn't stop the server: the bot keeps trading in the
// background. Stop it with Ctrl+C or by closing its console window.
