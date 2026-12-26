/* global showChanges */
/* exported applySelectedStrategy, selectStrategy */
// Functions above are called from data-click/data-submit/data-change in the page (static/js/actions.js).

let selectedStrategy = null;

function cardName(key) {
    return document.querySelector(`#card-${key} .strategy-title`).textContent;
}

function openDashboard() {
    window.location.href = '/';
}

function showChange(id, percent) {
    const el = document.getElementById(id);
    el.textContent = (percent >= 0 ? '+' : '') + percent.toFixed(2) + '%';
    el.className = 'metric-value ' + (percent >= 0 ? 'positive' : 'negative');
}

// Slow: asks Robinhood
async function fetchMarketCondition() {
    const title = document.getElementById('marketCondition');
    try {
        const market = await (await fetch('/api/market-condition')).json();
        if (market.error) {
            title.textContent = "Today's market could not be read, so there is no suggestion";
            return;
        }
        title.textContent = `Today's market looks like: ${cardName(market.condition)}`;
        document.getElementById('marketMetrics').hidden = false;
        showChange('spyChange', market.spy_change || 0);
        showChange('weeklyChange', market.weekly_change || 0);
        document.getElementById('vixLevel').textContent =
            market.vix_level > 25 ? 'High' : market.vix_level < 15 ? 'Low' : 'Normal';
        document.getElementById('confidence').textContent = market.confidence + '%';

        const card = document.getElementById('card-' + market.condition);
        card.classList.add('recommended');
        card.querySelector('.recommended-badge').hidden = false;
    } catch (e) {
        console.error('Error fetching market condition:', e);
        title.textContent = "Today's market could not be read, so there is no suggestion";
    }
}

// Choose a card and list what it would change
async function selectStrategy(key) {
    document.querySelectorAll('.strategy-card').forEach((card) => {
        card.classList.toggle('selected', card.id === 'card-' + key);
    });
    selectedStrategy = key;

    const apply = document.getElementById('applyBtn');
    apply.disabled = true; // until the changes are on screen
    if (await showChanges(`${cardName(key)} would change`, { preset: key })) {
        apply.disabled = false;
        apply.scrollIntoView({ block: 'nearest' });
    }
}

async function applySelectedStrategy() {
    if (!selectedStrategy) return;
    const btn = document.getElementById('applyBtn');
    btn.disabled = true;
    btn.textContent = 'Applying…';
    let message;
    try {
        const response = await fetch('/api/apply-strategy', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ strategy: selectedStrategy })
        });
        const result = await response.json();
        if (result.success) {
            openDashboard();
            return;
        }
        message = result.message;
    } catch (e) {
        console.error('Error:', e);
    }
    alert(message || 'Could not apply the strategy. Try again.');
    btn.disabled = false;
    btn.textContent = 'Apply this preset';
}

fetchMarketCondition();
