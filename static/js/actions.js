/*
 * Connects buttons and forms to page functions without inline handlers, which the
 * Content-Security-Policy blocks. Markup names the function in a data attribute:
 *
 *   <button data-click="saveSettings">            -> saveSettings()
 *   <button data-click="loadPreset" data-arg="x">  -> loadPreset('x')
 *   <form data-submit="login">                     -> login(event)
 *   <select data-change="load">                    -> load()
 *
 * The function must be a top-level function in the page's own script (static/js/<page>.js).
 * The innermost element with data-click wins, so a delete button inside a clickable chip
 * runs only its own action.
 */
(function () {
    'use strict';

    function run(name, el, event, passEvent) {
        const fn = window[name];
        if (typeof fn !== 'function') {
            console.error(`No page function named "${name}"`);
            return;
        }
        if ('arg' in el.dataset) {
            fn(el.dataset.arg);
        } else if (passEvent) {
            fn(event);
        } else {
            fn();
        }
    }

    document.addEventListener('click', (event) => {
        const el = event.target.closest('[data-click]');
        if (el && !el.disabled) {
            run(el.dataset.click, el, event, false);
        }
    });

    document.addEventListener('submit', (event) => {
        const form = event.target.closest('[data-submit]');
        if (form) {
            run(form.dataset.submit, form, event, true);
        }
    });

    document.addEventListener('change', (event) => {
        const el = event.target.closest('[data-change]');
        if (el) {
            run(el.dataset.change, el, event, false);
        }
    });
})();
