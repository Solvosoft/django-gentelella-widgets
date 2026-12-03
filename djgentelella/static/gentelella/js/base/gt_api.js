/* window.GT: the calls, the errors of a form and the questions every page writes.

   GT.api(url, {method, data, headers}) -> Promise of the answer. JSON, or a FormData
   as it is; the CSRF token only to this origin. It rejects with {status, errors,
   detail, conflict, response}: `errors` is {field: [texts]} (also of a body
   {errors: {...}}), `conflict` a 409 or a 428.
   GT.formErrors(form, errors, {prefix}) -> the first field with one. It clears the
   errors there were; those of a hidden field, or of none, go above the form. Text
   only.
   GT.confirm(text or {text, title, icon, confirmText, cancelText}) -> Promise of a
   boolean. */
(function () {
    'use strict';

    function sameOrigin(url) {
        try {
            return new URL(url, window.location.href).origin === window.location.origin;
        } catch (e) {
            return false;
        }
    }

    function token() {
        var input = document.querySelector('input[name="csrfmiddlewaretoken"]');
        if (input) { return input.value; }
        return (typeof getCookie === 'function' && getCookie('csrftoken')) || '';
    }

    /* Any shape a server answers errors with, as {field: [texts]}; what is nested
       (a formset, an inline) as "field-0-name". */
    function flatten(value, path, found) {
        if (value === null || value === undefined) { return found; }
        if (Array.isArray(value)) {
            value.forEach(function (item, index) {
                if (item !== null && typeof item === 'object') {
                    flatten(item, path ? path + '-' + index : String(index), found);
                } else {
                    (found[path] = found[path] || []).push(String(item));
                }
            });
        } else if (typeof value === 'object') {
            if (typeof value.message === 'string') {
                (found[path] = found[path] || []).push(value.message);
                return found;
            }
            Object.keys(value).forEach(function (key) {
                flatten(value[key], path ? path + '-' + key : key, found);
            });
        } else {
            (found[path] = found[path] || []).push(String(value));
        }
        return found;
    }

    function errorsOf(body) {
        if (body && typeof body === 'object' && body.errors && typeof body.errors === 'object') {
            body = body.errors;
        }
        if (Array.isArray(body)) { return flatten(body, 'non_field_errors', {}); }
        return body && typeof body === 'object' ? flatten(body, '', {}) : {};
    }

    function detailOf(body, errors) {
        if (body && typeof body.detail === 'string') { return body.detail; }
        if (errors.detail) { return errors.detail.join(' '); }
        return '';
    }

    function read(response) {
        if (response.status === 204) { return Promise.resolve(null); }
        var type = response.headers.get('content-type') || '';
        return type.indexOf('json') !== -1 ? response.json().catch(function () { return null; })
            : response.text();
    }

    function api(url, options) {
        options = Object.assign({method: 'GET'}, options || {});
        var method = options.method.toUpperCase();
        var headers = Object.assign({'Accept': 'application/json'}, options.headers || {});
        var init = {method: method, headers: headers, credentials: 'same-origin'};
        if (method !== 'GET' && method !== 'HEAD') {
            if (sameOrigin(url)) { headers['X-CSRFToken'] = token(); }
            if (options.data instanceof FormData) {
                init.body = options.data;
            } else if (options.data !== undefined) {
                headers['Content-Type'] = 'application/json';
                init.body = JSON.stringify(options.data);
            }
        } else if (options.data) {
            var query = new URLSearchParams(options.data).toString();
            if (query) { url += (url.indexOf('?') >= 0 ? '&' : '?') + query; }
        }
        return fetch(url, init).then(function (response) {
            return read(response).then(function (body) {
                if (response.ok) { return body; }
                var errors = errorsOf(body);
                return Promise.reject({
                    status: response.status, errors: errors, detail: detailOf(body, errors),
                    conflict: response.status === 409 || response.status === 428,
                    body: body, response: response});
            });
        }, function (error) {
            return Promise.reject({status: 0, errors: {}, conflict: false, response: null, body: null,
                                   detail: gettext('The server could not be reached.'), error: error});
        });
    }

    function list(texts) {
        var ul = document.createElement('ul');
        ul.className = 'text-danger form_errors gt-form-errors';
        ul.setAttribute('role', 'alert');
        texts.forEach(function (text) {
            var li = document.createElement('li');
            li.textContent = text;
            ul.appendChild(li);
        });
        return ul;
    }

    function clear(form) {
        form.querySelectorAll('.gt-form-errors').forEach(function (found) { found.remove(); });
        form.querySelectorAll('[data-gt-invalid]').forEach(function (field) {
            field.removeAttribute('aria-invalid');
            field.removeAttribute('data-gt-invalid');
            field.classList.remove('is-invalid');
        });
    }

    function visible(box) { return !!(box && (box.offsetWidth || box.offsetHeight || box.getClientRects().length)); }

    function formErrors(form, errors, options) {
        form = form && form.jquery ? form[0] : form;
        if (!form) { return null; }
        options = options || {};
        var prefix = options.prefix ? String(options.prefix).replace(/-$/, '') + '-' : '';
        errors = errorsOf(errors);
        clear(form);
        var general = [];
        var first = null;
        Object.keys(errors).forEach(function (name) {
            var texts = errors[name];
            var fields = Array.prototype.filter.call(form.elements || [], function (field) {
                return field.name === prefix + name;
            });
            // select2, an editor or a group of radios hide the field, not its box.
            var box = fields.length ? (fields[0].closest('.gtformfield') || fields[0].parentNode) : null;
            if (!box || (fields[0].type === 'hidden' && !fields[0].closest('.gtformfield')) || !visible(box)) {
                var plain = ['non_field_errors', '__all__', 'detail', ''].indexOf(name) >= 0;
                texts.forEach(function (text) { general.push(plain ? text : name + ': ' + text); });
                return;
            }
            fields.forEach(function (field) {
                field.setAttribute('aria-invalid', 'true');
                field.setAttribute('data-gt-invalid', '1');
                field.classList.add('is-invalid');
            });
            box.appendChild(list(texts));
            if (!first) { first = fields[0]; }
        });
        if (general.length) { form.insertBefore(list(general), form.firstChild); }
        if (first) {
            var target = visible(first) ? first : (first.closest('.gtformfield') || first.parentNode).querySelector(
                '.select2-selection, [tabindex], input, button');
            if (target && target.focus) { target.focus(); }
        }
        return first;
    }

    function confirm(options) {
        options = typeof options === 'string' ? {text: options} : Object.assign({}, options || {});
        if (typeof Swal === 'undefined') { return Promise.resolve(window.confirm(options.text || '')); }
        return Swal.fire({
            icon: options.icon || 'question', title: options.title, text: options.text,
            showCancelButton: true,
            confirmButtonText: options.confirmText || gettext('Yes'),
            cancelButtonText: options.cancelText || gettext('Cancel')
        }).then(function (answer) { return !!answer.isConfirmed; });
    }

    /* Ask for the reason of a change (history.api: `_justification`): the text, or
       null when it is cancelled. */
    function justification(text) {
        return Swal.fire({
            icon: 'question', title: gettext('Reason'), text: text, input: 'textarea',
            inputAttributes: {maxlength: 1000, 'aria-label': gettext('Reason')},
            showCancelButton: true, confirmButtonText: gettext('Save'),
            cancelButtonText: gettext('Cancel'),
            inputValidator: function (value) {
                return (value || '').trim().length < 10 ? gettext('Write at least 10 characters.') : undefined;
            }
        }).then(function (answer) { return answer.isConfirmed ? answer.value.trim() : null; });
    }

    window.GT = Object.assign(window.GT || {}, {
        api: api, formErrors: formErrors, confirm: confirm, justification: justification
    });
})();
