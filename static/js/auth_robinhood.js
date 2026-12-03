/* exported startAuth, submitSMSCode */
// Functions above are called from data-click/data-submit/data-change in the page (static/js/actions.js).

let pollTimer = null;

function el(id) {
    return document.getElementById(id);
}

function escapeHtml(text) {
    return String(text ?? '').replace(
        /[&<>"']/g,
        (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]
    );
}

function showStatus(kind, html) {
    const box = el('statusBox');
    box.className = 'status status-' + kind;
    box.innerHTML = html;
}

function resetButton(label) {
    const btn = el('connectBtn');
    btn.disabled = false;
    btn.innerHTML = label;
    el('buttons').classList.remove('hidden');
    el('instructions').classList.remove('hidden');
    el('smsForm').classList.add('hidden');
}

function connected() {
    clearTimeout(pollTimer);
    showStatus('success', '✅ <strong>Connected!</strong><br>Redirecting to dashboard...');
    el('connectBtn').innerHTML = '✅ Connected!';
    el('smsForm').classList.add('hidden');
    setTimeout(() => {
        window.location.href = '/?skip_strategy=1';
    }, 1500);
}

function failed(message) {
    clearTimeout(pollTimer);
    showStatus(
        'error',
        `
        ❌ <strong>${escapeHtml(message || 'Login failed')}</strong><br><br>
        <strong>Tips:</strong><br>
        • Open the Robinhood app first, then click Try Again<br>
        • Check that notifications are enabled for Robinhood<br>
        • Double-check the email and password saved for the bot
    `
    );
    resetButton('🔄 Try Again');
}

// Follow the background login until it succeeds, fails or needs a code
async function poll() {
    try {
        const response = await fetch('/api/auth-status');
        const data = await response.json();
        const login = data.login || {};

        if (data.logged_in || login.status === 'success') return connected();
        if (login.status === 'failed') return failed(login.message);

        if (login.status === 'needs_code') {
            showStatus('waiting', '📨 ' + escapeHtml(login.message));
            if (el('smsForm').classList.contains('hidden')) {
                el('codePrompt').textContent =
                    login.code_channel === 'email'
                        ? 'Enter the code Robinhood emailed you:'
                        : 'Enter the code Robinhood texted you:';
                el('smsForm').classList.remove('hidden');
                el('smsCode').value = '';
                el('smsCode').focus();
            }
        } else if (login.status === 'pending') {
            el('smsForm').classList.add('hidden');
            showStatus(
                'waiting',
                `
                📱 <strong>Check your phone now!</strong><br><br>
                <div class="status-lead">${escapeHtml(login.message)}</div>
                <div class="status-note">Waiting ${login.elapsed_seconds || 0}s…
                If you don't see a notification, open the Robinhood app.</div>
            `
            );
        }
    } catch (e) {
        console.error('Status check failed:', e);
    }
    pollTimer = setTimeout(poll, 2000);
}

async function startAuth() {
    const btn = el('connectBtn');
    btn.disabled = true;
    btn.innerHTML = '<span class="spinner"></span> Connecting...';
    el('instructions').classList.add('hidden');
    showStatus('waiting', '📱 Contacting Robinhood…');

    try {
        const response = await fetch('/api/auth-robinhood', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' }
        });
        const data = await response.json();
        if (data.success) return connected();
        if (!data.pending) throw new Error(data.error || 'Could not start the login');
        clearTimeout(pollTimer);
        poll();
    } catch (error) {
        failed(error.message);
    }
}

// Send the SMS/email code to the waiting login
async function submitSMSCode() {
    const code = el('smsCode').value.trim();
    if (!/^\d{4,8}$/.test(code)) {
        showStatus('error', '❌ Please enter the numeric code Robinhood sent you');
        return;
    }
    el('codeBtn').disabled = true;
    showStatus('waiting', '🔐 Checking the code with Robinhood…');
    try {
        const response = await fetch('/api/auth-robinhood-sms-verify', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ code: code })
        });
        const data = await response.json();
        if (!data.success) throw new Error(data.error || 'Code not accepted');
        el('smsForm').classList.add('hidden');
    } catch (error) {
        showStatus('error', '❌ ' + escapeHtml(error.message));
    } finally {
        el('codeBtn').disabled = false;
    }
}

el('smsCode').addEventListener('keydown', (e) => {
    if (e.key === 'Enter') submitSMSCode();
});

// On load: already connected, or a login already in progress (e.g. page refreshed)?
(async function checkStatus() {
    try {
        const response = await fetch('/api/auth-status');
        const data = await response.json();
        const login = data.login || {};
        if (data.logged_in) {
            showStatus('success', '✅ Already connected to Robinhood!');
            el('connectBtn').innerHTML = '✅ Already Connected';
            el('connectBtn').disabled = true;
            el('instructions').classList.add('hidden');
        } else if (login.status === 'pending' || login.status === 'needs_code') {
            el('connectBtn').disabled = true;
            el('connectBtn').innerHTML = '<span class="spinner"></span> Connecting...';
            el('instructions').classList.add('hidden');
            poll();
        }
    } catch (e) {
        console.error('Status check failed:', e);
    }
})();
