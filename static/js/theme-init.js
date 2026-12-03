// Runs in <head>, before the page is drawn, so a saved light/dark choice never flashes the
// other theme. Without a saved choice the page follows the operating system (theme.css).
try {
    const saved = localStorage.getItem('theme');
    if (saved === 'light' || saved === 'dark') {
        document.documentElement.dataset.theme = saved;
    }
} catch {
    // Storage can be blocked (private windows); the OS setting applies.
}
