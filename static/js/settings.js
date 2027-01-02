/* global hideChanges, showChanges */
/* exported closeDeleteModal, confirmDelete, deletePreset, loadPreset, saveAsPreset, saveSettings, sendTestNotification, toggleDetails */
// Functions above are called from data-click/data-submit/data-change in the page (static/js/actions.js).

// Strategy parameter inputs: [element id, setting key, default]
const STRATEGY_FIELDS = [
    ['rsiPeriod', 'rsi_period', 14],
    ['rsiBuyBelow', 'rsi_buy_below', 30],
    ['rsiSellAbove', 'rsi_sell_above', 70],
    ['bbPeriod', 'bb_period', 20],
    ['bbStd', 'bb_std', 2],
    ['crossFast', 'cross_fast', 10],
    ['crossSlow', 'cross_slow', 30],
    ['macdFast', 'macd_fast', 12],
    ['macdSlow', 'macd_slow', 26],
    ['macdSignal', 'macd_signal', 9],
    ['trendSlow', 'trend_slow', 200],
    ['midTermDays', 'mid_term_days', 126],
    ['longTermDays', 'long_term_days', 252]
];

// Trading styles that are a strategy of their own (DAILY_STRATEGIES in tradingbot/strategy.py)
const LONG_STYLES = ['mid_term', 'long_term', 'buy_hold'];

let builtinPresets = {};
let customPresets = {};
let currentSettings = {};
let presetToDelete = null;

// Toggle details visibility
function toggleDetails(id) {
    const el = document.getElementById(id);
    el.classList.toggle('show');
}

// Show message
function showMessage(type, text) {
    const el = document.getElementById(type + 'Msg');
    el.textContent = text;
    el.style.display = 'block';
    setTimeout(() => {
        el.style.display = 'none';
    }, 5000);
}

// Load settings from server
async function loadSettings() {
    try {
        const [settings, presets] = await Promise.all([fetch('/api/settings'), fetch('/api/presets')]);
        currentSettings = await settings.json();
        builtinPresets = await presets.json();

        // Load custom presets
        customPresets = currentSettings.custom_presets || {};

        // Populate form
        populateForm(currentSettings);
        renderCustomPresets();

        // Highlight active preset if any
        if (currentSettings.preset_applied) {
            highlightPreset(currentSettings.preset_applied);
        }
    } catch (e) {
        console.error('Error loading settings:', e);
        showMessage('error', 'Failed to load settings');
    }
}

// Populate form with settings
function populateForm(settings) {
    document.getElementById('stocks').value = (settings.stocks || []).join(', ');
    document.getElementById('tradingBuffer').value = settings.trading_buffer || 0.02;
    document.getElementById('smaWindow').value = settings.sma_window || 12;
    document.getElementById('maxCash').value = settings.max_cash_per_stock || 0.25;
    document.getElementById('minShares').value = settings.min_shares_to_buy || 1;
    document.getElementById('fractionalShares').checked = settings.fractional_shares === true;
    document.getElementById('checkInterval').value = settings.check_interval || 30;
    document.getElementById('marketOpenHour').value = settings.market_open_hour || 9;
    document.getElementById('marketOpenMinute').value = settings.market_open_minute || 30;
    document.getElementById('marketCloseHour').value = settings.market_close_hour || 15;
    document.getElementById('marketCloseMinute').value = settings.market_close_minute || 59;
    const pct = (v, d) => +((v ?? d) * 100).toFixed(2);
    document.getElementById('stopLossPct').value = pct(settings.stop_loss_pct, 0.05);
    document.getElementById('takeProfitPct').value = pct(settings.take_profit_pct, 0);
    document.getElementById('maxInvestedPct').value = pct(settings.max_invested_pct, 0.8);
    document.getElementById('maxSimilarPct').value = pct(settings.max_similar_pct, 0.8);
    document.getElementById('maxDailyLossPct').value = pct(settings.max_daily_loss_pct, 0.05);
    document.getElementById('limitOffsetPct').value = pct(settings.limit_offset_pct, 0.001);
    document.getElementById('pdtGuard').checked = settings.pdt_guard !== false;
    const long = LONG_STYLES.includes(settings.strategy);
    document.getElementById('strategySelect').value = long ? 'sma' : settings.strategy || 'sma';
    STRATEGY_FIELDS.forEach(([id, key, dflt]) => {
        document.getElementById(id).value = settings[key] ?? dflt;
    });
    document.getElementById('trendBufferPct').value = pct(settings.trend_buffer, 0.05);
    document.getElementById('trendReboundPct').value = pct(settings.trend_rebound, 0.08);
    document.getElementById('suggestStocks').checked = settings.suggest_stocks !== false;
    document.getElementById('corePct').value = pct(settings.core_pct, 0.5);
    document.getElementById('midTermBufferPct').value = pct(settings.mid_term_buffer, 0.03);
    document.getElementById('longTermBufferPct').value = pct(settings.long_term_buffer, 0.05);
    updateStrategyFields();
    const style = long ? settings.strategy : settings.timeframe === 'swing' ? 'swing' : 'intraday';
    document.querySelector(`input[name="timeframe"][value="${style}"]`).checked = true;
    document.getElementById('swingSmaDays').value = settings.swing_sma_days || 20;
    document.getElementById('swingBufferPct').value = pct(settings.swing_buffer, 0.03);
    document.getElementById('swingLeadMinutes').value = settings.swing_decision_lead_minutes || 15;
    updateStyleFields();
    document.getElementById('notifyTrades').checked = settings.notify_trades !== false;
    document.getElementById('notifyHalts').checked = settings.notify_halts !== false;
    document.getElementById('notifyErrors').checked = settings.notify_errors !== false;
    document.getElementById('notifyDailySummary').checked = settings.notify_daily_summary !== false;
}

// Get current form values
function getFormValues() {
    const stocksRaw = document.getElementById('stocks').value;
    const style = chosenStyle();
    return {
        stocks: stocksRaw
            .split(',')
            .map((s) => s.trim().toUpperCase())
            .filter((s) => s),
        trading_buffer: parseFloat(document.getElementById('tradingBuffer').value),
        sma_window: parseInt(document.getElementById('smaWindow').value),
        max_cash_per_stock: parseFloat(document.getElementById('maxCash').value),
        min_shares_to_buy: parseInt(document.getElementById('minShares').value),
        fractional_shares: document.getElementById('fractionalShares').checked,
        check_interval: parseInt(document.getElementById('checkInterval').value),
        market_open_hour: parseInt(document.getElementById('marketOpenHour').value),
        market_open_minute: parseInt(document.getElementById('marketOpenMinute').value),
        market_close_hour: parseInt(document.getElementById('marketCloseHour').value),
        market_close_minute: parseInt(document.getElementById('marketCloseMinute').value),
        stop_loss_pct: (parseFloat(document.getElementById('stopLossPct').value) || 0) / 100,
        take_profit_pct: (parseFloat(document.getElementById('takeProfitPct').value) || 0) / 100,
        max_invested_pct: (parseFloat(document.getElementById('maxInvestedPct').value) || 80) / 100,
        max_similar_pct: (parseFloat(document.getElementById('maxSimilarPct').value) || 80) / 100,
        max_daily_loss_pct: (parseFloat(document.getElementById('maxDailyLossPct').value) || 0) / 100,
        limit_offset_pct: (parseFloat(document.getElementById('limitOffsetPct').value) || 0) / 100,
        pdt_guard: document.getElementById('pdtGuard').checked,
        strategy: LONG_STYLES.includes(style) ? style : document.getElementById('strategySelect').value,
        ...Object.fromEntries(
            STRATEGY_FIELDS.map(([id, key, dflt]) => [key, parseFloat(document.getElementById(id).value) || dflt])
        ),
        trend_buffer: (parseFloat(document.getElementById('trendBufferPct').value) || 0) / 100,
        trend_rebound: (parseFloat(document.getElementById('trendReboundPct').value) || 0) / 100,
        suggest_stocks: document.getElementById('suggestStocks').checked,
        core_pct: (parseFloat(document.getElementById('corePct').value) || 0) / 100,
        mid_term_buffer: (parseFloat(document.getElementById('midTermBufferPct').value) || 0) / 100,
        long_term_buffer: (parseFloat(document.getElementById('longTermBufferPct').value) || 0) / 100,
        timeframe: style === 'intraday' ? 'intraday' : 'swing',
        swing_sma_days: parseInt(document.getElementById('swingSmaDays').value) || 20,
        swing_buffer: (parseFloat(document.getElementById('swingBufferPct').value) || 3) / 100,
        swing_decision_lead_minutes: parseInt(document.getElementById('swingLeadMinutes').value) || 15,
        notify_trades: document.getElementById('notifyTrades').checked,
        notify_halts: document.getElementById('notifyHalts').checked,
        notify_errors: document.getElementById('notifyErrors').checked,
        notify_daily_summary: document.getElementById('notifyDailySummary').checked,
        custom_presets: customPresets
    };
}

// Save settings
async function saveSettings() {
    const settings = getFormValues();

    try {
        const response = await fetch('/api/settings', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(settings)
        });

        const result = await response.json();
        if (result.success) {
            hideChanges();
            showMessage(
                'success',
                result.warning ? `Settings saved. ${result.warning}` : 'Settings saved successfully!'
            );
        } else {
            showMessage('error', result.message || 'Failed to save settings');
        }
    } catch (e) {
        console.error('Error saving settings:', e);
        showMessage('error', 'Error saving settings');
    }
}

// Load a preset
function loadPreset(presetKey) {
    let preset;

    if (builtinPresets[presetKey]) {
        preset = builtinPresets[presetKey];
    } else if (customPresets[presetKey]) {
        preset = customPresets[presetKey];
    } else {
        return;
    }

    // Update form
    document.getElementById('stocks').value = preset.stocks.join(', ');
    document.getElementById('tradingBuffer').value = preset.trading_buffer;
    document.getElementById('smaWindow').value = preset.sma_window;
    document.getElementById('maxCash').value = preset.max_cash_per_stock;
    document.getElementById('minShares').value = preset.min_shares_to_buy;
    document.getElementById('checkInterval').value = preset.check_interval;

    // Highlight active preset
    highlightPreset(presetKey);

    showChanges(`Saving with "${preset.name}" would change`, { settings: getFormValues() });
}

// Highlight active preset
function highlightPreset(presetKey) {
    // Remove active class from all presets
    document.querySelectorAll('.preset-chip').forEach((chip) => {
        chip.classList.remove('active');
    });

    // Add active class to selected preset
    const chip = document.getElementById('preset-' + presetKey);
    if (chip) {
        chip.classList.add('active');
    }
}

// Render custom presets
function renderCustomPresets() {
    const container = document.getElementById('customPresets');
    const keys = Object.keys(customPresets);

    if (keys.length === 0) {
        container.innerHTML = '<span class="empty-note">No custom presets yet</span>';
        return;
    }

    container.innerHTML = keys
        .map((key) => {
            const preset = customPresets[key];
            return `
            <div class="preset-chip preset-custom" id="preset-${key}" data-click="loadPreset" data-arg="${escapeHtml(key)}">
                ${escapeHtml(preset.name)}
                <button type="button" class="delete-btn" data-click="deletePreset" data-arg="${escapeHtml(key)}"
                        aria-label="Delete preset ${escapeHtml(preset.name)}">×</button>
            </div>
        `;
        })
        .join('');
}

// Save current settings as preset
async function saveAsPreset() {
    const nameInput = document.getElementById('newPresetName');
    const name = nameInput.value.trim();

    if (!name) {
        showMessage('error', 'Please enter a preset name');
        nameInput.focus();
        return;
    }

    // Generate a key from the name
    const key = 'custom_' + name.toLowerCase().replace(/[^a-z0-9]/g, '_');

    // Check if name already exists
    if (customPresets[key]) {
        if (!confirm(`Preset "${name}" already exists. Overwrite?`)) {
            return;
        }
    }

    // Get current form values
    const values = getFormValues();

    // Create preset
    const before = customPresets;
    customPresets = { ...customPresets };
    customPresets[key] = {
        name: name,
        stocks: values.stocks,
        trading_buffer: values.trading_buffer,
        sma_window: values.sma_window,
        max_cash_per_stock: values.max_cash_per_stock,
        min_shares_to_buy: values.min_shares_to_buy,
        check_interval: values.check_interval
    };

    // Save to server
    const settings = getFormValues();

    try {
        const response = await fetch('/api/settings', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(settings)
        });

        const result = await response.json();
        if (result.success) {
            nameInput.value = '';
            renderCustomPresets();
            highlightPreset(key);
            hideChanges();
            showMessage('success', `Preset "${name}" saved! ${result.warning || ''}`);
        } else {
            customPresets = before;
            showMessage('error', result.message || 'Error saving preset');
        }
    } catch (e) {
        customPresets = before;
        console.error('Error saving preset:', e);
        showMessage('error', 'Error saving preset');
    }
}

// Delete preset
function deletePreset(key) {
    presetToDelete = key;
    document.getElementById('deletePresetName').textContent = customPresets[key].name;
    document.getElementById('deleteModal').classList.add('show');
}

// Close delete modal
function closeDeleteModal() {
    document.getElementById('deleteModal').classList.remove('show');
    presetToDelete = null;
}

// Confirm delete
async function confirmDelete() {
    if (!presetToDelete) return;

    const remaining = { ...customPresets };
    delete remaining[presetToDelete];

    // Only the presets: changes made in the form wait for Save settings
    try {
        const response = await fetch('/api/settings', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ custom_presets: remaining })
        });
        const result = await response.json();
        if (!result.success) throw new Error(result.message);

        customPresets = remaining;
        renderCustomPresets();
        closeDeleteModal();
        showMessage('success', 'Preset deleted');
    } catch (e) {
        console.error('Error deleting preset:', e);
        showMessage('error', 'Error deleting preset');
    }
}

// Initialize
loadSettings();

// ---------------- Notifications ----------------
async function loadNotificationStatus() {
    const box = document.getElementById('notifyStatus');
    try {
        const data = await (await fetch('/api/notifications')).json();
        const channels = data.channels || [];
        box.className = 'notify-status ' + (channels.length ? 'on' : 'off');
        box.textContent = channels.length
            ? 'Sending to: ' + channels.join(', ')
            : 'No channel set up yet. Add a NOTIFY_* setting to your .env (or Render environment) ' +
              'and restart. The easiest is NOTIFY_NTFY_TOPIC with the free ntfy phone app; see README.';
        document.getElementById('notifyTestBtn').disabled = !channels.length;
    } catch {
        box.textContent = 'Could not check notification channels.';
    }
}

async function sendTestNotification() {
    const out = document.getElementById('notifyTestResult');
    out.textContent = 'Sending…';
    try {
        const r = await fetch('/api/notifications/test', { method: 'POST' });
        const data = await r.json();
        out.textContent = (data.success ? '' : '') + data.message;
    } catch {
        out.textContent = 'Could not send the test notification.';
    }
}

loadNotificationStatus();

// ---------------- Trading style ----------------
function chosenStyle() {
    return document.querySelector('input[name="timeframe"]:checked').value;
}

function updateStyleFields() {
    const style = chosenStyle();
    document.querySelectorAll('.style-fields').forEach((el) => {
        el.style.display = el.dataset.style.split(' ').includes(style) ? 'block' : 'none';
    });
}
document.querySelectorAll('input[name="timeframe"]').forEach((r) => r.addEventListener('change', updateStyleFields));
updateStyleFields();

// ---------------- Helpers ----------------
function escapeHtml(text) {
    const div = document.createElement('div');
    div.textContent = text == null ? '' : String(text);
    return div.innerHTML.replace(/"/g, '&quot;');
}

// ---------------- Strategy ----------------
function updateStrategyFields() {
    const chosen = document.getElementById('strategySelect').value;
    document.querySelectorAll('.strategy-fields').forEach((el) => {
        el.style.display = el.dataset.strategy.split(' ').includes(chosen) ? 'block' : 'none';
    });
}
document.getElementById('strategySelect').addEventListener('change', updateStrategyFields);
updateStrategyFields();
