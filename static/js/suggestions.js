/* global getFormValues */
/* exported findStocks, addSuggested */
// Suggested stocks and funds on the Settings page. The search uses the form as it is filled in, and
// adding a suggestion only fills in the list: nothing is saved until the user presses Save settings.

const SUGGEST_POLL_MS = 1500;
const LEFT_OUT = {
    result: 'did worse than cash for your preferences',
    similar: 'moves together with a better one',
    price: 'one share costs more than the bot may spend on a stock',
    history: 'too few daily prices'
};

function suggestPercent(value) {
    return value == null ? '–' : `${(value * 100).toFixed(1)}%`;
}

function suggestionRow(pick) {
    const tr = document.createElement('tr');
    const box = document.createElement('input');
    box.type = 'checkbox';
    box.value = pick.symbol;
    box.setAttribute('aria-label', `Add ${pick.symbol}, ${pick.name}`);
    const cells = [
        box,
        `${pick.symbol} · ${pick.name} (${pick.kind})`,
        `$${pick.price.toFixed(2)}`,
        suggestPercent(pick.ranked.annual_return),
        suggestPercent(pick.check.annual_return),
        suggestPercent(pick.held),
        suggestPercent(pick.ranked.max_drawdown)
    ];
    for (const cell of cells) {
        const td = document.createElement('td');
        td.append(cell);
        tr.append(td);
    }
    return tr;
}

function showSuggestions(result) {
    const text = (id, value) => (document.getElementById(id).textContent = value);
    document.getElementById('suggestResult').hidden = false;
    const any = result.picks.length > 0;
    text(
        'suggestIntro',
        any
            ? `For: ${result.strategy}, ${result.risk} risk. Ranked on the years before ${result.check_from}. ` +
                  'The last year was not used to choose, so trust that column more.'
            : `Nothing suited ${result.strategy}, ${result.risk} risk. Keeping cash did better.`
    );
    document.getElementById('suggestRows').replaceChildren(...result.picks.map(suggestionRow));
    document.getElementById('suggestAdd').hidden = !any;
    const { picks, all } = result.group;
    text(
        'suggestCheck',
        any
            ? `Did choosing help? Over the last year these averaged ${suggestPercent(picks)} with this strategy; ` +
                  `all ${result.compared} compared averaged ${suggestPercent(all)}.`
            : ''
    );
    text(
        'suggestLeftOut',
        Object.entries(LEFT_OUT)
            .filter(([reason]) => result.left_out[reason].length)
            .map(([reason, why]) => `Left out, ${why}: ${result.left_out[reason].join(', ')}.`)
            .join(' ')
    );
}

/** Show where the search is, and ask again while it runs. */
async function pollSuggestions() {
    const status = document.getElementById('suggestStatus');
    const button = document.getElementById('suggestButton');
    let data;
    try {
        const res = await fetch('/api/suggestions');
        if (!res.ok) throw new Error(res.status);
        data = await res.json();
    } catch {
        status.textContent = "Couldn't load the suggestions. Try again.";
        button.disabled = false;
        return;
    }
    button.disabled = data.running;
    status.textContent = data.running ? 'Comparing stocks and funds. This can take a minute.' : data.error || '';
    if (data.running) setTimeout(pollSuggestions, SUGGEST_POLL_MS);
    else if (data.result) showSuggestions(data.result);
}

async function findStocks() {
    const status = document.getElementById('suggestStatus');
    document.getElementById('suggestResult').hidden = true;
    status.textContent = '';
    try {
        const res = await fetch('/api/suggestions', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ settings: getFormValues() })
        });
        const data = await res.json();
        if (!data.success) {
            status.textContent = data.message || 'Something went wrong. Try again.';
            return;
        }
    } catch {
        status.textContent = "Couldn't reach the bot. Try again.";
        return;
    }
    pollSuggestions();
}

function addSuggested() {
    const chosen = [...document.querySelectorAll('#suggestRows input:checked')].map((box) => box.value);
    const status = document.getElementById('suggestStatus');
    if (!chosen.length) {
        status.textContent = 'Tick the ones you want first.';
        return;
    }
    const listed = getFormValues().stocks;
    const added = chosen.filter((symbol) => !listed.includes(symbol));
    document.getElementById('stocks').value = [...listed, ...added].join(', ');
    status.textContent = added.length
        ? `Added ${added.join(', ')} to the list above. Press Save settings to use it.`
        : 'Already on your list.';
}

pollSuggestions();
