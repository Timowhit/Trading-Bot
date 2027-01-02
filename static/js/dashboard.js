/* exported addStockIdea, ignoreStockIdea, killSwitch, refreshData, resumeBuying, resumeTrading, startBot, stopBot */
// Functions above are called from data-click/data-submit/data-change in the page (static/js/actions.js).
/* global drawEquity, el, shareText, symbolLink */
// Those come from static/js/charts.js and site.js.

/* ============================================================
   JAVASCRIPT - Dashboard functionality
   ============================================================ */

// Auto-refresh settings
const autoRefresh = true;
const refreshInterval = 30000; // 30 seconds
const chartInterval = 300000; // 5 minutes: the curve moves slowly and is a bigger download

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
        if (response.status === 401) {
            showNotice('status', 'You were logged out. Log in again to see current numbers.');
            return;
        }
        if (!response.ok) throw new Error('HTTP ' + response.status);
        updateDashboard(await response.json());
        showNotice('status', '');
    } catch (e) {
        console.error('Error fetching status:', e);
        showNotice(
            'status',
            "Can't reach the bot. The numbers below may be out of date. Trying again every 30 seconds."
        );
    }
}

// One line per problem (status or account refresh), so clearing one doesn't hide the other
const notices = { status: '', account: '' };

function showNotice(source, message) {
    notices[source] = message;
    const banner = document.getElementById('staleBanner');
    const text = [notices.status, notices.account].filter(Boolean).join(' ');
    if (banner.textContent !== text) banner.textContent = text;
    banner.hidden = !text;
}

/**
 * Update all dashboard elements with new data
 */
function updateDashboard(data) {
    // Update status badge and button states
    const badge = document.getElementById('statusBadge');
    const startBtn = document.getElementById('startBtn');
    const stopBtn = document.getElementById('stopBtn');

    const status = data.running ? 'running' : data.halted ? 'halted' : 'stopped';
    // Announced by screen readers, so it's only rewritten when it changes
    if (badge.textContent !== `Bot is ${status}`) badge.textContent = `Bot is ${status}`;
    startBtn.disabled = status !== 'stopped';
    stopBtn.disabled = status !== 'running';

    updateMode(data.mode);
    updateMarketLine(data);
    updateAutomation(data);
    updatePaperCard(data.paper);
    updateLogin(data.robinhood_login);

    // Update summary cards
    const hasAccount = !!data.last_update; // before the first refresh the zeros aren't real balances
    document.getElementById('equity').textContent = hasAccount ? formatMoney(data.equity) : '–';
    document.getElementById('cash').textContent = hasAccount ? formatMoney(data.cash) : '–';

    // Count active positions (stocks + options)
    let posCount = 0;
    if (data.holdings_info) {
        posCount = Object.values(data.holdings_info).filter((h) => h.quantity > 0).length;
    }
    posCount += (data.options || []).length;
    document.getElementById('positionCount').textContent = hasAccount ? posCount : '–';

    // Update tables
    updateHoldingsTable(data);
    updateOptionsTable(data.options || []);
    updateTradeLog(data.trade_log || []);

    // Update timestamp
    document.getElementById('lastUpdate').textContent = data.last_update || 'never';
}

/**
 * Paper or real account: badge, sentence, and the page accent (theme.css, [data-mode])
 */
function updateMode(mode) {
    const live = mode === 'LIVE';
    document.documentElement.dataset.mode = live ? 'LIVE' : 'PAPER';
    const badge = document.getElementById('modeBadge');
    badge.textContent = live ? 'Real account' : 'Paper';
    badge.className = 'mode-badge ' + (live ? 'mode-live' : 'mode-paper');
    badge.title = live
        ? 'Real orders are being placed with Robinhood.'
        : 'Orders are simulated and logged only. No real trades are placed.';
    document.getElementById('modeLine').textContent = live
        ? 'The bot trades your real Robinhood account.'
        : 'The bot trades paper money. No orders reach Robinhood.';

    // The equity curve belongs to the account being traded, so it moves to that card
    const chart = document.getElementById('equityChart');
    const card = document.querySelector(live ? '.account--real' : '.account--paper');
    if (chart.parentElement !== card) {
        card.append(chart);
        chart.setAttribute('aria-label', (live ? 'Robinhood account' : 'Paper portfolio') + ' value over time');
        fetchEquityCurve();
    }
}

/**
 * Market status, PDT counter, last tick, halt and pause banners
 */
function updateMarketLine(data) {
    const m = data.market || {};
    document.getElementById('marketDot').className = 'market-dot ' + (m.open ? 'open' : 'closed');
    let text;
    const swing = data.timeframe === 'swing';
    const time = (d) => d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
    if (m.open && swing) {
        const decides = m.closes_at ? new Date(new Date(m.closes_at) - (data.swing_lead_minutes || 15) * 60000) : null;
        const done = data.swing && data.swing.decided_today;
        text =
            `Market open · ${data.style} · ` +
            (done ? "today's decision is done" : decides ? 'decides at ' + time(decides) : 'decides near the close');
    } else if (m.open) {
        const closes = m.closes_at ? time(new Date(m.closes_at)) : '';
        text = 'Market open' + (closes ? ' · bot stops at ' + closes : '') + (m.early_close ? ' (early close)' : '');
    } else {
        text =
            'Market closed · ' +
            (m.reason || '') +
            (m.next_open_label ? ' · next window ' + m.next_open_label : '') +
            (swing ? ` · ${data.style}` : '');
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
    }
    banner.hidden = !data.halted;
    const paused = data.buying_paused;
    if (paused) {
        document.getElementById('pauseReason').textContent =
            `${paused.reason} Paused since ${new Date(paused.at).toLocaleString()}.`;
    }
    document.getElementById('pauseBanner').hidden = !paused;
    // One that could not be saved can be pressed again
    document.getElementById('killBtn').disabled = !!data.halted && !data.halted.unsaved;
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
        .map(([s, p]) => `${s} ×${shareText(p.shares)}`)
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
 * Price track for one stock: buy zone, hold zone, sell zone and a marker at the current price.
 * Only strategies with price triggers (SMA, Bollinger) have one.
 */
function drawBand(svg, price, buyBelow, sellAbove) {
    const width = 190;
    const barY = 6;
    const barHeight = 6;
    // The hold zone fills the middle; a price far outside it sits at the end of the track
    const left = 60;
    const right = width - 60;
    const at = left + ((price - buyBelow) / (sellAbove - buyBelow)) * (right - left);
    const x = Math.max(4, Math.min(width - 4, at));
    svg.setAttribute('viewBox', `0 0 ${width} 34`);
    svg.setAttribute('role', 'img');
    svg.setAttribute(
        'aria-label',
        `Price ${formatMoney(price)}, buy trigger ${formatMoney(buyBelow)}, sell trigger ${formatMoney(sellAbove)}`
    );
    el('rect', { x: 0, y: barY, width: left - 2, height: barHeight, class: 'band__buy' }, svg);
    el('rect', { x: left, y: barY, width: right - left, height: barHeight, class: 'band__hold' }, svg);
    el('rect', { x: right + 2, y: barY, width: width - right - 2, height: barHeight, class: 'band__sell' }, svg);
    el('rect', { x: x - 4, y: 1, width: 8, height: 16, rx: 2, class: 'band__price' }, svg);
    el('text', { x: left, y: 31, 'text-anchor': 'middle' }, svg, formatMoney(buyBelow));
    el('text', { x: right, y: 31, 'text-anchor': 'middle' }, svg, formatMoney(sellAbove));
}

/**
 * Render the watchlist: what the bot sees for each stock, then what the real account holds
 */
function updateHoldingsTable(data) {
    const container = document.getElementById('holdingsTable');
    const holdings = data.holdings_info || {};

    // Show stocks that either have holdings or are configured to monitor
    const stocks = Object.keys(holdings).filter((s) => holdings[s].quantity > 0 || holdings[s].configured);

    if (stocks.length === 0) {
        container.innerHTML =
            '<p class="empty-state">Prices and signals appear here once Robinhood is connected. Choose the stocks to watch in <a href="/settings">Settings</a>.</p>';
        return;
    }

    const rows = stocks.map((stock) => {
        const info = holdings[stock] || {};
        const price = (data.prices || {})[stock];
        const signal = (data.signals || {})[stock] || '';
        const sma = (data.sma_values || {})[stock];
        const trigger = (data.triggers || {})[stock] || {};
        const indicator = trigger.indicator || (sma ? 'SMA ' + formatMoney(sma) : '–');
        const ratio = (data.ratios || {})[stock];
        const held = info.quantity > 0;
        const pctClass = info.percent_change >= 0 ? 'positive' : 'negative';

        return `<tr>
            <td class="symbol">${symbolLink(stock)}</td>
            <td class="num" data-label="Price">${price ? formatMoney(price) : '–'}</td>
            <td class="cell-wide" data-label="Buy and sell triggers">${
                hasBand(price, trigger) ? `<svg class="band" data-stock="${escapeHtml(stock)}"></svg>` : '–'
            }</td>
            <td class="cell-wide" data-label="Signal"><span class="${getSignalClass(signal)}">${escapeHtml(signalWord(signal))}</span><span class="signal-hint">${escapeHtml(signalHint(data, stock))}</span></td>
            <td data-label="Indicator">${escapeHtml(indicator)}</td>
            <td class="num" data-label="Price / average">${ratio ? ratio.toFixed(4) : '–'}</td>
            <td class="num ${held ? '' : 'cell-empty'}" data-label="Shares held">${held ? escapeHtml(info.quantity) : '–'}</td>
            <td class="num ${held ? '' : 'cell-empty'}" data-label="Average cost">${held ? formatMoney(info.avg_price) : '–'}</td>
            <td class="num ${held ? '' : 'cell-empty'}" data-label="Value">${held ? formatMoney(info.equity) : '–'}</td>
            <td class="num ${held ? pctClass : 'cell-empty'}" data-label="P/L">${held ? formatPercent(info.percent_change) : '–'}</td>
        </tr>`;
    });

    container.innerHTML = `<div class="table-wrap" role="region" aria-label="Watchlist table" tabindex="0"><table>
        <thead>
            <tr>
                <td colspan="6"></td>
                <th colspan="4" scope="colgroup" class="group num">In your Robinhood account</th>
            </tr>
            <tr>
                <th scope="col">Stock</th>
                <th scope="col" class="num">Price</th>
                <th scope="col">Buy and sell triggers</th>
                <th scope="col">Signal</th>
                <th scope="col">Indicator</th>
                <th scope="col" class="num">Price / average</th>
                <th scope="col" class="num">Shares</th>
                <th scope="col" class="num">Average cost</th>
                <th scope="col" class="num">Value</th>
                <th scope="col" class="num">P/L</th>
            </tr>
        </thead>
        <tbody>${rows.join('')}</tbody>
    </table></div>`;

    container.querySelectorAll('.band').forEach((svg) => {
        const { buy_below: buyBelow, sell_above: sellAbove } = data.triggers[svg.dataset.stock];
        drawBand(svg, data.prices[svg.dataset.stock], buyBelow, sellAbove);
    });
}

function hasBand(price, trigger) {
    return price > 0 && trigger.buy_below > 0 && trigger.sell_above > trigger.buy_below;
}

function signalWord(signal) {
    return signal ? signal[0].toUpperCase() + signal.slice(1).toLowerCase() : '–';
}

/**
 * Render the options table
 */
function updateOptionsTable(options) {
    const container = document.getElementById('optionsTable');
    const none = !options || options.length === 0;
    document.getElementById('optionsCard').hidden = none; // most owners hold none

    if (none) {
        container.innerHTML = '<p class="empty-state">No options positions</p>';
        return;
    }

    const rows = options.map((opt) => {
        const pctClass = opt.percent_change >= 0 ? 'positive' : 'negative';
        return `<tr>
            <td class="symbol">${escapeHtml(opt.symbol)}</td>
            <td data-label="Contract">${escapeHtml(signalWord(opt.type))} ${formatMoney(opt.strike)}</td>
            <td class="nowrap" data-label="Expires">${escapeHtml(opt.expiration)}</td>
            <td class="num" data-label="Quantity">${escapeHtml(opt.quantity)}</td>
            <td class="num" data-label="Average price">${formatMoney(opt.avg_price)}</td>
            <td class="num" data-label="Price">${formatMoney(opt.current_price)}</td>
            <td class="num" data-label="Value">${formatMoney(opt.equity)}</td>
            <td class="num ${pctClass}" data-label="P/L">${formatPercent(opt.percent_change)}</td>
        </tr>`;
    });

    container.innerHTML = `<div class="table-wrap" role="region" aria-label="Options table" tabindex="0"><table>
        <thead>
            <tr>
                <th scope="col">Stock</th>
                <th scope="col">Contract</th>
                <th scope="col">Expires</th>
                <th scope="col" class="num">Quantity</th>
                <th scope="col" class="num">Avg price</th>
                <th scope="col" class="num">Price</th>
                <th scope="col" class="num">Value</th>
                <th scope="col" class="num">P/L</th>
            </tr>
        </thead>
        <tbody>${rows.join('')}</tbody>
    </table></div>`;
}

/**
 * Render the latest trades (since the app started; the Trades page has all of them)
 */
function updateTradeLog(logs) {
    const container = document.getElementById('tradeLog');

    if (!logs || logs.length === 0) {
        container.innerHTML = '<p class="empty-state">No trades since the app started</p>';
        return;
    }

    container.innerHTML = logs
        .map(
            (log) => `<div class="log-entry">
            <span class="${getSignalClass(log.action)}">${escapeHtml(signalWord(log.action))}</span>
            <span><span class="symbol">${escapeHtml(log.stock)}</span> ${shareText(log.shares)} at ${formatMoney(log.price)}</span>
            <span class="log-time">${escapeHtml(log.time)}</span>
        </div>`
        )
        .join('');
}

/**
 * Paper equity curve, the same data as the performance page
 */
let equityHistory = null;

async function fetchEquityCurve() {
    try {
        const response = await fetch('/api/performance?days=0');
        if (!response.ok) throw new Error('HTTP ' + response.status);
        const data = await response.json();
        equityHistory = {
            points: data.equity_curve,
            baseline: data.mode === 'LIVE' ? null : data.stats.starting_value
        };
        drawCurve();
    } catch (e) {
        console.error('Error fetching the equity curve:', e);
    }
}

function drawCurve() {
    if (!equityHistory) return;
    const svg = document.getElementById('equityChart');
    // An empty chart would only repeat the line above it
    svg.classList.toggle('chart--empty', equityHistory.points.length < 2);
    if (equityHistory.points.length >= 2) drawEquity(svg, equityHistory.points, equityHistory.baseline);
}

/**
 * What the owner could do next. Extra help only: if it can't be loaded, the card stays as it is.
 */
async function fetchNextSteps() {
    try {
        const response = await fetch('/api/next-steps');
        if (!response.ok) throw new Error('HTTP ' + response.status);
        const { steps } = await response.json();
        document.getElementById('nextStepsList').replaceChildren(
            ...steps.map((step) => {
                const item = document.createElement('li');
                const title = document.createElement('strong');
                title.textContent = step.title;
                const text = document.createElement('p');
                text.textContent = step.text;
                const link = document.createElement('a');
                link.href = step.href;
                link.textContent = step.action;
                item.append(title, text, link);
                return item;
            })
        );
        document.getElementById('nextSteps').hidden = !steps.length;
    } catch (e) {
        console.error('Error fetching the suggested next steps:', e);
    }
}

let stockIdea = null;

/**
 * One stock or fund to add, or nothing. When a new search is due it runs in the background and
 * the card appears on a later visit or refresh.
 */
async function fetchStockIdea() {
    try {
        const response = await fetch('/api/stock-idea');
        if (!response.ok) throw new Error('HTTP ' + response.status);
        const { idea, due } = await response.json();
        stockIdea = idea;
        document.getElementById('stockIdea').hidden = !idea;
        if (idea) {
            const title = `A ${idea.kind} to consider: ${idea.symbol}, ${idea.name}`;
            document.getElementById('stockIdeaTitle').textContent = title;
            document.getElementById('stockIdeaReasons').replaceChildren(
                ...idea.reasons.map((reason) => {
                    const item = document.createElement('li');
                    const text = document.createElement('p');
                    text.textContent = reason;
                    item.append(text);
                    return item;
                })
            );
            document.getElementById('stockIdeaAdd').setAttribute('aria-label', `Add ${idea.symbol} to your list`);
            document.getElementById('stockIdeaIgnore').setAttribute('aria-label', `Ignore ${idea.symbol}`);
        }
        if (due) await fetch('/api/stock-idea/look', { method: 'POST' });
    } catch (e) {
        console.error('Error fetching the suggested stock:', e);
    }
}

async function answerStockIdea(action) {
    const note = document.getElementById('stockIdeaNote');
    const buttons = document.querySelectorAll('#stockIdea button');
    if (!stockIdea) return;
    buttons.forEach((button) => (button.disabled = true));
    try {
        const response = await fetch('/api/stock-idea', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ symbol: stockIdea.symbol, action })
        });
        const data = await response.json();
        note.textContent = data.message || 'Something went wrong. Try again.';
        await fetchStockIdea();
    } catch {
        note.textContent = "Couldn't reach the bot. Try again.";
    } finally {
        buttons.forEach((button) => (button.disabled = false));
    }
}

function addStockIdea() {
    const real = document.documentElement.dataset.mode === 'LIVE';
    if (real && !confirm(`Add ${stockIdea.symbol}? The bot may then buy it with real money.`)) return;
    answerStockIdea('add');
}

function ignoreStockIdea() {
    answerStockIdea('ignore');
}

/**
 * Start the trading bot
 */
async function startBot() {
    const real = document.documentElement.dataset.mode === 'LIVE';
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
 * Stop the bot and keep it stopped until Resume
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

async function resumeBuying() {
    if (!confirm('Let the bot buy again? The next fall is measured from the value the portfolio has now.')) return;
    try {
        const response = await fetch('/api/bot/resume-buying', { method: 'POST' });
        const data = await response.json();
        if (!data.success) alert(data.message || 'Failed to resume buying');
        fetchStatus();
    } catch {
        alert('Error resuming buying');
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
    const btn = document.getElementById('refreshBtn');
    btn.textContent = 'Refreshing…';
    btn.disabled = true;

    try {
        const response = await fetch('/api/refresh');
        const data = await response.json();

        if (response.status === 401 && data.needs_auth) {
            showConnectPrompt(true);
        } else if (!response.ok || data.success === false) {
            console.error('Refresh failed:', data.error);
            showNotice('account', "Couldn't load your Robinhood account. " + (data.error || 'Try Refresh again.'));
        } else {
            showNotice('account', '');
            showConnectPrompt(false);
            await fetchStatus();
        }
    } catch (e) {
        console.error('Error refreshing:', e);
        showNotice('account', "Couldn't load your Robinhood account. Try Refresh again.");
    } finally {
        btn.textContent = 'Refresh';
        btn.disabled = false;
    }
}

/**
 * When the Robinhood login ends, and a warning a few days before
 */
function updateLogin(login) {
    document.getElementById('loginEnds').hidden = !login;
    document.getElementById('loginBanner').hidden = !login?.ends_soon;
    if (!login) return;
    document.getElementById('loginEndsDate').textContent = (login.exact ? '' : 'About ') + login.ends;
    const text = `It lasts until ${login.exact ? '' : 'about '}${login.ends}. After that the bot can't trade.`;
    const line = document.getElementById('loginBannerText');
    if (line.textContent !== text) line.textContent = text; // announced by screen readers
}

/**
 * Robinhood isn't connected: ask for that where the account's numbers would be
 */
function showConnectPrompt(show) {
    document.getElementById('connectPrompt').hidden = !show;
    if (show) showNotice('account', '');
}

// Initial load: show local status (market, badges, paper portfolio) right away,
// then refresh account data from Robinhood
fetchStatus();
refreshData();
fetchEquityCurve();
fetchNextSteps();
fetchStockIdea();

// Auto-refresh every 30 seconds
setInterval(() => {
    if (autoRefresh) fetchStatus();
}, refreshInterval);
setInterval(fetchEquityCurve, chartInterval);
setInterval(fetchNextSteps, chartInterval);
setInterval(fetchStockIdea, chartInterval);

let resizeTimer;
window.addEventListener('resize', () => {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(drawCurve, 150);
});

// Register Service Worker for PWA
if ('serviceWorker' in navigator) {
    navigator.serviceWorker
        .register('/sw.js')
        .then(() => console.info('Service Worker registered'))
        .catch((err) => console.warn('Service Worker registration failed:', err));
}

// Closing or leaving this page doesn't stop the server: the bot keeps trading in the
// background. Stop it with Ctrl+C or by closing its console window.
