/* exported connectRealOrders, finishRealOrders, disconnectRealOrders */
/* global loadTradingAccount */
// The real orders connection card (templates/_real_orders.html).

const ROBINHOOD_SIGN_IN = 'https://robinhood.com/oauth?';

function showRealOrders(id, visible) {
    document.getElementById(id).hidden = !visible;
}

function showRealOrdersMessage(text) {
    document.getElementById('realOrdersMessage').textContent = text;
}

function describeRealOrders(status) {
    if (!status.connected || !status.account) {
        return status.message;
    }
    const money = (amount) => amount.toLocaleString('en-US', { style: 'currency', currency: 'USD' });
    const text = `Connected to the account ending in ${status.account}: ${money(status.cash)} in cash, ${money(status.equity)} in total.`;
    return status.needs_approval
        ? `${text} Trade approvals are on, so the bot can't place orders. Turn them off for this account in the Robinhood app.`
        : text;
}

async function loadRealOrders() {
    try {
        const response = await fetch('/api/robinhood-agent');
        const status = await response.json();
        document.getElementById('realOrdersNow').textContent = describeRealOrders(status);
        showRealOrders('realOrdersConnect', !status.connected && status.permitted);
        showRealOrders('realOrdersDisconnect', status.connected);
    } catch (e) {
        console.error('Could not check the connection for real orders:', e);
        document.getElementById('realOrdersNow').textContent = "Couldn't check the connection.";
    }
}

async function postRealOrders(action, body) {
    try {
        const response = await fetch(`/api/robinhood-agent/${action}`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body || {})
        });
        return await response.json();
    } catch (e) {
        console.error('Real orders request failed:', e);
        return { success: false, message: 'Could not reach the server. Try again.' };
    }
}

async function connectRealOrders() {
    showRealOrdersMessage('Contacting Robinhood…');
    const answer = await postRealOrders('connect');
    if (!answer.success || !answer.url.startsWith(ROBINHOOD_SIGN_IN)) {
        showRealOrdersMessage(answer.message || 'Could not start the sign-in.');
        return;
    }
    showRealOrdersMessage('');
    if (answer.paste) {
        document.getElementById('realOrdersLink').href = answer.url;
        showRealOrders('realOrdersConnect', false);
        showRealOrders('realOrdersPaste', true);
    } else {
        window.location.assign(answer.url);
    }
}

async function finishRealOrders() {
    showRealOrdersMessage('Connecting…');
    const field = document.getElementById('realOrdersAddress');
    const answer = await postRealOrders('finish', { address: field.value });
    showRealOrdersMessage(answer.message);
    if (answer.success) {
        field.value = '';
        showRealOrders('realOrdersPaste', false);
        loadRealOrders();
        loadTradingAccount(); // from trading_account.js: switching may be possible now
    }
}

async function disconnectRealOrders() {
    showRealOrdersMessage('Disconnecting…');
    const answer = await postRealOrders('disconnect');
    showRealOrdersMessage(answer.message);
    loadRealOrders();
    loadTradingAccount();
}

if (new URLSearchParams(window.location.search).get('robinhood') === 'failed') {
    showRealOrdersMessage('Robinhood did not complete the connection. Try again.');
}
loadRealOrders();
