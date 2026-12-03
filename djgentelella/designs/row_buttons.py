"""Buttons on one row of a table, a card or a Kanban board (``row_buttons``)::

    "row_buttons": [{"key": "archive", "label": "Archive", "kind": "process",
                     "target": "shop.archive", "params": {"reason": "old"},
                     "condition": {"auth": "shop.can_archive"},
                     "confirm": "Archive it?"},
                    {"key": "open", "label": "Open", "kind": "link",
                     "target": "page:orders"}]

A ``link`` goes where a row link goes; a ``process`` runs a registered step of
that kind (:mod:`djgentelella.designs.pipeline`) with ``ctx.instance`` the row
and the ``params`` of the document, never the client's. The condition is
evaluated with the row to show the button and again, with the row locked and
in the transaction of the step, to run it. A link is only hidden: the page it
goes to protects itself.

Without a condition that the step itself makes false, two clicks may run it
twice. What a rollback cannot undo -- an email, an HTTP call -- goes in
``transaction.on_commit``. SQLite has no row locks.
"""

from urllib.parse import quote

from django.core.exceptions import ValidationError
from django.db import router, transaction
from django.http import Http404
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext as _
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from djgentelella.authorization import (
    condition_perms,
    evaluate_condition,
    validate_condition,
)
from djgentelella.designs import pipeline
from djgentelella.designs.builds import RowButton
from djgentelella.designs.conditions import about_object
from djgentelella.designs.exposure import site_field_of
from djgentelella.designs.jsonschema import validate
from djgentelella.scoped import (
    global_row_denied,
    has_object_perms,
    prefetch_scopes,
)

#: The javascript of the buttons, in the media of the components that have any.
SCRIPT = 'gentelella/js/designs/row_buttons.js'
MAX_BUTTONS = 10
#: ``['app.codename', ...]``, as in the other props.
PERMISSION_LIST = {'type': 'array', 'items': {
    'type': 'string', 'pattern': r'^[\w]+\.[\w]+$'}}
ROW_ACTION = 'row_action'

ROW_BUTTONS_SCHEMA = {
    'type': 'array',
    'maxItems': MAX_BUTTONS,
    'x-widget': 'row-buttons',
    'title': 'Buttons on each row',
    'items': {
        'type': 'object',
        'required': ['key', 'label', 'kind', 'target'],
        'additionalProperties': False,
        'properties': {
            'key': {'type': 'string', 'pattern': '^[a-z][a-z0-9_]*$'},
            'label': {'type': 'string', 'minLength': 1},
            'icon': {'type': 'string', 'pattern': r'^[\w -]*$'},
            'kind': {'enum': ['link', 'process']},
            'target': {'type': 'string', 'minLength': 1,
                       'description': 'link: as the url_name of a row link; '
                                      'process: a registered step'},
            'params': {'type': 'object', 'x-widget': 'pipeline-params'},
            'condition': {'x-widget': 'condition', 'title': 'Only on rows where'},
            'perms': {**PERMISSION_LIST, 'x-widget': 'perms',
                      'title': 'Permissions (empty = change the row)'},
            'confirm': {'type': 'string', 'title': 'Question before running it'},
        },
    },
}


def resolve_row_buttons(rctx, path, model, items):
    """The :class:`~djgentelella.designs.builds.RowButton` list of the
    ``row_buttons`` prop at ``path``, for rows of ``model``."""
    where = path + '.props.row_buttons'
    if items and model is None:
        rctx.error(where, _('row buttons need rows of a model'))
        return []
    result, seen = [], set()
    for index, item in enumerate(items or []):
        at = '%s[%d]' % (where, index)
        if item['key'] in seen:
            rctx.error(at + '.key', _('%r is repeated') % (item['key'],))
            continue
        seen.add(item['key'])
        condition = item.get('condition')
        if condition is not None:
            errors = validate_condition(condition, at + '.condition')
            if errors:
                rctx.errors.extend(errors)
                continue
        if item.get('perms'):
            rctx.check_permissions(at + '.perms', item['perms'])
        button = RowButton(
            key=item['key'], label=item['label'], kind=item['kind'],
            icon=item.get('icon') or RowButton.icon, target=item['target'],
            condition=condition, confirm=item.get('confirm', ''),
            perms=list(item.get('perms') or []))
        if button.kind == 'link':
            if item.get('params'):
                rctx.error(at + '.params', _('a link takes no params'))
            link = rctx.row_link({'url_name': button.target, 'title': button.label},
                                 model, at)
            if link is None:
                continue
            button.url_name, button.page = link.url_name, link.page
            button.flow, button.transition = link.flow, link.transition
        else:
            found = pipeline._find_process(rctx, button.target, at + '.target',
                                           'process')
            if found is None:
                continue
            if found.kind != 'process':
                rctx.error(at + '.target', _('%(name)r is a %(kind)s, not a '
                                             '%(said)s') % {
                    'name': found.name, 'kind': found.kind, 'said': 'process'})
                continue
            params = pipeline.with_param_defaults(found.schema, item.get('params'))
            rctx.errors.extend(validate(params, found.schema or pipeline.NO_PARAMS,
                                        at + '.params'))
            button.process, button.params = found, params
        result.append(button)
    return result


# -- which a row shows ---------------------------------------------------------------

def button_perms(button, model):
    """The permissions of ``button``: by default, for a process, changing the row."""
    if button.perms or button.kind != 'process':
        return list(button.perms)
    return ['%s.change_%s' % (model._meta.app_label, model._meta.model_name)]


def button_allowed(button, request, obj, site_field=''):
    """Whether ``request`` may use ``button`` on ``obj``: its permissions (by
    default, changing the row; a link needs none) and its condition."""
    perms = button_perms(button, type(obj))
    if perms and not has_object_perms(request.user, perms, obj):
        return False
    if button.kind == 'process' and global_row_denied(
            request.user, perms, obj, site_field or site_field_of(type(obj))):
        return False
    return button.condition is None or bool(
        evaluate_condition(button.condition, request, obj))


def prefetch_buttons(buttons, request, objects, model, links=()):
    """Ask together, inside a ``with``, the permissions that ``buttons`` (and the
    conditions of ``links``) take on ``objects``, rows of ``model``
    (:func:`djgentelella.scoped.prefetch_scopes`)."""
    perms = set()
    for button in buttons:
        perms.update(button_perms(button, model))
    for item in (*buttons, *links):
        perms.update(condition_perms(item.condition))
    return prefetch_scopes(request.user, sorted(perms), objects)


def link_per_row(link, inline=False):
    """Whether the condition of a row link is evaluated with each row: one
    about the object, but in an inline table (there the object is the page's)
    only when it says ``on='row'``."""
    if link.condition is None:
        return False
    return link.on == 'row' or (not inline and about_object(link.condition))


def row_buttons_context(buttons, request, *, url, model):
    """The buttons as data for the browser, without the links the project does
    not serve: ``[{'name', 'key', 'label', 'icon', 'kind', 'url',
    'placeholder', 'confirm'}]``, with ``url`` the endpoint of the rows. Empty
    for who is not signed in. Which ones a row shows is said by the row
    (``actions``), from :class:`RowButtonsMixin`."""
    # The components with data import this module.
    from djgentelella.designs.data_components import (  # noqa: PLC0415 -- circular
        PK_PLACEHOLDERS,
        link_target,
    )
    user = getattr(request, 'user', None)
    if user is None or not user.is_authenticated:
        return []
    result = []
    for button in buttons:
        if button.kind == 'link':
            found = link_target(button)
            if found is None:
                continue
            target, placeholder = found
        else:
            placeholder = PK_PLACEHOLDERS[0]
            target = '%s%s/run/%s/' % (url, placeholder, button.key)
        result.append({
            'name': 'button_' + button.key, 'key': button.key,
            'label': str(button.label), 'icon': button.icon, 'kind': button.kind,
            'url': target, 'placeholder': placeholder,
            'confirm': str(button.confirm or '')})
    return result


def row_buttons_of(buttons, request, obj, url, base=None):
    """The buttons of :func:`row_buttons_context` (``base``, to reuse it) that
    ``obj`` shows, with their own URL."""
    if base is None:
        base = row_buttons_context(buttons, request, url=url, model=type(obj))
    by_key = {button.key: button for button in buttons}
    return [{**item, 'url': item['url'].replace(
                item['placeholder'], quote(str(obj.pk), safe=''))}
            for item in base
            if button_allowed(by_key[item['key']], request, obj)]


# -- running one ---------------------------------------------------------------------

def run_button(button, request, read, *, node=None, site_field=''):
    """Run the ``process`` button on the row ``read()`` answers -- the object
    the request may reach, 404 otherwise -- and return the
    :class:`~djgentelella.designs.pipeline.PipelineResult`; 403 without its
    permissions or its condition."""
    found = button.process or pipeline.get_process(button.target)
    if found is None or found.kind != 'process':
        raise Http404()
    model = type(read())
    with transaction.atomic(using=router.db_for_write(model)):
        row = read()
        locked = model._base_manager.using(router.db_for_write(model)) \
            .select_for_update().filter(pk=row.pk).first()
        if locked is None:
            raise Http404()
        # Read again: what another request changed while this one waited.
        row = read()
        if not button_allowed(button, request, row, site_field):
            raise PermissionDenied()
        ctx = pipeline.PipelineContext(request, event=ROW_ACTION, node=node,
                                       instance=row, model=model)
        step = pipeline.StepBuild(found.name, found.kind, found,
                                  pipeline.with_param_defaults(
                                      found.schema, button.params))
        return pipeline.run_pipeline(
            pipeline.PipelineBuild(ROW_ACTION, model=model, steps=[step]), ctx)


class RowButtonsMixin:
    """The buttons of the rows of a viewset: ``POST <pk>/run/<key>/`` runs one,
    and the rows of ``list`` say which they show in ``actions``
    (``button_<key>`` and, for a link evaluated per row, ``link<index>``).

    ``row_buttons`` and ``row_links`` are lists of
    :class:`~djgentelella.designs.builds.RowButton` and ``RowLink``. It goes
    before ``OptimisticLockMixin`` and ``BaseInlineObjectManagement``. Running
    a button takes what listing the rows takes, and what the button says: the
    ``perms`` of the viewset need no entry for it.
    """

    row_buttons = ()
    row_links = ()

    def get_row_buttons(self):
        """The buttons of each row."""
        return self.row_buttons

    def get_row_links(self):
        """The links of each row."""
        return self.row_links

    def row_button_object(self, pk):
        """The row ``pk`` the request may reach, or 404."""
        return self.get_object()

    def row_button_site_field(self):
        """The field with the Site of a row, or an empty text."""
        build = getattr(self, 'gtdesign_build', None) or getattr(self, 'build', None)
        return getattr(build, 'site_field', '') or ''

    def row_button_parent_denied(self, button, model):
        """Whether ``button`` is refused on every row of an inline table: its rows
        have no Site of their own and their parent is of every one, as for
        changing them (:func:`~djgentelella.scoped.global_row_denied`)."""
        if button.kind != 'process' or getattr(self, 'parent_model', None) is None \
                or self.row_button_site_field() or site_field_of(model):
            return False
        return global_row_denied(
            self.request.user, button_perms(button, model), self.get_parent_object(),
            getattr(self, 'parent_site_field', ''))

    def row_button_node(self):
        """The id of the node the rows belong to, or ``None``."""
        build = getattr(self, 'gtdesign_build', None) or getattr(self, 'build', None)
        return getattr(build, 'id', None)

    def check_permissions(self, request):
        if getattr(self, 'action', None) != 'run_row_button':
            return super().check_permissions(request)
        self.action = 'list'
        try:
            return super().check_permissions(request)
        finally:
            self.action = 'run_row_button'

    def _row_flags(self):
        inline = getattr(self, 'parent_field', None) is not None
        return list(self.get_row_buttons()), [
            (index, link) for index, link in enumerate(self.get_row_links())
            if link_per_row(link, inline)]

    def list(self, request, *args, **kwargs):
        response = super().list(request, *args, **kwargs)
        data = getattr(response, 'data', None)
        rows = data.get('data') if isinstance(data, dict) else None
        buttons, links = self._row_flags()
        if not rows or not (buttons or links):
            return response
        pks = [row.get('id', row.get('pk')) for row in rows]
        objects = {str(pk): obj for pk, obj in
                   self.get_queryset().in_bulk(
                       [pk for pk in pks if pk is not None]).items()}
        denied = {button.key for button in buttons
                  if self.row_button_parent_denied(button, self.get_queryset().model)}
        with prefetch_buttons([button for button in buttons
                               if button.key not in denied], request,
                              list(objects.values()), self.get_queryset().model,
                              [link for _index, link in links]):
            for pk, row in zip(pks, rows, strict=True):
                obj = objects.get(str(pk))
                flags = {'button_' + button.key: obj is not None
                         and button.key not in denied
                         and button_allowed(button, request, obj,
                                            self.row_button_site_field())
                         for button in buttons}
                flags.update({'link%d' % index: obj is not None and bool(
                    evaluate_condition(link.condition, request, obj))
                    for index, link in links})
                row['actions'] = {**(row.get('actions') or {}), **flags}
        return response

    @action(detail=True, methods=['post'],
            url_path=r'run/(?P<key>[a-z][a-z0-9_]*)', url_name='run-row-button')
    def run_row_button(self, request, *args, **kwargs):
        """Run the process of a button over its row."""
        key = kwargs.get('key')
        button = next((item for item in self.get_row_buttons()
                       if item.key == key and item.kind == 'process'), None)
        if button is None:
            raise Http404()
        pk = kwargs.get('pk')

        def read():
            try:
                row = self.row_button_object(pk)
            except (ValueError, TypeError, OverflowError, ValidationError):
                raise Http404() from None
            if self.row_button_parent_denied(button, type(row)):
                raise PermissionDenied()
            return row

        result = run_button(button, request, read, node=self.row_button_node(),
                            site_field=self.row_button_site_field())
        if not result.ok:
            return Response(pipeline.serializer_errors(result), status=400)
        url = result.url if result.url and url_has_allowed_host_and_scheme(
            result.url, allowed_hosts=None) else None
        return Response({'message': _('Done.'), 'redirect': url, 'refresh': True})
