/* exported hideChanges, showChanges */
// Lists what a preset or an unsaved form would change. The server compares, so the words match the Activity page.

let previewRequest = 0; // only the newest answer is shown

function previewList(lines, className) {
    const list = document.createElement('ul');
    list.className = className;
    for (const line of lines) {
        const item = document.createElement('li');
        item.textContent = line;
        list.append(item);
    }
    return list;
}

function hideChanges() {
    previewRequest++;
    document.getElementById('changePreview').hidden = true;
}

/**
 * Fill #changePreview for {preset: name} or {settings: {...}}.
 * Returns true once the changes are on screen, false if they could not be loaded or a newer request took over.
 */
async function showChanges(title, body) {
    const request = ++previewRequest;
    const box = document.getElementById('changePreview');
    const heading = document.createElement('h2');
    heading.textContent = title;
    const message = document.createElement('p');

    let data;
    try {
        const response = await fetch('/api/settings/preview', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body)
        });
        data = await response.json();
    } catch {
        data = { success: false };
    }
    if (request !== previewRequest) return false;

    const parts = [heading];
    if (!data.success) {
        message.textContent = data.message || 'Could not load what would change. Try again.';
        parts.push(message);
    } else if (data.changes.length) {
        parts.push(previewList(data.changes, 'change-list'));
    } else {
        message.textContent = 'Nothing: these are already your settings.';
        parts.push(message);
    }
    if (data.success && data.notes.length) parts.push(previewList(data.notes, 'change-notes'));
    box.replaceChildren(...parts);
    box.hidden = false;
    return Boolean(data.success);
}
