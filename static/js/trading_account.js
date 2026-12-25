/* exported usePaperAccount, useRealAccount */
// The paper or real account card (templates/_trading_account.html).

const ACTIVITY_SHOWN = 10;
const ACTIVITY_NAMES = {
    start: 'Bot started',
    stop: 'Bot stopped',
    halt: 'Trading halted',
    resume: 'Halt cleared',
    mode: 'Account switched',
    order: 'Order sent',
    cancel: 'Order cancelled',
    refused: 'Order refused',
    connect: 'Real orders connection'
};

function showAccountMessage(text) {
    document.getElementById('tradingAccountMessage').textContent = text;
}

async function loadTradingAccount() {
    try {
        const [status, activity] = await Promise.all(
            ['/api/status', '/api/activity'].map((url) => fetch(url).then((response) => response.json()))
        );
        const live = status.mode === 'LIVE';
        const limit = (status.live || {}).starting_cash;
        document.getElementById('tradingAccountNow').textContent = live
            ? `Real account. The bot may use up to $${Number(limit).toLocaleString('en-US')}.`
            : 'Paper trading. No real orders are placed.';
        const available = (status.live || {}).available === true;
        document.getElementById('realAccountUnavailable').hidden = available;
        document.getElementById('realAccountForm').hidden = live || !available;
        document.getElementById('paperAccountForm').hidden = !live;

        const list = document.getElementById('activityList');
        list.replaceChildren(
            ...activity.events.slice(0, ACTIVITY_SHOWN).map((event) => {
                const item = document.createElement('li');
                const name = ACTIVITY_NAMES[event.kind] || event.kind;
                const when = new Date(event.ts).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' });
                item.textContent = `${when}: ${name}${event.detail ? `. ${event.detail}` : ''}`;
                return item;
            })
        );
        if (!activity.events.length) {
            list.textContent = 'Nothing yet.';
        }
    } catch (e) {
        console.error('Could not load the trading account:', e);
        document.getElementById('tradingAccountNow').textContent = "Couldn't check which account is in use.";
    }
}

async function switchAccount(body) {
    showAccountMessage('Switching…');
    try {
        const response = await fetch('/api/trading-mode', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body)
        });
        const data = await response.json();
        showAccountMessage(data.message || 'Could not switch accounts.');
        if (data.success) {
            document.getElementById('realConfirm').value = '';
            const live = body.mode === 'live';
            document.documentElement.dataset.mode = live ? 'LIVE' : 'PAPER';
            const badge = document.getElementById('modeBadge');
            badge.textContent = live ? 'Real account' : 'Paper';
            badge.className = `mode-badge ${live ? 'mode-live' : 'mode-paper'}`;
            loadTradingAccount();
        }
    } catch (e) {
        console.error('Could not switch accounts:', e);
        showAccountMessage('Could not reach the server, so the account may not have changed. Reload to check.');
    }
}

function useRealAccount() {
    switchAccount({
        mode: 'live',
        confirm: document.getElementById('realConfirm').value.trim(),
        max_capital: document.getElementById('maxCapital').value
    });
}

function usePaperAccount() {
    switchAccount({ mode: 'paper' });
}

loadTradingAccount();
