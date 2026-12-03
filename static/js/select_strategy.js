/* exported applySelectedStrategy, selectStrategy, useSavedStrategy */
// Functions above are called from data-click/data-submit/data-change in the page (static/js/actions.js).

let countdown = 30;
let countdownInterval;
let selectedStrategy = null;
let recommendedStrategy = 'stagnant';
let marketData = null;
let savedSettings = null;
let marketDataLoaded = false;

const presets = {
    bullish: {
        name: 'Bullish Growth',
        description: 'Aggressive growth strategy for rising markets',
        icon: '🚀',
        color: '#00c853',
        stocks: ['QQQ', 'VGT', 'SMH', 'XLK', 'SOXX'],
        trading_buffer: 0.025,
        sma_window: 15,
        max_cash_per_stock: 0.3,
        check_interval: 45
    },
    bearish: {
        name: 'Bearish Defense',
        description: 'Defensive strategy for declining markets',
        icon: '🛡️',
        color: '#ff5252',
        stocks: ['SH', 'GLD', 'TLT', 'XLU', 'VPU'],
        trading_buffer: 0.015,
        sma_window: 8,
        max_cash_per_stock: 0.15,
        check_interval: 20
    },
    volatile: {
        name: 'High Volatility',
        description: 'Cautious strategy for turbulent markets',
        icon: '⚡',
        color: '#ff9800',
        stocks: ['SPLV', 'USMV', 'VYM', 'SCHD', 'XLP'],
        trading_buffer: 0.035,
        sma_window: 10,
        max_cash_per_stock: 0.12,
        check_interval: 25
    },
    stagnant: {
        name: 'Sideways Income',
        description: 'Income-focused strategy for flat markets',
        icon: '📊',
        color: '#9c27b0',
        stocks: ['VYM', 'SCHD', 'HDV', 'DVY', 'JEPI'],
        trading_buffer: 0.02,
        sma_window: 12,
        max_cash_per_stock: 0.25,
        check_interval: 60
    },
    recovery: {
        name: 'Market Recovery',
        description: 'Balanced strategy for recovering markets',
        icon: '📈',
        color: '#2196f3',
        stocks: ['VTI', 'SPY', 'IWM', 'XLF', 'VB'],
        trading_buffer: 0.02,
        sma_window: 12,
        max_cash_per_stock: 0.22,
        check_interval: 30
    },
    correction: {
        name: 'Correction Mode',
        description: 'Opportunistic buying during pullbacks',
        icon: '🎯',
        color: '#00bcd4',
        stocks: ['VOO', 'QQQ', 'VTI', 'SCHG', 'VUG'],
        trading_buffer: 0.018,
        sma_window: 10,
        max_cash_per_stock: 0.2,
        check_interval: 25
    }
};

// Render strategy cards IMMEDIATELY (before any API calls)
function renderStrategyCards() {
    const grid = document.getElementById('strategyGrid');
    let html = '';

    // Add saved strategy card if exists
    if (savedSettings && savedSettings.stocks && savedSettings.stocks.length > 0) {
        html += `
            <div class="strategy-card saved-strategy-card" data-click="selectStrategy" data-arg="saved" id="card-saved">
                <div class="strategy-header">
                    <div class="strategy-icon">💾</div>
                    <div class="strategy-title">Your Saved Strategy</div>
                </div>
                <div class="strategy-desc">Continue with your previously configured settings</div>
                <div class="strategy-details">
                    <div class="detail-row">
                        <span class="detail-label">Buffer</span>
                        <span class="detail-value">${(savedSettings.trading_buffer * 100).toFixed(1)}%</span>
                    </div>
                    <div class="detail-row">
                        <span class="detail-label">SMA Window</span>
                        <span class="detail-value">${savedSettings.sma_window} periods</span>
                    </div>
                </div>
                <div class="etf-list">
                    ${savedSettings.stocks
                        .slice(0, 5)
                        .map((s) => `<span class="etf-tag">${s}</span>`)
                        .join('')}
                    ${savedSettings.stocks.length > 5 ? `<span class="etf-tag">+${savedSettings.stocks.length - 5}</span>` : ''}
                </div>
            </div>
        `;
    }

    // Add preset cards
    for (const [key, preset] of Object.entries(presets)) {
        const isRecommended = marketDataLoaded && key === recommendedStrategy;
        html += `
            <div class="strategy-card ${isRecommended ? 'recommended' : ''}"
                 data-click="selectStrategy" data-arg="${key}" id="card-${key}">
                ${isRecommended ? '<div class="recommended-badge">✨ RECOMMENDED</div>' : ''}
                <div class="strategy-header">
                    <div class="strategy-icon">${preset.icon}</div>
                    <div class="strategy-title preset-title--${key}">${preset.name}</div>
                </div>
                <div class="strategy-desc">${preset.description}</div>
                <div class="strategy-details">
                    <div class="detail-row">
                        <span class="detail-label">Buffer</span>
                        <span class="detail-value">${(preset.trading_buffer * 100).toFixed(1)}%</span>
                    </div>
                    <div class="detail-row">
                        <span class="detail-label">SMA</span>
                        <span class="detail-value">${preset.sma_window} periods</span>
                    </div>
                    <div class="detail-row">
                        <span class="detail-label">Max Position</span>
                        <span class="detail-value">${(preset.max_cash_per_stock * 100).toFixed(0)}%</span>
                    </div>
                </div>
                <div class="etf-list">
                    ${preset.stocks.map((s) => `<span class="etf-tag">${s}</span>`).join('')}
                </div>
            </div>
        `;
    }

    grid.innerHTML = html;
}

// Start countdown timer
function startCountdown() {
    countdownInterval = setInterval(() => {
        countdown--;
        document.getElementById('countdownTimer').textContent = countdown;

        if (countdown <= 0) {
            clearInterval(countdownInterval);
            autoSelectRecommended();
        }
    }, 1000);
}

// Stop countdown
function stopCountdown() {
    clearInterval(countdownInterval);
    document.getElementById('countdownContainer').style.display = 'none';
}

// Auto-select recommended strategy
function autoSelectRecommended() {
    selectedStrategy = recommendedStrategy;
    applySelectedStrategy();
}

// Fetch saved settings (fast - just reads JSON)
async function fetchSavedSettings() {
    try {
        const response = await fetch('/api/settings');
        savedSettings = await response.json();

        // Show saved strategy button if exists
        if (savedSettings && savedSettings.stocks && savedSettings.stocks.length > 0) {
            document.getElementById('savedBtn').hidden = false;
        }

        // Re-render cards with saved strategy
        renderStrategyCards();
    } catch (e) {
        console.error('Error fetching settings:', e);
    }
}

// Fetch market condition (slow - makes API calls to Robinhood)
async function fetchMarketCondition() {
    try {
        const response = await fetch('/api/market-condition');
        marketData = await response.json();
        marketDataLoaded = true;

        recommendedStrategy = marketData.condition || 'stagnant';

        // Update UI with market data
        const preset = presets[recommendedStrategy];
        document.getElementById('marketCondition').innerHTML = `${preset.icon} ${preset.name} Market Detected`;
        document.getElementById('marketCondition').style.color = preset.color;

        document.getElementById('marketMetrics').hidden = false;

        const spyChange = marketData.spy_change || 0;
        const spyEl = document.getElementById('spyChange');
        spyEl.textContent = (spyChange >= 0 ? '+' : '') + spyChange.toFixed(2) + '%';
        spyEl.className = 'metric-value ' + (spyChange >= 0 ? 'positive' : 'negative');

        const weeklyChange = marketData.weekly_change || 0;
        const weeklyEl = document.getElementById('weeklyChange');
        weeklyEl.textContent = (weeklyChange >= 0 ? '+' : '') + weeklyChange.toFixed(2) + '%';
        weeklyEl.className = 'metric-value ' + (weeklyChange >= 0 ? 'positive' : 'negative');

        document.getElementById('vixLevel').textContent =
            marketData.vix_level > 25 ? 'High' : marketData.vix_level < 15 ? 'Low' : 'Normal';
        document.getElementById('confidence').textContent = marketData.confidence + '%';

        // Update countdown text
        document.getElementById('loadingStatus').style.display = 'none';
        const recName = document.getElementById('recommendedName');
        recName.hidden = false;
        recName.querySelector('strong').textContent = preset.name;

        // Re-render cards with recommended badge
        renderStrategyCards();
    } catch (e) {
        console.error('Error fetching market condition:', e);
        document.getElementById('marketCondition').innerHTML = '📊 Using Default Strategy (Sideways Income)';
        document.getElementById('loadingStatus').textContent = 'Could not detect market conditions';
    }
}

// Select a strategy
function selectStrategy(key) {
    stopCountdown();

    // Remove selected class from all cards
    document.querySelectorAll('.strategy-card').forEach((card) => {
        card.classList.remove('selected');
    });

    // Add selected class to clicked card
    const card = document.getElementById('card-' + key);
    if (card) card.classList.add('selected');

    selectedStrategy = key;
    document.getElementById('applyBtn').disabled = false;
}

// Use saved strategy
function useSavedStrategy() {
    selectStrategy('saved');
    applySelectedStrategy();
}

// Apply selected strategy
async function applySelectedStrategy() {
    if (!selectedStrategy) {
        selectedStrategy = recommendedStrategy;
    }

    const btn = document.getElementById('applyBtn');
    btn.disabled = true;
    btn.textContent = '⏳ Applying...';

    try {
        const response = await fetch('/api/apply-strategy', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ strategy: selectedStrategy })
        });

        const result = await response.json();

        if (result.success) {
            window.location.href = '/?skip_strategy=1';
        } else {
            alert('Error applying strategy: ' + result.message);
            btn.disabled = false;
            btn.textContent = '🚀 Apply Selected Strategy';
        }
    } catch (e) {
        console.error('Error:', e);
        alert('Error applying strategy');
        btn.disabled = false;
        btn.textContent = '🚀 Apply Selected Strategy';
    }
}

// Initialize - render immediately, fetch data in background
async function init() {
    // 1. Render cards immediately with default state
    renderStrategyCards();

    // 2. Start countdown immediately
    startCountdown();

    // 3. Fetch saved settings (fast)
    await fetchSavedSettings();

    // 4. Fetch market condition (slow - runs in background)
    fetchMarketCondition();
}

init();
