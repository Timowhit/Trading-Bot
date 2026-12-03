/* exported setupPassword, skipPassword */
// Functions above are called from data-click/data-submit/data-change in the page (static/js/actions.js).

async function setupPassword(e) {
    e.preventDefault();
    const password = document.getElementById('password').value;
    const confirm = document.getElementById('confirmPassword').value;
    const errorMsg = document.getElementById('errorMsg');

    if (password.length < 6) {
        errorMsg.textContent = 'Password must be at least 6 characters';
        errorMsg.style.display = 'block';
        return;
    }

    if (password !== confirm) {
        errorMsg.textContent = 'Passwords do not match';
        errorMsg.style.display = 'block';
        return;
    }

    try {
        const response = await fetch('/api/setup-password', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ password })
        });

        const result = await response.json();
        if (result.success) {
            window.location.href = '/';
        }
    } catch {
        errorMsg.textContent = 'Error setting password';
        errorMsg.style.display = 'block';
    }
}

function skipPassword() {
    if (confirm('Are you sure? Without a password, anyone on your network can access the trading bot.')) {
        fetch('/api/skip-password', { method: 'POST' })
            .then((r) => r.json())
            .then((data) => {
                if (data.success) {
                    window.location.href = '/';
                } else {
                    alert(data.message || 'Password setup cannot be skipped');
                }
            });
    }
}
