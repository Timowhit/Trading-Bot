/* exported toggleTheme, logout, symbolLink */
// Site header actions, on every page that shows the header (templates/_site_header.html).

/** HTML for a stock's name that opens its page. */
function symbolLink(symbol) {
    const link = document.createElement('a');
    link.className = 'symbol-link';
    link.href = `/symbol/${encodeURIComponent(symbol)}`;
    link.textContent = symbol;
    return link.outerHTML;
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

// On a phone the links scroll sideways: bring the current page's link into view.
function showCurrentLink() {
    const nav = document.querySelector('.site-nav');
    const link = nav && nav.querySelector('.is-current');
    if (link) {
        nav.scrollLeft = link.offsetLeft - nav.offsetLeft - (nav.clientWidth - link.offsetWidth) / 2;
    }
}

updateThemeButton();
showCurrentLink();
