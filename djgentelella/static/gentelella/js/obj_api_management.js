function get_selected_items(dt, table) {
    let values = [];
    $(table).find(".gtcheckable:checked").each(function () {
        values.push(this.value);
    });
    return values;
}

function gt_show_actions(crud_name) {
    return function (data, type, row, meta) {
        var html = "";
        if (data != null) {
            if (data.title != undefined) {
                html += data.title + " ";
            }
            for (var x = 0; x < data.actions.length; x++) {
                let action = data.actions[x];
                html += '<i onclick="javascript:call_obj_crud_event(\'' + crud_name + '\', \'' + action.name + '\', ' + meta.row + ');" class="' + action.i_class + '"></i>';
            }
        }
        return html;
    }
}

function GTBaseFormModal(modal_id, datatable_element, form_config) {
    var modal = $(modal_id);
    var form = modal.find('form');
    var prefix = form.find(".form_prefix").val();
    if (prefix.length != 0) {
        prefix = prefix + "-"
    }
    const default_config = {
        "btn_class": ".formadd",
        "type": "POST",
        "reload_table": true,
        "events": {
            'form_submit': function (instance) {
                return {}
            },
            'success_form': function (data) {
            },
            'error_form': function (errors) {
            }

        },
        "relation_render": {},
        "parentdiv": ".gtformfield"
    }


    const config = Object.assign({}, default_config, form_config);

    return {
        "instance": modal,
        "relation_render": config.relation_render,
        "reload_table": config.reload_table,
        "config": config,
        "form": form,
        "url": form[0].action,
        "prefix": prefix,
        "type": config.type,
        "btn_class": config.btn_class,
        "parentdiv": config.parentdiv,
        // Optimistic locking (djgentelella.locking): the version of the
        // object the form was filled with, sent back as `_version`, and how
        // to fill the form again with the current data after a conflict.
        // Both stay null unless the server sends a version.
        "version": null,
        "reload_values": null,
        "init": function () {
            var myModalEl = this.instance[0];
            myModalEl.addEventListener('hidden.bs.modal', this.hide_modalevent(this))
            this.instance.find(this.btn_class).on('click', this.add_btn_form(this));
            $(this.form).on('submit', (e) => {
                e.preventDefault();
            })
        },
        "add_btn_form": function (instance) {
            return function (event) { instance.send({}); };
        },
        "send": function (more) {
            let instance = this;
            {
                let extras = Object.assign({}, instance.config.events.form_submit(instance), more);
                if (instance.version !== null && instance.version !== undefined) {
                    extras = Object.assign({}, extras, {'_version': instance.version});
                }
                convertToStringJson(instance.form, prefix = instance.prefix,
                    extras = extras).then((result) => {
                    let headers = {'X-CSRFToken': getCookie('csrftoken'), 'Content-Type': 'application/json'};
                    if (more._justification && instance.type === 'DELETE') {
                        // The body of a DELETE may be lost on its way.
                        headers['X-GT-Justification'] = encodeURIComponent(more._justification);
                    }
                    fetch(instance.url, {
                            method: instance.type,
                            body: result,
                            headers: headers
                        }
                    ).then(response_manage_type_data(instance, instance.error, instance.error_text))
                        .then(instance.fn_success(instance))
                        .catch(error => instance.handle_error(instance, error));
                });
            }
        },
        "success": function (instance, data) {
        },
        "fn_success": function (instance) {
            return function (data) {
                if (data !== false) {
                    instance.config.events.success_form(data)
                    if (instance.gt_node) {
                        document.dispatchEvent(new CustomEvent(
                            instance.type === 'DELETE' ? 'gtdesign:deleted' : 'gtdesign:saved',
                            {detail: {node: instance.gt_node}}));
                    }
                    if (instance.reload_table) {
                        datatable_element.ajax.reload();
                    }
                    instance.hide_modal();
                    Swal.fire({
                        icon: 'success',
                        title: gettext('Success'),
                        text: data.detail,
                        timer: 1500
                    });
                    instance.success(instance, data);
                }
            }
        },
        "error_text": function (instance, message) {
            Swal.fire({icon: 'error', title: gettext('Error'), text: message});
        },
        "error": function (instance, errors) {
            if (errors && (errors.code === 'version_conflict' || errors.code === 'version_required')) {
                instance.version_conflict(instance, errors);
                return;
            }
            if (errors && errors._justification && window.GT && GT.justification) {
                // The change takes a reason: ask for it and send it again as it was.
                GT.justification([].concat(errors._justification).join(' ')).then(function (text) {
                    if (text !== null) { instance.send({'_justification': text}); }
                });
                return;
            }
            instance.config.events.error_form(errors)
            if (errors.hasOwnProperty('detail') && Object.keys(errors).length == 1) {
                Swal.fire({icon: 'error', title: gettext('Error'), text: errors.detail});
            }
            instance.form.find('ul.form_errors').remove();
            form_field_errors(instance.form, errors, instance.prefix, instance.parentdiv);
        },
        "version_conflict": function (instance, errors) {
            // Somebody else saved the object after the form was filled: say
            // so and offer to fill the form again with the current data,
            // without closing the modal (the user may copy what they typed).
            let options = {
                icon: 'warning',
                title: gettext('This record has changed'),
                text: errors.detail
            };
            if (instance.reload_values !== null) {
                Object.assign(options, {
                    showCancelButton: true,
                    confirmButtonText: gettext('Reload the form with the current data'),
                    cancelButtonText: gettext('Keep my changes on screen')
                });
            }
            Swal.fire(options).then((result) => {
                if (result.isConfirmed && instance.reload_values !== null) {
                    instance.reload_values();
                }
            });
        },
        "handle_error": function (instance, error) {
            Swal.fire({icon: 'error', title: gettext('Error'), text: error.message});
        },
        "hide_modal": function () {
            this.instance.modal('hide');
        },
        "hide_modalevent": function (instance) {
            return function (event) {
                clear_action_form(instance.form);
                instance.version = null;
                instance.reload_values = null;
                instance.hide_modal();
            }
        },
        "show_modal": function (btninstance) {
            this.instance.modal('show');
        },
        "fill_form": function (datainstance) {
            var keys = Object.keys(datainstance);
            var select2Items = [];
            // After the select2 ones: filling a parent empties its children.
            var popups = [];
            var instance = this;
            // What depends on another field is not emptied while the form is filled.
            var filled = this.form;
            filled.data('gtfilling', true);
            setTimeout(function () { filled.data('gtfilling', false); }, 0);
            $.each(keys, function (i, e) {
                var field = $("#id_" + instance.prefix + e);
                if (field.data('widget') === 'LOVPopupSelect') {
                    popups.push(e);
                } else if (field.data('select2-id') != undefined) {
                    select2Items.push(e);
                } else {
                    instance.updateInstanceForm(instance.prefix + e, datainstance[e]);
                }

            });
            // do select 2 items
            $.each(select2Items, function (i, e) {
                var display_name_key = 'text';
                if (instance.relation_render.hasOwnProperty(e)) {
                    display_name_key = instance.relation_render[e];
                }
                $('#id_' + instance.prefix + e).val(null).trigger('change');
                if (datainstance[e]) {
                    if (Array.isArray(datainstance[e])) {
                        for (var x = 0; x < datainstance[e].length; x++) {
                            // Same branch as the single object below: reuse the
                            // <option> when the select already has it. Removing
                            // and re-appending moved a static choice to the
                            // bottom of the list and, on a re-render, left the
                            // widget with two nodes for the same value.
                            var existing = $('#id_' + instance.prefix + e + ' option[value="' + datainstance[e][x]['id'] + '"]');
                            if (existing.length > 0) {
                                existing.prop('selected', true);
                            } else {
                                var newOption = new Option(datainstance[e][x][display_name_key], datainstance[e][x]['id'], true, true);
                                $('#id_' + instance.prefix + e).append(newOption);
                            }
                        }
                    } else if (typeof datainstance[e] === 'object') {
                        if ($('#id_' + instance.prefix + e + ' option[value="' + datainstance[e]['id'] + '"]').length > 0) {
                            $('#id_' + instance.prefix + e).val(datainstance[e]['id']);
                        } else {
                            var newOption = new Option(datainstance[e][display_name_key], datainstance[e]['id'], true, true);
                            $('#id_' + instance.prefix + e).append(newOption);
                        }
                    } else {
                        // A select2-styled field with static (non-relational)
                        // choices, e.g. a CharField: the value IS the option
                        // value, not a {id, text} relation pair.
                        // A ComboboxInput (data-tags) also holds free values,
                        // which have no option yet: .val() alone loses them.
                        gt_select_value($('#id_' + instance.prefix + e), datainstance[e]);
                    }
                    $('#id_' + instance.prefix + e).trigger('change')
                }
            });
            popups.forEach(function (e) {
                $('#id_' + instance.prefix + e).triggerHandler('gt:value', [datainstance[e]]);
            });
        },
        "updateInstanceForm": function (name, value) {
            var item = this.form.find('input[name="' + name + '"], textarea[name="' + name + '"]');
            var parent = this;
            item.each(function (i, inputfield) {
                let done = false;
                inputfield = $(inputfield);

                if (inputfield.attr('class') === "chunkedvalue") {
                    if (value) {
                        var chunked = parent.form.find('input[name="' + name + '_widget"]').data('fileUploadWidget');
                        chunked.addRemote(value);
                    }
                    done = true;
                } else if (inputfield.attr('type') === 'file') {
                    if (value) {
                        var newlink = document.createElement('a');
                        newlink.href = value.url;
                        newlink.textContent = value.name;
                        newlink.target = "_blank";
                        newlink.classList.add("link-primary");
                        newlink.classList.add("file-link");
                        newlink.classList.add("d-block");
                        inputfield.before(newlink)
                    }
                    done = true;
                } else if (inputfield.attr('type') === "checkbox") {
                    if (inputfield.data().widget === "YesNoInput") {
                        inputfield.prop("checked", !value);
                        inputfield.trigger("click");
                        done = true;
                    } else {
                        inputfield.prop("checked", value);
                    }
                    done = true;
                } else if (inputfield.attr('type') === "radio") {
                    var sel = inputfield.filter(function () {
                        return this.value === value.toString()
                    });
                    if (sel.length > 0) {
                        sel.prop("checked", true);
                    } else {
                        inputfield.prop("checked", false);
                    }
                    done = true;
                }
                if (set_editor_content(inputfield, value)) {
                    done = true;
                }
                if (inputfield.data().widget === "TaggingInput" || inputfield.data().widget === "EmailTaggingInput") {
                    var tagifyelement = inputfield.data().tagify;
                    if (tagifyelement != undefined){
                        tagifyelement.removeAllTags();
                        tagifyelement.loadOriginalValues(value);
                    }
                    done = false;
                }
                if (!done) {
                    inputfield.val(value);
                    // The widgets that draw their value (stars, range, QR).
                    inputfield.triggerHandler('gt:value', [value]);
                }
            });
        }
    }
}

/**
 **/

function BaseDetailModal(modalid, base_detail_url, template_url, form_config = {}) {
    const default_config = {
        "base_template": "<% it.display_text %>",
        "title": "<% it.title %>",
        "template_max_tries": 1,
        "detail_max_tries": 1,
        "headers": {'X-CSRFToken': getCookie('csrftoken'), 'Content-Type': 'application/json'},
        "method": "get",
        "events": {
            'update_detail_event': function (data) {
                return data
            },
            'form_submit_template': function (data) {
                return data
            },
            'form_submit_instance': function (data) {
                return data
            },
            'form_error_instance': function (errors) {
            },
            'form_error_template': function (errors) {
            }
        }
    }


    const config = Object.assign({}, default_config, form_config);
    return {
        "modal": $(modalid),
        "modalid": modalid,
        "config": config,
        "instanceid": null,
        "template_url": template_url,
        "base_detail_url": base_detail_url,
        "template": config.base_template,
        "title": config.title,
        "template_max_tries": config.template_max_tries,
        "detail_max_tries": config.detail_max_tries,
        "template_tries": 0,
        "detail_tries": 0,
        "title": config.title,
        "init": function () {
            this.get_template();
        },
        "show": function () {
            this.modal.modal('show');
        },
        "hide": function () {
            this.modal.modal('hide');
        },
        "update_template": function (instance) {
            return function (data) {
                instance.template_tries = 0;
                instance.template = 'template' in data ? data['template'] : instance.template;
                instance.title = 'title' in data ? data['title'] : instance.title;
            }
        },
        "update_detail": function (instance) {
            return function (data) {
                data = instance.config.events.update_detail_event(data);
                instance.detail_tries = 0;

                var result = Sqrl.render(instance.template, data, Sqrl.getConfig({tags: ["<%", "%>"]}));
                instance.modal.find(".modal-body").html(result);
                var result = Sqrl.render(instance.title, data, Sqrl.getConfig({tags: ["<%", "%>"]}));
                instance.modal.find(".modal-title").html(result);
                instance.show();
            }
        },
        "recall_get_template": function (instance) {
            return function (response) {
                if (instance.template_tries < instance.template_max_tries) {
                    instance.template_tries = instance.template_tries + 1;
                    instance.get_template();
                } else {
                    instance.config.events.form_error_template(response);
                }
            }
        },
        "recall_get_detail": function (instance) {
            return function (response) {
                if (instance.detail_tries < instance.detail_max_tries) {
                    instance.detail_tries = instance.detail_tries + 1;
                    instance.show_instance(instance.instanceid);
                } else {
                    instance.config.events.form_error_instance(response);
                }
            }

        },
        "get_template": function () {
            var instance = this;
            let params = {
                method: instance.config.method,
                headers: instance.config.headers
            }
            params = instance.config.events.form_submit_template(params);

            fetch(instance.template_url, params
            ).then(response_manage_type_data(instance, instance.error, instance.handle_error))
                .then(instance.update_template(instance))
                .catch(instance.recall_get_template(instance));
        },
        "show_instance": function (instanceid) {
            var instance = this;
            if (this.instanceid != instanceid) {
                instance.detail_tries = 0;
            }
            this.instanceid = instanceid
            var url = this.base_detail_url.replace('/0/', '/' + instanceid + '/');

            let params = {
                method: instance.config.method,
                headers: instance.config.headers
            }
            params = instance.config.events.form_submit_instance(params);
            fetch(url, params
            ).then(response_manage_type_data(instance, instance.error, instance.handle_error))
                .then(instance.update_detail(instance))
                .catch(instance.recall_get_detail(instance));

        },
        "error": function (instance, errors) {
            Swal.fire({icon: 'error', title: gettext('Error'), text: errors.detail});
        },
        "handle_error": function (instance, error) {
            Swal.fire({icon: 'error', title: gettext('Error'), text: error.message});
        },

    }
}

function ObjectCRUD(uniqueid, objconfig = {}) {

    var default_config = {
        uls: null,
        datatable_element: null,
        modal_ids: null,
        checkable: false,
        events: {
            'update_data': function (data) {
                return data;
            }
        },
        actions: {
            table_actions: [], object_actions: [],
            title: gettext('Actions'),
            className: "no-export-col"
        },
        datatable_inits: {},
        replace_as_detail: {create: false, update: true, destroy: true, list: false},
        relation_render: {},
        headers: {'X-CSRFToken': getCookie('csrftoken'), 'Content-Type': 'application/json'},
        btn_class: {
            create: 'btn-outline-success mr-4',
            clear_filters: 'btn-outline-secondary mr-4'
        },
        icons: {
            create: '<i class="fa fa-plus" aria-hidden="true"></i>',
            clear: '<i class="fa fa-eraser" aria-hidden="true"></i>',
            detail: 'fa fa-eye',
            update: 'fa fa-edit',
            destroy: 'fa fa-trash'
        },
        delete_display: function (data) {
            return gettext("This Object");
        },
        delete_display_html: false,
        gt_form_modals: {
            'create': {},
            'detail': {},
            'update': {},
            'destroy': {}
        }

    }

    const config = Object.assign({}, default_config, objconfig);

    // Read the merged config, not the caller's raw object: `actions` is
    // optional and default_config already supplies the empty lists. Reading
    // objconfig.actions threw "Cannot use 'in' operator to search for
    // 'table_actions' in undefined" and aborted init() for every page that did
    // not declare actions of its own -- the inline CRUD demo among them.
    per_table_actions = []
    per_object_actions = []
    if ("table_actions" in config.actions) {
        per_table_actions = config.actions.table_actions;
    }
    if ("object_actions" in config.actions) {
        per_object_actions = config.actions.object_actions;
    }
    obj = {
        "uniqueid": uniqueid,
        "config": config,
        "relation_render": config.relation_render,
        "can_create": config.modal_ids.hasOwnProperty("create"),
        "can_destroy": config.urls.hasOwnProperty("destroy_url") && config.modal_ids.hasOwnProperty("destroy"),
        "can_list": config.urls.hasOwnProperty("list_url"),
        "can_detail": config.urls.hasOwnProperty("detail_url") && config.modal_ids.hasOwnProperty("detail")
            && config.urls.hasOwnProperty("detail_template_url"),
        "can_update": config.modal_ids.hasOwnProperty("update"),
        "use_get_values_for_update": config.urls.hasOwnProperty("get_values_for_update_url"),
        "create_btn_class": config.btn_class.create,
        "checkable": config.checkable,
        "datatable": null,
        "create_form": null,
        "update_form": null,
        "delete_form": null,
        "data_extras": config.data_extras,
        "detail_modal": null,
        "base_update_url": null,
        "table_actions": per_table_actions,
        "object_actions": per_object_actions,
        "init": function () {
            if (this.can_list) this.list();
            if (this.can_create) {
                let create_conf = Object.assign({}, {}, this.config.gt_form_modals.create);
                this.create_form = GTBaseFormModal(this.config.modal_ids.create, this.datatable, create_conf);
                this.create_form.init();
                this.create_form.gt_node = this.uniqueid;
            }
            if (this.can_update) {
                let update_conf = Object.assign({}, {
                    type: "PUT", relation_render: this.relation_render
                }, this.config.gt_form_modals.update);
                this.update_form = GTBaseFormModal(this.config.modal_ids.update, this.datatable, update_conf);
                this.base_update_url = this.update_form.url;
                this.update_form.init();
                this.update_form.gt_node = this.uniqueid;
            }
            if (this.can_detail) {
                let detail_conf = Object.assign({}, {}, this.config.gt_form_modals.detail);
                this.detail_modal = BaseDetailModal(this.config.modal_ids.detail,
                    this.config.urls.detail_url,
                    this.config.urls.detail_template_url,
                    detail_conf)
                this.detail_modal.init()
            }
            if (this.can_destroy) {
                let destroy_conf = Object.assign({}, {
                    type: "DELETE", relation_render: this.relation_render, btn_class: ".delbtn"
                }, this.config.gt_form_modals.destroy);
                this.destroy_form = GTBaseFormModal(this.config.modal_ids.destroy, this.datatable, destroy_conf);
                this.destroy_form.init();
                this.destroy_form.gt_node = this.uniqueid;
            }
        },
        "create": function (instance) {
            return function (e, dt, node, config) {
                instance.create_form.show_modal();
            }
        },
        "success": function (instance) {
            return function (data) {
                Swal.fire({
                    title: gettext('Success'),
                    text: data['detail'],
                    icon: 'success',
                    timer: 1500
                });
                instance.datatable.ajax.reload();
            }

        },
        "destroy": function (data, action) {
            let url = this.config.urls.destroy_url.replace('/0/', '/' + data.id + '/');
            let text = this.config.delete_display(data)
            this.destroy_form.url = url;
            // Text, unless the project says that it wrote (and escaped) HTML.
            this.destroy_form.instance.find(".objtext")[
                this.config.delete_display_html ? 'html' : 'text'](text)
            this.destroy_form.show_modal();
        },
        "list": function () {
            /**
             This function initialize datatable
             */
            var instance = this;

            if (this.can_create) {
                this.table_actions.push({
                    action: this.create(this),
                    text: this.config.icons.create,
                    titleAttr: gettext('Create'),
                    className: this.config.btn_class.create
                })
            }
            if (this.can_list) {
                this.table_actions.unshift({
                    action: function (e, dt, node, config) {
                        clearDataTableFilters(dt, instance.config.datatable_element)
                    },
                    text: this.config.icons.clear,
                    titleAttr: gettext('Clear Filters'),
                    className: this.config.btn_class.clear_filters
                })
            }
            if (config.export_formats && config.export_formats.length) {
                // Every row as it is filtered (objectexport.ExportMixin), not the page.
                this.table_actions.push({
                    extend: 'collection',
                    text: '<i class="fa fa-download" aria-hidden="true"></i>',
                    titleAttr: gettext('Export'),
                    className: 'btn-outline-secondary',
                    buttons: config.export_formats.map(function (fmt) {
                        return {text: String(fmt).toUpperCase().replace(/[^A-Z0-9:_-]/g, ''),
                                action: function () { instance.export_rows(fmt); }};
                    })
                });
            }
            if (!config.datatable_inits.hasOwnProperty("buttons")) {
                config.datatable_inits['buttons'] = this.table_actions;
            }
            if (this.can_detail) {
                instance.object_actions.push(
                    {
                        'name': "detail",
                        'action': 'detail',
                        'title': gettext('Detail'),
                        'url': null,
                        'i_class': this.config.icons.detail,
                    }
                )
            }
            if (this.can_update) {
                instance.object_actions.push(
                    {
                        'name': "update",
                        'action': 'update',
                        'title': gettext("Update"),
                        'url': null,
                        'i_class': this.config.icons.update,
                    }
                )
            }
            if (this.can_destroy) {
                instance.object_actions.push(
                    {
                        'name': 'destroy',
                        'action': 'destroy',
                        'title': gettext('Delete'),
                        'url': null,
                        'i_class': this.config.icons.destroy,
                    }
                )
            }
            if (!config.datatable_inits.hasOwnProperty("columns")) {
                config.datatable_inits.columns = [];
            }
            if (!config.datatable_inits.hasOwnProperty("columnDefs")) {
                config.datatable_inits['columnDefs'] = [
                    {
                        targets: -1,
                        title: this.config.actions.title,
                        type: 'actions',
                        className: this.config.actions.className,
                        orderable: false,
                        render: function (data, type, full, meta) {
                            var edittext = '<div class="d-flex mt-1">';
                            let do_action = true;
                            for (var x = 0; x < instance.object_actions.length; x++) {
                                let action = instance.object_actions[x];
                                let display_in_column = true;
                                do_action = true
                                // `data` is the row's `actions` value. A
                                // serializer that does not send the key leaves
                                // it undefined, and the bare `in` threw there,
                                // taking the entire table down instead of just
                                // falling back to "allowed".
                                if (data && action.name in data) {
                                    do_action = data[action.name];
                                }
                                if (do_action) {
                                    if ('in_action_column' in action) {
                                        display_in_column = action.in_action_column;
                                    }
                                    if (display_in_column) {
                                        let params = "'" + instance.uniqueid + "', '" + action.name + "', " + meta.row;
                                        edittext += '<i onclick="javascript:call_obj_crud_event(' + params + ');"';
                                        edittext += 'title="' + action.title + '"';
                                        edittext += ' class="' + instance.object_actions[x].i_class + '" ></i>';
                                    }
                                }
                            }
                            edittext += '</div>';
                            return edittext;
                        }
                    }
                ]
                if (this.checkable) {
                    config.datatable_inits['columnDefs'].push(
                        {
                            targets: 0,
                            title: "Checkable",
                            type: 'checkable',
                            className: "no-export-col",
                            orderable: false,
                            render: function (data, type, full, meta) {
                                return '<input type="checkbox" class="gtcheckable" name="checkable" value="' + gtEscapeHtml(full.id) + '" title="' + gtEscapeHtml(full.name) + '"/>'
                            }
                        })

                    config.datatable_inits.columns.unshift(
                        {
                            data: "id",
                            name: "checkable",
                            title: '<input type="checkbox" class="checkableall"> ',
                            type: "checkable",
                            visible: true
                        }
                    )
                }
            }
            this.datatable = gtCreateDataTable(this.config.datatable_element, this.config.urls.list_url,
                this.config.datatable_inits);
        },
        "detail": function (instance, action) {
            this.detail_modal.show_instance(instance.id);
        },
        "update": function (instance, action) {
            if (this.use_get_values_for_update) {
                let url = this.config.urls.get_values_for_update_url.replace('/0/', '/' + instance.id + '/');
                this.retrieve_data(url, 'GET', this.update_value_success(this, instance));
            } else {
                this.update_value_success(this, instance)(instance);
            }
        },
        "update_value_success": function (instance, element) {
            return function (data) {
                data = instance.config.events.update_data(data);
                let form = instance.update_form;
                if (data && data._version !== undefined) {
                    // Filling the form again after a conflict: from scratch.
                    if (form.version !== null) {
                        clear_action_form(form.form);
                        form.form.find('a.file-link').remove();
                    }
                    form.version = data._version;
                    form.reload_values = function () {
                        instance.update(element);
                    };
                    delete data._version;
                }
                instance.update_form.fill_form(data);
                instance.update_form.url = instance.base_update_url.replace('/0/', '/' + data.id + '/');
                instance.update_form.show_modal();
            }
        },
        "action_update": function (action, data) {
        },
        "action_destroy": function (action, data) {
        },
        'do_table_actions': function (action_position) {
            var instance = this;
            if (action_position >= 0 && action_position < instance.table_actions.length) {
                let action = instance.table_actions[action_position];
                if (action.name in this) {
                    this[action.name]({}, action);
                } else {
                    this.do_action({}, action);
                }
            }
        },
        'do_object_actions': function (action_position, instance_id) {
            var instance = this;
            var data = this.datatable.row(instance_id).data();
            ;
            if (action_position >= 0 && action_position < instance.object_actions.length) {
                let action = instance.object_actions[action_position];
                if (action.name in this) {
                    this[action.name](data, action);
                } else {
                    this.do_action(data, action);
                }
            }
        },
        'do_action': function (data, action) {
            var instance = this;
            if (action.modal) {
                this.show_action_modal(data, action);
                return;
            }
            // An action with its own javascript.
            if (typeof action.run === 'function') {
                action.run(data, instance);
                return;
            }
            let method = 'method' in action ? action.method : 'POST';
            let body = 'data_fn' in action ? JSON.stringify(action.data_fn(data)) : '';
            let url = 'url_fn' in action ? action.url_fn(data) : null;
            let error_fn = 'error_fn' in action ? action.error_fn : instance.error;
            if (url == null && 'url' in action && action.url !== null) {
                url = action.url;
            }
            if (url !== null) {
                // link:true marks a navigation action (e.g. a per-row "open"
                // pointing at a full detail page) instead of an API call.
                if (action.link === true) {
                    window.location.assign(url);
                    return;
                }
                fetch(url, {
                        method: method,
                        body: body,
                        headers: this.config.headers
                    }
                ).then(response_manage_type_data(instance, error_fn, instance.error_text))
                    .then(instance.success(instance))
                    .catch(error => instance.handle_error(instance, error));
            }
        },
        'export_rows': function (fmt) {
            let params = Object.assign({}, this.datatable ? this.datatable.ajax.params() : {});
            ['limit', 'offset', 'draw', 'start', 'length'].forEach(function (key) { delete params[key]; });
            params.fmt = fmt;
            let url = this.config.urls.export_url || this.config.urls.list_url.replace(/\?.*$/, '') + 'export/';
            let instance = this;
            // Not a navigation: a 403 or a 413 is said here.
            return fetch(url + '?' + $.param(params, true), {credentials: 'same-origin'}).then(function (response) {
                let disposition = response.headers.get('content-disposition') || '';
                if (!response.ok || disposition.indexOf('attachment') === -1) {
                    return response.json().catch(function () { return {}; }).then(function (data) {
                        let detail = [].concat((data && data.detail) || []).join(' ');
                        instance.error_text(instance, detail || gettext('The export failed.'));
                    });
                }
                return response.blob().then(function (blob) {
                    let name = /filename="?([^";]+)"?/.exec(disposition);
                    let encoded = /filename\*=UTF-8''([^;]+)/i.exec(disposition);
                    if (encoded) { name = [null, decodeURIComponent(encoded[1])]; }
                    let link = document.createElement('a');
                    link.href = URL.createObjectURL(blob);
                    link.download = name ? name[1] : 'export.' + fmt;
                    document.body.appendChild(link);
                    link.click();
                    link.remove();
                    setTimeout(function () { URL.revokeObjectURL(link.href); }, 60000);
                });
            }).catch(error => instance.handle_error(instance, error));
        },
        // An action with a form in a modal, sent to an @action (approve, move...).
        'show_action_modal': function (data, action) {
            let instance = this;
            this.action_modals = this.action_modals || {};
            if (!this.action_modals[action.name]) {
                let modal = GTBaseFormModal(action.modal, this.datatable, {type: action.method || 'POST'});
                modal.init();
                modal.gt_node = this.uniqueid;
                this.action_modals[action.name] = modal;
            }
            let modal = this.action_modals[action.name];
            modal.url = action.url_fn ? action.url_fn(data) : action.url;
            if (action.fill_fn) { modal.fill_form(action.fill_fn(data)); }
            modal.show_modal();
        },
        'retrieve_data': function (url, method, success) {
            var instance = this;
            fetch(url, {
                method: method,
                headers: this.config.headers
            }).then(response_manage_type_data(instance, instance.error, instance.error_text))
                .then(success)
                .catch(error => instance.handle_error(instance, error));
        },
        "error_text": function (instance, message) {
            Swal.fire({icon: 'error', title: gettext('Error'), text: message});
        },
        "error": function (instance, errors) {
            if (errors.hasOwnProperty('detail') && Object.keys(errors).length == 1) {
                Swal.fire({icon: 'error', title: gettext('Error'), text: errors.detail});
            }
            //instance.form.find('ul.form_errors').remove();
            //form_field_errors(instance.form, errors, instance.prefix);
        },
        "handle_error": function (instance, error) {
            let error_msg = gettext('There was a problem performing your request. Please try again later or contact the administrator.');
            Swal.fire({icon: 'error', title: error_msg, text: error.message});
        },
        'find_table_action_by_name': function (name) {
            for (var x = 0; x < this.table_actions.length; x++) {
                if (this.table_actions[x].name === name) {
                    return x;
                }
            }
            return undefined;
        },
        'find_object_action_by_name': function (name) {
            for (var x = 0; x < this.object_actions.length; x++) {
                if (this.object_actions[x].name === name) {
                    return x;
                }
            }
            return undefined;
        }

    };
    gt_crud_objs[uniqueid] = obj;
    return obj;
}

function call_obj_crud_event(uniqueid, action_name, row_id) {
    if (uniqueid in gt_crud_objs) {
        let position = gt_crud_objs[uniqueid].find_object_action_by_name(action_name);
        if (position != undefined) {
            gt_crud_objs[uniqueid].do_object_actions(position, row_id);
        }
    }
}

function call_table_crud_event(uniqueid, action_name) {
    if (uniqueid in gt_crud_objs) {
        let position = gt_crud_objs[uniqueid].find_table_action_by_name(action_name);
        if (position != undefined) {
            gt_crud_objs[uniqueid].do_table_actions(position, 0);
        }
    }
}

function truncateText(data, maxChars = 100) {

    if (typeof data === 'string') {
        const text = data.trim();
        if (text.length > maxChars) {
            return `<span title="${text.replace(/"/g, '&quot;')}" style="display:inline; line-height:1; margin:0; padding:0;">${text.substring(0, maxChars)}...</span>`;
        }
        return text
    }

    return data;
}


