/* exported saveCredentials, togglePassword */
// Functions above are called from data-click/data-submit/data-change in the page (static/js/actions.js).

function togglePassword() {
    const pwd = document.getElementById('password');
    pwd.type = pwd.type === 'password' ? 'text' : 'password';
}

async function saveCredentials(event) {
    event.preventDefault();

    const username = document.getElementById('username').value.trim();
    const password = document.getElementById('password').value;
    const submitBtn = document.getElementById('submitBtn');
    const errorMsg = document.getElementById('errorMsg');
    const successMsg = document.getElementById('successMsg');

    // Hide previous messages
    errorMsg.style.display = 'none';
    successMsg.style.display = 'none';

    // Validate
    if (!username || !password) {
        errorMsg.textContent = 'Please enter both username and password.';
        errorMsg.style.display = 'block';
        return;
    }

    // Disable button while saving
    submitBtn.disabled = true;
    submitBtn.textContent = '⏳ Saving...';

    try {
        const response = await fetch('/api/setup/credentials', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ username, password })
        });

        const result = await response.json();

        if (result.success) {
            successMsg.textContent = '✓ Credentials saved! Redirecting to dashboard...';
            successMsg.style.display = 'block';

            // Redirect to dashboard after short delay
            setTimeout(() => {
                window.location.href = '/';
            }, 1500);
        } else {
            errorMsg.textContent = result.message || 'Failed to save credentials.';
            errorMsg.style.display = 'block';
            submitBtn.disabled = false;
            submitBtn.textContent = '🚀 Save & Continue to Dashboard';
        }
    } catch (e) {
        console.error('Error saving credentials:', e);
        errorMsg.textContent = 'Error saving credentials. Please try again.';
        errorMsg.style.display = 'block';
        submitBtn.disabled = false;
        submitBtn.textContent = '🚀 Save & Continue to Dashboard';
    }
}
