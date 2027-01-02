/* exported drawPrices */
// Functions above are called from data-click/data-submit/data-change in the page (static/js/actions.js).
/* global drawSeries, shareText */
// Those come from static/js/charts.js and site.js.

const symbol = document.getElementById('symbolPage').dataset.symbol;
const byId = (id) => document.getElementById(id);
const money = (v) =>
    v == null
        ? '–'
        : (v < 0 ? '-$' : '$') +
          Math.abs(v).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const shareCount = (n) => `${shareText(n)} share${n === 1 ? '' : 's'}`;
const easternTime = (ts) =>
    new Date(ts).toLocaleString('en-US', {
        timeZone: 'America/New_York',
        month: 'short',
        day: 'numeric',
        year: 'numeric',
        hour: 'numeric',
        minute: '2-digit'
    }) + ' ET';

function setTile(id, value, sub, cls) {
    byId(id).textContent = value;
    byId(id).className = 'value ' + (cls || '');
    byId(id + 'Sub').textContent = sub || '';
}
const signed = (v) => (v > 0 ? 'positive' : v < 0 ? 'negative' : '');

function levelText(level) {
    const verb = level.side === 'BUY' ? 'Buys below' : level.rule === 'Stop-loss' ? 'Sells at or below' : 'Sells above';
    const distance = level.change
        ? `the price has to ${level.change > 0 ? 'rise' : 'fall'} ${(Math.abs(level.change) * 100).toFixed(2)}%`
        : 'reached at the last price seen';
    return `${verb} ${money(level.price)} (${level.rule}): ${distance}`;
}

function showNext(data) {
    const trigger = data.trigger;
    const lines = data.levels.map(levelText);
    const collecting = trigger && trigger.prices_collected < trigger.needed;
    // Strategies without a price level (RSI, crossover, MACD) say it in words
    const hint = trigger && !collecting && (data.position ? trigger.hint_sell : trigger.hint_buy);
    if (hint && !(data.position ? trigger.sell_above : trigger.buy_below)) lines.push(hint);
    byId('levels').replaceChildren(
        ...lines.map((line) => {
            const item = document.createElement('li');
            item.textContent = line;
            return item;
        })
    );

    let text = data.decision ? `At the last check: ${data.decision}.` : '';
    if (collecting) text = `Collecting prices: ${trigger.prices_collected} of ${trigger.needed}.`;
    else if (!trigger) text = "The strategy's levels appear after the bot's next check of this stock.";
    if (!data.watched) {
        text = data.position
            ? "This stock is no longer on your list. The bot sells it by your rules, but won't buy more."
            : 'This stock is not on your list, so the bot does not trade it.';
        if (!data.position) byId('levels').replaceChildren();
    }
    byId('nextText').textContent = text;
    byId('nextNote').textContent =
        (data.last_check ? `Last check: ${easternTime(data.last_check)}. ` : '') +
        (data.running ? '' : 'The bot is not running, so nothing will be bought or sold.');
}

function cell(row, text, cls) {
    const td = row.insertCell();
    td.textContent = text;
    if (cls) td.className = cls;
}

function showTrades(data) {
    const body = byId('trades');
    body.replaceChildren();
    byId('tradesNote').textContent =
        data.trades_total > data.trades.length ? `The newest ${data.trades.length} of ${data.trades_total}.` : '';
    for (const trade of data.trades) {
        const row = body.insertRow();
        cell(row, easternTime(trade.ts).replace(' ET', ''));
        cell(row, trade.side, `side-${trade.side}`);
        cell(row, shareText(trade.shares));
        cell(row, money(trade.price));
        cell(row, money(trade.pnl), signed(trade.pnl));
        cell(row, trade.reason, 'reason');
    }
    if (!data.trades.length) {
        cell(body.insertRow(), `The bot has not traded ${symbol} yet.`, 'empty');
        body.rows[0].cells[0].colSpan = 6;
    }
}

function showProblem(message) {
    byId('problem').textContent = message;
    byId('problem').hidden = false;
    byId('details').hidden = true;
}

async function load() {
    let data;
    try {
        const response = await fetch(`/api/symbol/${encodeURIComponent(symbol)}`);
        data = await response.json();
        if (response.status === 404) return showProblem(data.message);
        if (!response.ok) throw new Error(response.status);
    } catch {
        return showProblem(`Couldn't load ${symbol}. Are you still logged in?`);
    }
    const position = data.position;
    setTile(
        'price',
        data.price ? money(data.price.price) : '–',
        data.price ? easternTime(data.price.ts) : 'None saved'
    );
    setTile(
        'held',
        position ? shareCount(position.shares) : 'None',
        position ? `Average cost ${money(position.avg_cost)}` : ''
    );
    byId('openPnl').textContent = money(position && position.pnl);
    byId('openPnl').className = 'value ' + signed(position && position.pnl);
    byId('openSub').textContent = position && position.value != null ? `Worth ${money(position.value)}` : '';
    setTile(
        'realized',
        money(data.realized_pnl),
        data.closed_total ? `${data.wins} of ${data.closed_total} closed trades made money` : 'No closed trades',
        signed(data.realized_pnl)
    );
    showNext(data);
    showTrades(data);
}

let prices = null;
function drawPrices() {
    if (!prices) return;
    const days = Number(byId('days').value);
    const points = days ? prices.points.slice(-days) : prices.points;
    byId('chartArea').hidden = points.length < 2;
    byId('chartNote').textContent =
        prices.message || (points.length < 2 ? 'Not enough daily prices to draw a chart yet.' : '');
    if (points.length < 2) return;
    const marks = prices.marks.map((mark) => ({
        day: mark.day,
        value: mark.price,
        kind: mark.side === 'BUY' ? 'buy' : 'sell',
        text:
            `${mark.side === 'BUY' ? 'bought' : 'sold'} ${shareCount(mark.shares)} at ${money(mark.price)}` +
            (mark.trades > 1 ? ` on average, ${mark.trades} trades` : '')
    }));
    drawSeries(
        byId('priceChart'),
        points,
        [['price', 'Closing price']],
        money,
        byId('priceLegend'),
        byId('priceReadout'),
        marks
    );
}

/** Prices may have to come from Robinhood first, so they load after everything else. */
async function loadPrices() {
    try {
        const response = await fetch(`/api/symbol/${encodeURIComponent(symbol)}/prices`);
        if (!response.ok) throw new Error(response.status);
        prices = await response.json();
        drawPrices();
    } catch {
        byId('chartNote').textContent = "Couldn't load the prices.";
    }
}

let resizeTimer;
window.addEventListener('resize', () => {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(drawPrices, 150);
});
load();
loadPrices();
setInterval(load, 30000);
