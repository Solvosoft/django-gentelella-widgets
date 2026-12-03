/* Regions drawn again (djgentelella.designs.refresh): the rules of
   `script.gt-refresh-rules`, or of a `data-gt-refresh` attribute (generated
   code), and window.gtdesign_refresh(ids).

   Tables, cards and charts read their data again; any other node asks for its
   HTML, at the element's data-gt-refresh-url or at the URL of the page's
   data-gt-refresh. The events are gtdesign:saved, gtdesign:deleted,
   gtdesign:row_button and gtdesign:moved (detail.node) on document; each node
   drawn again fires gtdesign:refreshed. */
(function () {
    'use strict';

    var busy = {};     // node -> a request is on its way
    var stopped = {};  // node -> refused: not asked again
    var wait = {};     // node -> not before this time (a failing server)

    function element(id) {
        return document.querySelector('[data-gtdesign="' + CSS.escape(id) + '"]');
    }

    function htmlUrl(id, node) {
        var own = node.getAttribute('data-gt-refresh-url');
        if (own) { return own; }
        var page = node.closest('[data-gt-refresh]');
        if (!page) { return null; }
        var url = page.getAttribute('data-gt-refresh').replace('/gtnode/', '/' + encodeURIComponent(id) + '/');
        var parent = page.getAttribute('data-gt-refresh-parent');
        return parent ? url + '?parent=' + encodeURIComponent(parent) : url;
    }

    function done(id) {
        document.dispatchEvent(new CustomEvent('gtdesign:refreshed', {detail: {node: id}}));
    }

    function readRows(id, node) {
        // With its facets, and without losing its javascript.
        var asked = null;
        if (node.gtregion && node.gtregion.fetchData) {
            asked = node.gtregion.fetchData();
        } else if (node.gtregion && node.gtregion.reload) {
            asked = node.gtregion.reload();
        }
        if (asked && typeof asked.finally === 'function') {
            // Not asked again while it answers.
            busy[id] = true;
            asked.catch(function () { wait[id] = Date.now() + 60000; }).finally(function () { delete busy[id]; });
        }
        if (node.gtregion && (node.gtregion.fetchData || node.gtregion.reload)) { return true; }
        if (typeof window.gtdesign_reload_data === 'function' && window.gtdesign_reload_data(id, node)) { return true; }
        return false;
    }

    function refresh(id) {
        var node = element(id);
        if (!node || stopped[id] || busy[id] || (wait[id] || 0) > Date.now()) { return; }
        if (readRows(id, node)) { done(id); return; }
        var url = htmlUrl(id, node);
        if (!url) { return; }
        busy[id] = true;
        fetch(url, {credentials: 'same-origin', cache: 'no-store', redirect: 'error',
                    headers: {'Accept': 'application/json', 'X-GT-Refresh': '1',
                              'X-Requested-With': 'XMLHttpRequest'}})
            .then(function (response) {
                if (response.status === 403 || response.status === 404) { stopped[id] = true; return null; }
                if (!response.ok) { wait[id] = Date.now() + 60000; return null; }
                return response.json();
            })
            .then(function (data) {
                var current = element(id);
                if (!data || typeof data.html !== 'string' || !current) { return; }
                var template = document.createElement('template');
                template.innerHTML = data.html;
                var fresh = template.content.firstElementChild;
                if (!fresh) { return; }
                ['data-gt-refresh-url'].forEach(function (name) {
                    if (current.hasAttribute(name)) { fresh.setAttribute(name, current.getAttribute(name)); }
                });
                current.replaceWith(fresh);
                if (typeof gt_find_initialize_from_dom === 'function') { gt_find_initialize_from_dom(fresh); }
                done(id);
            })
            .catch(function () { wait[id] = Date.now() + 60000; })
            .finally(function () { delete busy[id]; });
    }

    function all(ids) { [].concat(ids || []).forEach(refresh); }

    window.gtdesign_refresh = all;

    function parse(text) {
        try { return JSON.parse(text) || []; } catch (e) { console.error('gtdesign: refresh', e); return []; }
    }

    function start(rules) {
        rules.forEach(function (rule) {
            if (rule.every) {
                window.setInterval(function () {
                    if (!document.hidden) { all(rule.nodes); }
                }, Math.max(15, rule.every) * 1000);
                return;
            }
            if (rule.on === 'event') {
                document.addEventListener(rule.name, function () { all(rule.nodes); });
                return;
            }
            document.addEventListener('gtdesign:' + rule.on, function (event) {
                if (event.detail && String(event.detail.node) === rule.node) { all(rule.nodes); }
            });
        });
    }

    function init() {
        document.querySelectorAll('script.gt-refresh-rules').forEach(function (script) {
            start(parse(script.textContent));
        });
        document.querySelectorAll('[data-gt-refresh-rules]').forEach(function (found) {
            start(parse(found.getAttribute('data-gt-refresh-rules')));
        });
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', init);
    } else {
        init();
    }
})();
