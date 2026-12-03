"""Runtime components: what each ``type`` of design node does.

A :class:`RuntimeComponent` says where its nodes may go (``parent_types``,
``container``), validates their props (``props_schema``, :meth:`check_props`),
checks them against the project and turns them into a *build*
(:meth:`~RuntimeComponent.resolve`), and renders a build as final HTML
(:meth:`~RuntimeComponent.render`). Builds are dataclasses holding data --
model classes, field names, choices -- never source code: generating code is
djgentelella-editor's job, on top of the same components.

Components are registered in :mod:`djgentelella.designs.registry`.
"""

import copy
from dataclasses import dataclass, field

from django.apps import apps
from django.contrib.auth.models import Permission
from django.core.exceptions import ImproperlyConfigured
from django.db.models import Q
from django.utils.safestring import mark_safe
from django.utils.translation import gettext as _

from djgentelella.designs import conf, exposure, pipeline
from djgentelella.designs.forms import build_form, registered_lookups
from djgentelella.designs.jsonschema import Error, validate
from djgentelella.lov import get_lov
from djgentelella.lov_store import DBLOV
from djgentelella.models import ListOfValues
from djgentelella.sites import get_current_site, site_request

__all__ = ['Endpoint', 'Error', 'NodeBuild', 'ResolveContext', 'RuntimeComponent',
           'default_context_class']


@dataclass
class NodeBuild:
    """The build of a node that needs nothing but its own props."""

    id: str
    type: str
    props: dict = field(default_factory=dict)


@dataclass
class Endpoint:
    """A viewset served under ``gtapis/designs/<page>/<node>/<suffix>``.

    ``suffix`` is a DRF router prefix: ``''`` for the node itself, or
    ``'chart'``, ``'lookup/<model>'``... The viewset reads the page and the
    build it serves from ``request.gtdesign_page`` and ``request.gtdesign_build``.
    """

    suffix: str
    viewset: type
    basename: str


class RuntimeComponent:
    """A node type of the design tree, as djgentelella serves it."""

    type = ''
    label = ''
    icon = 'fa fa-square-o'
    #: Whether the node may have children.
    container = False
    #: Types of node it may be placed in; ``()`` means it is the root.
    parent_types = ('col',)
    #: JSON Schema of ``node["props"]``. ``x-widget`` hints are for the editor.
    props_schema = {'type': 'object', 'additionalProperties': False, 'properties': {}}
    #: Whether ``props.refresh`` of the page may draw it again
    #: (:mod:`djgentelella.designs.refresh`).
    refreshable = False
    #: Props of a node freshly dropped from the editor's palette.
    default_props = {}
    #: The props whose text may be translated (``document["translations"]``):
    #: dotted patterns, ``*`` for any list index or key. ``None`` means
    #: ``djgentelella.designs.translations.DEFAULT_TRANSLATABLE_PROPS``. Only
    #: texts the component escapes when it renders them belong here.
    translatable_props = None

    def check_props(self, node, path):
        """:class:`Error` list of the props' shape; by default, the schema."""
        props = node.get('props', {})
        return validate(props, self.props_schema, path + '.props')

    def resolve(self, node, rctx, path):
        """Check the node against the project and return its build.

        Report problems with ``rctx.error(path, message)``; the engine counts
        them, so returning a build after an error is fine.
        """
        return NodeBuild(node['id'], node['type'], dict(node.get('props') or {}))

    def render(self, build, rctx, children):
        """The node's final HTML, already escaped; ``children`` is safe HTML."""
        return mark_safe(children)

    def media(self, build, rctx):
        """``{'js': [urls], 'css': [urls], 'inline_js': str}``; all optional."""
        return {}

    def endpoints(self, build):
        """The :class:`Endpoint` list the node serves; most serve none."""
        return []

    #: Whether a ``facets`` panel may name a node of this type as its
    #: ``target``; it then asks :meth:`facets_source` what it filters.
    facets_target = False
    #: With :attr:`facets_target`: whether the panel may also filter a node
    #: of this type over an exposed ``model`` (no ``datasource``). The panel
    #: then counts through its own endpoint
    #: (:func:`~djgentelella.designs.factories.facets_viewset_for`), over the
    #: rows of the node's build -- its ``site_field`` included --, and the
    #: node follows the panel's state (``gtdesign:<node id>``) like a table.
    facets_model = False

    def facets_source(self, node, rctx, path):
        """The name of the DataSource (:mod:`djgentelella.datasources`) a
        facets panel over
        ``node`` counts and filters, or ``None`` after reporting why it cannot.

        Only asked when :attr:`facets_target` is true. ``node`` is the target
        as the document has it, not resolved yet. The panel talks to the data
        source API (``gtdatasource``), and shares the ``GTDataSourceState``
        group ``gtdesign:<node id>``: the target's widget must join that
        group to be filtered.
        """
        return None


class ResolveContext:
    """What a component sees while resolving or rendering one design."""

    def __init__(self, design, request=None, preview=False, *, site=None,
                 user=None, allow_templates=False):
        self.design = design
        self.request = request
        self.site = site if site is not None else (
            get_current_site(request) if request is not None else None)
        self.user = user if user is not None else getattr(request, 'user', None)
        #: Querysets go empty: the editor's preview shows structure, not rows.
        self.preview = preview
        #: Whether the ``html`` component may be a Django template (see
        #: :func:`djgentelella.designs.engine.page_trust`).
        self.allow_templates = allow_templates
        self.errors = []
        self._forms = {}
        #: ``{type: RuntimeComponent}`` the design is resolved with; ``None``
        #: means the registry's (:mod:`djgentelella.designs.registry`).
        #: :func:`~djgentelella.designs.engine.resolve` sets it.
        self.components = None
        #: The :class:`~djgentelella.designs.engine.ResolvedPage` being
        #: rendered; ``None`` while resolving.
        self.resolved = None

    def copy_for(self, request):
        """A copy of this context to render the same design for
        ``request``: the same class and attributes -- whatever a subclass's
        ``__init__`` took -- with that request, its site and user, and
        nothing collected yet (no errors, forms or resolved page).

        :func:`~djgentelella.designs.engine.render` calls it on the instance
        a page was resolved with. A subclass that keeps other state per
        request resets it here.
        """
        clone = copy.copy(self)
        if request is not self.request:
            clone.request = request
            clone.site = get_current_site(request) if request is not None else None
            clone.user = getattr(request, 'user', None)
        clone.errors = []
        clone._forms = {}
        clone.resolved = None
        return clone

    def error(self, path, message):
        """Report an error at ``path``."""
        self.errors.append(Error(path, str(message)))

    def has_errors_under(self, path):
        """Whether ``path`` or something inside it has an error."""
        return any(error.path == path or error.path.startswith(path + '.')
                   or error.path.startswith(path + '[') for error in self.errors)

    def exposure(self, label, path=None):
        """The :class:`~djgentelella.designs.exposure.Exposure` of ``label``,
        or ``None`` after reporting why the design cannot use it.

        The hook every component asks which models a design may use
        (:mod:`djgentelella.designs.exposure`):
        a subclass that answers otherwise (djgentelella-editor's, which takes
        every model) changes them all. With ``path=None`` nothing is
        reported: it only asks.
        """
        if path is None:
            if not isinstance(label, str) or '.' not in label:
                return None
            return exposure.get_exposure(label)
        if not isinstance(label, str) or '.' not in label:
            self.error(path, _('%r is not an "app.Model" label') % (label,))
            return None
        found = exposure.get_exposure(label)
        if found is not None:
            return found
        try:
            apps.get_model(label)
        except (LookupError, ValueError):
            self.error(path, _('unknown model %r') % (label,))
        else:
            self.error(path, _('model %r is not exposed to designs: call '
                               'djgentelella.designs.exposure.expose() on it from '
                               'a gtdesigns.py') % (label,))
        return None

    def model(self, label, path):
        """The model class of ``label``, only if it is exposed
        (:mod:`djgentelella.designs.exposure`)."""
        found = self.exposure(label, path)
        return found.model if found is not None else None

    def check_permissions(self, path, perms):
        """Report each of ``perms`` (``app.codename``) that does not exist,
        and an empty list, which ``AllPermissionByAction`` would read as
        "nobody".

        The hook of every permission a design names -- ``meta.permissions``
        (only when it has some) and the ``perms`` of the components with
        data. By default they are looked up in ``auth_permission``; a
        subclass can read them elsewhere (the models' ``Meta``, before
        ``migrate``).
        """
        if not perms:
            self.error(path, _('cannot be empty: AllPermissionByAction refuses an '
                               'action without permissions'))
            return
        query = Q(pk__in=[])
        for perm in perms:
            app_label, _dot, codename = str(perm).partition('.')
            query |= Q(content_type__app_label=app_label, codename=codename)
        found = {'%s.%s' % pair for pair in Permission.objects.filter(query)
                 .values_list('content_type__app_label', 'codename')}
        for perm in perms:
            if perm not in found:
                self.error(path, _('unknown permission %r') % (perm,))

    def lookups(self, model):
        """Basenames of the select2 lookups a design may use for ``model``,
        the first one preferred: what autocomplete widgets of its forms and
        the filters of its tables' relation columns are built with.

        By default the lookups registered in a ``gtselects.py``; a subclass
        can offer others (djgentelella-editor generates them).
        """
        return registered_lookups(model)

    def component(self, node_type):
        """The :class:`RuntimeComponent` of ``node_type`` the design is
        resolved with, or ``None``."""
        if self.components is None:
            # The registry imports the components with data, which import
            # this module.
            from djgentelella.designs import registry  # noqa: PLC0415 -- circular
            return registry.get_component(node_type)
        return self.components.get(node_type)

    def row_link(self, link, model, path):
        """The :class:`~djgentelella.designs.builds.RowLink` of ``link`` --
        one item of a table's ``row_links``, its ``condition`` already
        checked -- for rows of ``model``, or ``None`` after reporting why
        it cannot be one (``self.error(path, ...)``).

        The hook of every row link a design names. By default it is
        :func:`~djgentelella.designs.data_components.resolve_row_link`: a
        URL name of the project, a published design page or a flow. A
        subclass can resolve them otherwise -- djgentelella-editor links
        pages and flows it generates next to the design -- and call
        ``super()`` for the rest.
        """
        # The components with data import this module.
        from djgentelella.designs.data_components import (  # noqa: PLC0415 -- circular
            resolve_row_link,
        )
        return resolve_row_link(self, link, model, path)

    def flow(self, name, path=None):
        """The :class:`~djgentelella.flows.base.Flow` called ``name`` for the
        design's Site, or ``None`` -- reporting why at ``path`` when one is
        given. A name without a dot is one of the design's ``app``, the way
        djgentelella-editor names the flows it designs (``<app>.<slug>``).

        The hook of every flow a design names (a ``flow_kanban`` board, a
        ``flow:`` row link). By default the flows registered in Python and
        the published ``FlowDefinition`` of the Site
        (:func:`~djgentelella.flows.base.get_flow`). A subclass can answer
        with flows that are not published yet -- djgentelella-editor builds
        them from the flow designs of the app, to validate a page without
        the database -- and call ``super()`` for the rest.
        """
        if not apps.is_installed('djgentelella.flows'):
            if path is not None:
                self.error(path, _('%r needs djgentelella.flows in INSTALLED_APPS')
                           % (name,))
            return None
        # Optional app: only importable when it is installed (checked above).
        from djgentelella.flows.base import get_flow  # noqa: PLC0415 -- optional app
        found = get_flow(name, site=self.site)
        if found is None and '.' not in name and self.design.get('app'):
            found = get_flow('%s.%s' % (self.design['app'], name), site=self.site)
        if found is None and path is not None:
            self.error(path, _('no flow %r (djgentelella.flows)') % (name,))
        return found

    def branch_target(self, target, path=None, *, event=pipeline.ON_SUBMIT,
                      model=None):
        """The :class:`~djgentelella.designs.pipeline.BranchBuild` (without
        its condition) of the ``to`` of a pipeline branch, or ``None`` after
        reporting why at ``path`` (the path of ``to``).

        The hook of every branch target a design names. By default
        :func:`~djgentelella.designs.pipeline.resolve_branch_target`: a
        published page, a flow, a URL name or a local path. A subclass can
        answer for targets it knows otherwise (djgentelella-editor, the pages
        it generates) and call ``super()`` for the rest.
        """
        return pipeline.resolve_branch_target(self, target, path, event, model)

    def pipeline_step(self, name, path=None):
        """The :class:`~djgentelella.designs.pipeline.Process` registered as
        ``name``, or ``None`` -- reporting why at ``path`` when one is given.

        The hook of every step of a ``pipeline`` a design names. By default
        the steps registered with
        :func:`~djgentelella.designs.pipeline.register_process`; a subclass
        can answer with steps it knows otherwise (djgentelella-editor, those
        of the app it generates) and call ``super()`` for the rest.
        """
        found = pipeline.get_process(name)
        if found is None and path is not None:
            self.error(path, _('no pipeline step %r is registered') % (name,))
        return found

    def lov(self, name, path=None):
        """The :class:`~djgentelella.lov.LOV` called ``name`` -- of the design's
        Site, global, in code or, not there yet, of any Site -- or ``None``,
        reporting why at ``path`` when one is given. Publishing also asks for it
        in the Site. Nothing of it is run.

        The hook of every LOV a design names.
        """
        try:
            return get_lov(name, self.site)
        except LookupError:
            pass
        row = ListOfValues.objects.filter(name=name, enabled=True).first()
        if row is not None:
            return DBLOV(row)
        if path is not None:
            self.error(path, _('no list of values %r') % (name,))
        return None

    def form(self, key, path):
        """The :class:`~djgentelella.designs.forms.FormBuild` of ``forms[key]``."""
        forms = self.design.get('forms') or {}
        if key not in forms:
            self.error(path, _('no form %r in "forms"') % (key,))
            return None
        if key not in self._forms:
            self._forms[key] = build_form(key, forms[key], self, '$.forms.' + key)
        return self._forms[key]

    def source_columns(self, source):
        """``{name: Column}`` of the data source ``source`` as this design
        sees it, or ``None`` when they cannot be read.

        With a request, its columns for it; without one -- a page of a Site
        validated or published offline -- those for :attr:`site`
        (:meth:`~djgentelella.datasources.base.DataSource.columns_for_site`),
        so a source whose columns depend on the Site validates; with
        neither, ``source.column_map(None)``.
        """
        # Optional app: only importable when it is installed (the source
        # comes from it).
        from djgentelella.datasources.base import (  # noqa: PLC0415 -- optional app
            source_column_map,
        )
        try:
            return source_column_map(source, self.request, site=self.site)
        except Exception:  # noqa: BLE001 -- a function source may need a request
            return None

    def datasource(self, name, path):
        """The DataSource ``name`` (:mod:`djgentelella.datasources`), or
        ``None`` after an error."""
        if not apps.is_installed('djgentelella.datasources'):
            self.error(path, _('data source %r needs djgentelella.datasources in '
                               'INSTALLED_APPS') % (name,))
            return None
        # Optional app: only importable when it is installed (checked above).
        from djgentelella.datasources.base import (  # noqa: PLC0415 -- optional app
            get_datasource,
        )
        try:
            # Publishing has no request: the sources of the Site are asked for.
            source = get_datasource(name, self.request or site_request(self.site))
        except (KeyError, LookupError):
            source = None
        if source is None:
            self.error(path, _('unknown data source %r') % (name,))
        elif self.request is not None and not source.has_permission(self.request):
            self.error(path, _('no permission for data source %r') % (name,))
            return None
        return source


def default_context_class():
    """The :class:`ResolveContext` class a design is resolved with when the
    caller gives none: ``GT_DESIGNS_RESOLVE_CONTEXT``
    (:func:`djgentelella.designs.conf.resolve_context_class`), or
    :class:`ResolveContext` itself. ``ImproperlyConfigured`` when the
    setting is not a subclass of it."""
    context = conf.resolve_context_class()
    if context is None:
        return ResolveContext
    if not isinstance(context, type) or not issubclass(context, ResolveContext):
        raise ImproperlyConfigured('GT_DESIGNS_RESOLVE_CONTEXT must be a '
                                   'ResolveContext subclass, not %r' % (context,))
    return context
