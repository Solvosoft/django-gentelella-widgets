/* Buttons on one row (djgentelella.designs.row_buttons): tables, cards and
   Kanban boards. gtdesign_run_row_button(button, pk, options) runs one and
   window.gtdesign_row_buttons(id, {buttons}) gives the object_actions of an
   ObjectCRUD. */
(function () {
    'use strict';

    // For what is put inside HTML: the titles of ObjectCRUD and the button of
    // SweetAlert2 are read as HTML.
    function escape(value) {
        return String(value === undefined || value === null ? '' : value).replace(/[&<>"']/g, function (char) {
            return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[char];
        });
    }

    function csrfToken() {
        var input = document.querySelector('input[name="csrfmiddlewaretoken"]');
        if (input) { return input.value; }
        var match = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
        return match ? decodeURIComponent(match[1]) : '';
    }

    function local(url) {
        return typeof url === 'string' && url.charAt(0) === '/' && url.charAt(1) !== '/' && url.charAt(1) !== '\\';
    }

    function fail(data) {
        var text = data && data.detail ? String(data.detail) : '';
        if (!text && data) {
            text = Object.keys(data).map(function (key) { return [].concat(data[key]).join(' '); }).join(' ');
        }
        Swal.fire({icon: 'error', title: gettext('Error'), text: text || gettext('It could not be done.')});
    }

    function confirmed(button) {
        if (!button.confirm) { return Promise.resolve(true); }
        return Swal.fire({icon: 'question', text: button.confirm, showCancelButton: true,
                          confirmButtonText: escape(button.label),
                          cancelButtonText: gettext('Cancel')})
            .then(function (answer) { return answer.isConfirmed; });
    }

    var running = {};

    function run(button, pk, options) {
        options = options || {};
        var url = button.url;
        if (button.placeholder && pk !== null && pk !== undefined) {
            url = url.split(button.placeholder).join(encodeURIComponent(pk));
        }
        if (button.kind === 'link') { window.location.assign(url); return Promise.resolve(); }
        if (running[url]) { return Promise.resolve(); }  // a second click
        running[url] = true;
        if (options.element) { options.element.disabled = true; }
        return confirmed(button).then(function (ok) {
            if (!ok) { return null; }
            return fetch(url, {method: 'POST', credentials: 'same-origin',
                               headers: {'X-CSRFToken': csrfToken(), 'Accept': 'application/json',
                                         'X-Requested-With': 'XMLHttpRequest'}})
                .then(function (response) {
                    return response.json().catch(function () { return {}; }).then(function (data) {
                        if (!response.ok) { fail(data); return; }
                        if (local(data.redirect)) { window.location.assign(data.redirect); return; }
                        if (options.node) {
                            document.dispatchEvent(new CustomEvent('gtdesign:row_button', {detail: {node: options.node}}));
                        }
                        if (options.done) { options.done(data); }
                    });
                }).catch(function () { fail(null); });
        }).finally(function () {
            delete running[url];
            if (options.element) { options.element.disabled = false; }
        });
    }

    window.gtdesign_run_row_button = run;

    window.gtdesign_row_buttons = function (id, options) {
        return ((options && options.buttons) || []).map(function (button) {
            return {
                name: button.name, title: escape(button.label), i_class: escape(button.icon),
                run: function (data, crud) {
                    run(button, data.id, {node: id, done: function () {
                        if (crud && crud.datatable) { crud.datatable.ajax.reload(null, false); }
                    }});
                }
            };
        });
    };

    // The buttons drawn as HTML: cards and boards.
    document.addEventListener('click', function (event) {
        var element = event.target.closest ? event.target.closest('.gt-row-button') : null;
        if (!element) { return; }
        event.preventDefault();
        event.stopPropagation();
        var root = element.closest('[data-gtdesign]');
        run({url: element.getAttribute('data-url'), kind: 'process',
             label: element.textContent.trim(),
             confirm: element.getAttribute('data-confirm')}, null, {
            element: element,
            node: root ? root.getAttribute('data-gtdesign') : null,
            done: function () {
                if (root && root.gtregion && root.gtregion.fetchData) { root.gtregion.fetchData(); return; }
                window.location.reload();
            }
        });
    });
})();
