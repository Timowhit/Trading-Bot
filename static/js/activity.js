/* exported loadActivity, loadOlder */
// The activity record (templates/activity.html). Names and filters come from tradingbot/activity.py.

let oldestShown = null;
let latestRequest = 0;

const easternTime = (ts) =>
    new Date(ts).toLocaleString('en-US', {
        timeZone: 'America/New_York',
        dateStyle: 'medium',
        timeStyle: 'short'
    });

function eventRow(event) {
    const row = document.createElement('li');
    const time = document.createElement('time');
    time.dateTime = event.ts;
    time.textContent = `${easternTime(event.ts)} ET`;
    const what = document.createElement('div');
    const title = document.createElement('strong');
    title.textContent = event.title;
    what.append(title);
    if (event.detail) {
        const detail = document.createElement('p');
        detail.className = 'activity__detail';
        detail.textContent = event.detail;
        what.append(detail);
    }
    row.append(time, what);
    return row;
}

async function fetchEvents(before) {
    const request = ++latestRequest;
    const message = document.getElementById('activityMessage');
    const older = document.getElementById('olderButton');
    const group = document.getElementById('group').value;
    const params = new URLSearchParams();
    if (group) params.set('group', group);
    if (before) params.set('before', before);
    older.disabled = true;
    try {
        const response = await fetch('/api/activity?' + params);
        if (!response.ok) throw new Error(response.status);
        const { events, more } = await response.json();
        if (request !== latestRequest) return; // another filter was chosen meanwhile
        const list = document.getElementById('events');
        const rows = events.map(eventRow);
        if (before) list.append(...rows);
        else list.replaceChildren(...rows);
        if (events.length) oldestShown = events[events.length - 1].id;
        older.hidden = !more;
        message.textContent = list.children.length ? '' : 'Nothing recorded yet.';
    } catch {
        if (request !== latestRequest) return;
        if (!before) {
            document.getElementById('events').replaceChildren();
            older.hidden = true;
        }
        message.textContent = "Couldn't load the activity. Are you still logged in?";
    }
    older.disabled = false;
}

function loadActivity() {
    fetchEvents(null);
}

function loadOlder() {
    fetchEvents(oldestShown);
}

loadActivity();
