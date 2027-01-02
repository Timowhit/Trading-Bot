/* exported toggleTheme, logout, symbolLink, shareText */
// Site header actions, on every page that shows the header (templates/_site_header.html).

/** HTML for a stock's name that opens its page. */
function symbolLink(symbol) {
    const link = document.createElement('a');
    link.className = 'symbol-link';
    link.href = `/symbol/${encodeURIComponent(symbol)}`;
    link.textContent = symbol;
    return link.outerHTML;
}

/** A number of shares for the page: 3, or 0.8372 with fractional shares. */
function shareText(shares) {
    return String(+Number(shares).toFixed(4));
}

function currentTheme() {
    const chosen = document.documentElement.dataset.theme;
    if (chosen) {
        return chosen;
    }
    return window.matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark';
}

function updateThemeButton() {
    const button = document.getElementById('themeToggle');
    if (button) {
        const next = currentTheme() === 'dark' ? 'light' : 'dark';
        button.setAttribute('aria-label', `Switch to ${next} theme`);
        button.title = `Switch to ${next} theme`;
    }
}

function toggleTheme() {
    const next = currentTheme() === 'dark' ? 'light' : 'dark';
    document.documentElement.dataset.theme = next;
    try {
        localStorage.setItem('theme', next);
    } catch {
        // Not saved; the choice lasts for this page only.
    }
    updateThemeButton();
}

async function logout() {
    if (confirm('Are you sure you want to log out?')) {
        await fetch('/api/logout', { method: 'POST' });
        window.location.href = '/login';
    }
}

// A link such as /settings#alerts leads to a folded section: open it, then show it
function openLinkedSection() {
    const target = location.hash.length > 1 && document.getElementById(decodeURIComponent(location.hash.slice(1)));
    const fold = target && target.closest('details');
    if (fold) {
        fold.open = true;
        target.scrollIntoView();
    }
}
window.addEventListener('hashchange', openLinkedSection);

updateThemeButton();
openLinkedSection();
