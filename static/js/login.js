/* exported login */
// Functions above are called from data-click/data-submit/data-change in the page (static/js/actions.js).

async function login(e) {
    e.preventDefault();
    const password = document.getElementById('password').value;
    const errorMsg = document.getElementById('errorMsg');

    try {
        const response = await fetch('/api/login', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ password })
        });

        const result = await response.json();

        if (result.success) {
            window.location.href = '/';
        } else {
            errorMsg.textContent = result.message || 'Invalid password';
            errorMsg.classList.add('show');
            document.getElementById('password').value = '';
        }
    } catch {
        errorMsg.textContent = 'Connection error';
        errorMsg.classList.add('show');
    }
}
