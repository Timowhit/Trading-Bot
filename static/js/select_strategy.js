/* global hideChanges, showChanges */
/* exported applySelectedStrategy, selectStrategy, useSavedStrategy */
// Functions above are called from data-click/data-submit/data-change in the page (static/js/actions.js).

const REDIRECT_SECONDS = 30;

let countdown = REDIRECT_SECONDS;
let countdownInterval;
let selectedStrategy = null;

function cardName(key) {
    return document.querySelector(`#card-${key} .strategy-title`).textContent;
}

function openDashboard() {
    window.location.href = '/?skip_strategy=1';
}

// Without a choice the dashboard opens and the settings stay as they are
function startCountdown() {
    countdownInterval = setInterval(() => {
        countdown--;
        document.getElementById('countdownTimer').textContent = countdown;
        if (countdown <= 0) {
            clearInterval(countdownInterval);
            openDashboard();
        }
    }, 1000);
}

function stopCountdown() {
    clearInterval(countdownInterval);
    document.getElementById('countdownContainer').hidden = true;
}

// Add a card for the settings in use
async function showSavedSettings() {
    try {
        const saved = await (await fetch('/api/settings')).json();
        if (!saved.stocks || !saved.stocks.length) return;
        document.getElementById('savedBtn').hidden = false;
        const more = saved.stocks.length - 5;
        document.getElementById('strategyGrid').insertAdjacentHTML(
            'afterbegin',
            `<div class="strategy-card saved-strategy-card" data-click="selectStrategy" data-arg="saved" id="card-saved">
                <div class="strategy-header"><div class="strategy-title">Your saved strategy</div></div>
                <div class="strategy-desc">Continue with your previously configured settings</div>
                <div class="strategy-details">
                    <div class="detail-row">
                        <span class="detail-label">Buffer</span>
                        <span class="detail-value">${(saved.trading_buffer * 100).toFixed(1)}%</span>
                    </div>
                    <div class="detail-row">
                        <span class="detail-label">SMA</span>
                        <span class="detail-value">${Number(saved.sma_window)} periods</span>
                    </div>
                </div>
                <div class="etf-list"></div>
            </div>`
        );
        const tags = [...saved.stocks.slice(0, 5), ...(more > 0 ? [`+${more}`] : [])];
        for (const text of tags) {
            const tag = document.createElement('span');
            tag.className = 'etf-tag';
            tag.textContent = text;
            document.querySelector('#card-saved .etf-list').append(tag);
        }
    } catch (e) {
        console.error('Error fetching settings:', e);
    }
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
    stopCountdown();
    document.querySelectorAll('.strategy-card').forEach((card) => {
        card.classList.toggle('selected', card.id === 'card-' + key);
    });
    selectedStrategy = key;

    const apply = document.getElementById('applyBtn');
    apply.disabled = true; // until the changes are on screen
    if (key === 'saved') {
        hideChanges();
        apply.disabled = false;
        return;
    }
    if (await showChanges(`${cardName(key)} would change`, { preset: key })) {
        apply.disabled = false;
        apply.scrollIntoView({ block: 'nearest' });
    }
}

function useSavedStrategy() {
    selectStrategy('saved');
    applySelectedStrategy();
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
    btn.textContent = 'Apply selected strategy';
}

startCountdown();
showSavedSettings();
fetchMarketCondition();
