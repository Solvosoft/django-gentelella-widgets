"""Regions drawn again without loading the page: ``props.refresh`` of the root::

    "refresh": [{"on": "saved", "node": "orders", "nodes": ["total", "cards"]},
                {"on": "event", "name": "shop:loaded", "nodes": ["total"]},
                {"every": 60, "nodes": ["total"]}]

``saved``, ``deleted``, ``row_button`` and ``moved`` (a card of a board) happen in
``node``; ``event`` is a DOM event of the document, for the project's own script.
A table or the cards read their rows again; a stat or the metric cards, their
HTML from ``gtapis/designs/<page>/<node>/_html/`` (:func:`node_html`), with the
rules of the page and of the node, its ``before_render`` pipeline included.
"""

import json

from django.core.exceptions import PermissionDenied
from django.http import Http404, JsonResponse
from django.template.loader import render_to_string
from django.utils.translation import gettext as _
from django.views import View

#: Less often than this, not a load for the server (seconds).
MIN_EVERY, MAX_EVERY = 15, 86400
MAX_REFRESH, MAX_NODES = 20, 20
NODE_EVENTS = ('saved', 'deleted', 'row_button', 'moved')
SCRIPT = 'gentelella/js/designs/refresh.js'
#: The request says it is one of these, so it counts as no activity.
HEADER = 'X-GT-Refresh'

_NODES = {'type': 'array', 'minItems': 1, 'maxItems': MAX_NODES,
          'items': {'type': 'string', 'minLength': 1}}
REFRESH_SCHEMA = {
    'type': 'array', 'maxItems': MAX_REFRESH, 'x-widget': 'refresh',
    'title': 'Regions drawn again',
    'items': {
        'type': 'object', 'required': ['nodes'], 'additionalProperties': False,
        'properties': {
            'on': {'enum': [*NODE_EVENTS, 'event']},
            'node': {'type': 'string', 'minLength': 1},
            'name': {'type': 'string', 'pattern': r'^[a-z][a-zA-Z0-9_:.-]{0,60}$'},
            'every': {'type': 'integer', 'minimum': MIN_EVERY, 'maximum': MAX_EVERY},
            'nodes': _NODES,
        },
    },
}


def resolve_refresh(rctx, props, path, nodes):
    """The ``refresh`` prop checked against ``nodes`` (``{id: type}``): a list of
    dicts."""
    # The registry imports the components, which import this module.
    from djgentelella.designs.registry import (  # noqa: PLC0415 -- circular
        get_components,
    )
    components = get_components()
    result = []
    for index, item in enumerate(props.get('refresh') or []):
        at = '%s.props.refresh[%d]' % (path, index)
        event = item.get('on')
        before = len(rctx.errors)
        if (event is None) == (item.get('every') is None):
            rctx.error(at, _('give "on" or "every", one of them'))
        if event in NODE_EVENTS and item.get('node') not in nodes:
            rctx.error(at + '.node', _('%r is not a node of this page')
                       % (item.get('node'),))
        if event == 'event' and not item.get('name'):
            rctx.error(at + '.name', _('an event needs its name'))
        if event == 'event' and item.get('name') == 'gtdesign:refreshed':
            rctx.error(at + '.name', _('what is drawn again would draw itself again'))
        for name in item['nodes']:
            component = components.get(nodes.get(name))
            if component is None or not component.refreshable:
                rctx.error(at + '.nodes', _('%r is not a node that can be drawn '
                                            'again') % (name,))
        if len(rctx.errors) == before:
            result.append(dict(item))
    return result


def refresh_config(build):
    """The rules for the browser, inside a ``script`` element."""
    return json.dumps(build.refresh).replace('<', '\\u003c')


def refused(status):
    """The JSON answer, never cached, of a refresh that is refused."""
    response = JsonResponse({'detail': _('Not found.') if status == 404 else
                             _('You do not have permission to perform this action.')},
                            status=status)
    response['Cache-Control'] = 'no-store'
    return response


def node_html(request, page, resolved, node_id):
    """The answer of ``<node>/_html/``: ``{"html"}``."""
    # They import the components, which import this module.
    from djgentelella.designs import (  # noqa: PLC0415 -- circular
        engine,
        pipeline,
        views,
    )
    if request.method != 'GET':
        return refused(403)
    node = resolved.nodes.get(node_id)
    if node is None or not node.component.refreshable:
        return refused(404)
    try:
        parent = views.parent_object(request, resolved, request.GET.get('parent'))
    except Http404:
        return refused(404)
    except PermissionDenied:
        return refused(403)
    request.gtdesign_page, request.gtdesign_parent = page, parent
    # What guards the page guards its parts.
    outcome = pipeline.before_render(resolved, request, page=page, parent=parent)
    if outcome is not None:
        if not outcome.ok or outcome.url:
            return refused(403)
        request.gtdesign_pipeline = {**outcome.values, **outcome.context}
    if not resolved.node_visible(node_id, request, parent):
        return refused(403)
    response = JsonResponse({'html': str(engine.render_node(resolved, request, node))})
    response['Cache-Control'] = 'no-store'
    return response


def region_html_view_for(build, *, perms, parent=''):
    """The view of ``_html/`` for code without a published page: a class of
    :class:`RegionHtmlView` over the build of a stat or of the metric cards.

    ``perms`` are those of the page it is in, besides the build's own; ``parent``
    is the URL kwarg of the parent of an inline node (``build.parent_model``).
    """
    # They import the components, which import this module.
    from djgentelella.designs import factories  # noqa: PLC0415 -- circular
    if build.type not in ('stat', 'metrics'):
        raise ValueError('%r has no HTML to draw again' % (build.type,))
    bases = (factories.BuildParentMixin, RegionHtmlView) if parent \
        else (RegionHtmlView,)
    return type('RegionHtml', bases, {
        '__module__': __name__, 'build': build, 'page_perms': tuple(perms),
        'parent_url_kwarg': parent or 'parent_pk', 'has_parent': bool(parent)})


class RegionHtmlView(View):
    """``GET``: ``{"html"}`` of :attr:`build`, as :func:`node_html`. Without
    permissions declared it is refused."""

    build = None
    page_perms = ()
    has_parent = False

    def dispatch(self, request, *args, **kwargs):
        if request.method != 'GET':
            return refused(403)
        perms = list(self.page_perms)
        if not request.user.is_authenticated or not perms or \
                not request.user.has_perms(perms):
            return refused(403)
        try:
            if self.has_parent:
                self.get_parent_object()
        except Http404:
            return refused(404)
        except PermissionDenied:
            return refused(403)
        context = self.get_region_context()
        if context is None:
            return refused(403)
        response = JsonResponse({'html': render_to_string(context['template'],
                                                          context)})
        response['Cache-Control'] = 'no-store'
        return response

    def get_region_context(self):
        """The page context of the build for the request, or ``None``."""
        from djgentelella.designs.data_components import (  # noqa: PLC0415 -- circular
            stat_page_context,
        )
        from djgentelella.designs.regions import (  # noqa: PLC0415 -- circular
            region_page_context,
        )
        if self.build.type == 'stat':
            return stat_page_context(self.build, self.request)
        return region_page_context(self.build, self.request, self.request.path)
