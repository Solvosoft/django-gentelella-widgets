"""The builds of the components with data: what a node resolves to.

They hold data -- model classes, field names, permissions, choices -- and
never source code: ``ChartBuild`` keeps ``group_by='available_since'`` and
``period='month'``, not ``"TruncMonth('available_since')"``. The runtime
(:mod:`djgentelella.designs.factories`) builds serializers, filters and
viewsets from them while serving; djgentelella-editor derives the text of its
generated code from the same data.

Every build carries the hash of the document it comes from (``page_hash``):
with the node id it is the key the factories cache their classes by, so a
page published again with a different document gets new classes. That is
all it is: nothing checks it against a document, and a build written as code
may set any stable string (djgentelella-editor sets ``'<app>.<slug>'``), as
long as two different builds of one node id never share it in a process.
"""

from dataclasses import dataclass, field

from djgentelella.designs.components import NodeBuild

__all__ = ['ACTION_PERMISSIONS', 'AGGREGATES', 'CHART_TYPES', 'CRUD_PERMISSIONS',
           'CRUD_VIEWS', 'ChartBuild', 'CrudBuild', 'DataBuild', 'FacetsBuild',
           'NotifyAction', 'NotifyBuild', 'ObjectManagementBuild', 'PERIODS',
           'ROW_ACTIONS', 'RowLink', 'StatBuild', 'TABLE_ACTIONS']

#: ObjectManagement actions and the model permission each one needs by default.
ACTION_PERMISSIONS = {
    'list': 'view',
    'retrieve': 'view',
    'detail_template': 'view',
    'get_values_for_update': 'change',
    'create': 'add',
    'update': 'change',
    'partial_update': 'change',
    'destroy': 'delete',
}
#: The kinds of chart, as djgentelella.chartjs classes know them.
CHART_TYPES = ('bar', 'horizontal_bar', 'line', 'pie', 'doughnut')
AGGREGATES = ('count', 'sum', 'avg', 'min', 'max')
#: Periods a date can be grouped or compared by (djgentelella.datasources).
PERIODS = ('day', 'week', 'month', 'quarter', 'year')
#: The actions of a table a condition can refuse (``action_conditions``),
#: and the viewset actions each one covers.
TABLE_ACTIONS = {
    'create': ('create',),
    'update': ('update', 'partial_update', 'get_values_for_update'),
    'destroy': ('destroy',),
    'retrieve': ('retrieve', 'detail_template'),
}
#: The actions of a table on one row (:data:`TABLE_ACTIONS`).
ROW_ACTIONS = ('update', 'destroy', 'retrieve')
#: The pages of a classic CRUD and the model permission of each one.
CRUD_VIEWS = ('list', 'create', 'detail', 'update', 'delete')
CRUD_PERMISSIONS = {'list': 'view', 'detail': 'view', 'create': 'add',
                    'update': 'change', 'delete': 'delete'}


@dataclass
class DataBuild(NodeBuild):
    """What every component with data has."""

    #: sha256 of the document (``Page.hash``); with ``id``, the factories'
    #: cache key -- only that (any stable string will do, see above).
    page_hash: str = ''
    #: Resolved for the editor's preview: no rows, sample data.
    preview: bool = False
    title: str = ''
    #: The columns a data source over the node's model offers: the fields its
    #: exposure allows, for the filters, facets and aggregates of the
    #: parameter document of :mod:`djgentelella.datasources.query`.
    columns: list = field(default_factory=list)
    #: The ``on_submit`` :class:`~djgentelella.designs.pipeline.PipelineBuild`
    #: of a component with a form (``props.pipeline``), or ``None``.
    pipeline: object = None


@dataclass
class RowLink:
    """A per row link to a page about one object.

    Either ``url_name`` -- a URL of the project that takes the row pk --,
    ``page`` -- the path of a design page with ``meta.parent`` -- or
    ``flow`` -- the name of a flow of djgentelella.flows over the row's
    model: its ``flow_detail``, or with ``transition`` the page that runs
    that transition.
    """

    title: str
    icon: str = 'fa fa-external-link'
    url_name: str = ''
    page: str = ''
    flow: str = ''
    transition: str = ''
    #: A condition of :mod:`djgentelella.authorization`: the link only shows
    #: where it holds.
    condition: object = None
    #: ``'row'``: the condition is evaluated with each row, in an inline table
    #: too (there it is evaluated with the object of the page otherwise).
    on: str = ''


@dataclass
class RowButton:
    """A button on each row (:mod:`djgentelella.designs.row_buttons`): a
    ``link`` (``url_name``, ``page`` or ``flow``, as :class:`RowLink`) or a
    ``process`` -- ``target``, a registered step, with its ``params``."""

    key: str
    label: str
    icon: str = 'fa fa-bolt'
    kind: str = 'process'
    target: str = ''
    params: dict = field(default_factory=dict)
    #: A condition of :mod:`djgentelella.authorization`, evaluated with the row.
    condition: object = None
    confirm: str = ''
    #: ``app.codename``, every one; empty: changing the row.
    perms: list = field(default_factory=list)
    url_name: str = ''
    page: str = ''
    flow: str = ''
    transition: str = ''
    #: The step as the design resolved it; ``None``: the one registered.
    process: object = None


@dataclass
class NotifyAction:
    """One notification of a table: on ``event``, ``kind`` to ``to``."""

    event: str
    kind: str
    to: list
    code: str = ''
    subject: str = ''
    message: str = ''
    message_type: str = 'info'

    @property
    def email(self):
        """Whether the notice is an email."""
        return self.kind == 'email'


@dataclass
class NotifyBuild:
    """The notices a component sends when its rows change."""

    model: type
    actions: list = field(default_factory=list)
    #: The fields of the row the texts can read (those its exposure allows).
    fields: list = field(default_factory=list)

    @property
    def events(self):
        """The events some action waits for."""
        return [action.event for action in self.actions]

    def actions_for(self, event):
        """The actions of an event."""
        return [action for action in self.actions if action.event == event]


@dataclass
class ObjectManagementBuild(DataBuild):
    """A DataTable of a model with create, update, detail and delete modals."""

    model: type = None
    #: The :class:`~djgentelella.designs.forms.FormBuild` of the modals.
    form: object = None
    list_fields: list = field(default_factory=list)
    search_fields: list = field(default_factory=list)
    ordering: list = field(default_factory=list)
    #: ``{viewset action: [app.codename, ...]}``, every one required.
    perms: dict = field(default_factory=dict)
    #: Inline: the rows are the children of the page's parent object, through
    #: this foreign key.
    parent_field: str = None
    parent_model: type = None
    #: What reaching a parent's rows needs: the parent model's view perms.
    parent_perms: list = field(default_factory=list)
    #: The ``site_field`` the parent model was exposed with: only a parent of
    #: the request's Site (or a global one) is reached, another is a 404.
    parent_site_field: str = ''
    row_links: list = field(default_factory=list)
    notify: NotifyBuild = None
    #: ``{list field: select2 lookup basename}`` of the relation columns that
    #: can be filtered with an autocomplete.
    lookups: dict = field(default_factory=dict)
    #: ``{list field: condition}`` and ``{action: condition}``, see
    #: :mod:`djgentelella.designs.conditions`; actions are ``create``,
    #: ``update``, ``destroy`` and ``retrieve``.
    column_conditions: dict = field(default_factory=dict)
    action_conditions: dict = field(default_factory=dict)
    #: Optimistic locking of the update modal (:mod:`djgentelella.locking`):
    #: the viewset gets ``OptimisticLockMixin``.
    optimistic_lock: bool = False
    #: ``OptimisticLockMixin.optimistic_lock_required``: an update without
    #: the version is refused (428).
    optimistic_lock_required: bool = False
    #: List mode: the name of the data source whose rows it shows, read
    #: only, instead of a model and a form (``model`` is then the source's
    #: ``project_model``, or None). See :mod:`djgentelella.designs.
    #: source_tables`.
    datasource: str = ''
    #: List mode: the columns shown, as the browser draws them
    #: (``{name, title, kind, choices?}``).
    source_columns: list = field(default_factory=list)
    #: A foreign key of ``model`` to ``sites.Site``: the rows are those of
    #: the request's Site and the global ones, and a new row gets the Site.
    site_field: str = ''
    #: ``{column: header}`` instead of the name of the field
    #: (``props.column_labels``), already in the active language.
    column_labels: dict = field(default_factory=dict)
    #: :class:`RowButton` list.
    row_buttons: list = field(default_factory=list)
    #: List mode: ``computed`` and ``break`` of the document
    #: (:mod:`djgentelella.designs.computed`), as plain dicts.
    computed: list = field(default_factory=list)
    break_by: list = field(default_factory=list)
    #: The formats of the export button (:class:`~djgentelella.objectexport.
    #: ExportMixin`), with the permissions of the list.
    export_formats: list = field(default_factory=list)
    #: The actions on one row, whose conditions about the object are
    #: evaluated with each row (:func:`~djgentelella.designs.conditions.
    #: row_conditions`). A class attribute, not a field.
    row_actions = ROW_ACTIONS

    @property
    def inline(self):
        """Whether the rows belong to the object of the page."""
        return self.parent_field is not None

    @property
    def list_only(self):
        """Whether it only lists the rows of a data source: no form, so no
        create, update, detail or delete."""
        return bool(self.datasource) and self.form is None


@dataclass
class ChartBuild(DataBuild):
    """One aggregate of a model or a data source, grouped by a column."""

    model: type = None
    #: Name of a djgentelella.datasources data source, instead of ``model``.
    datasource: str = ''
    chart: str = 'bar'
    group_by: str = ''
    #: For a date ``group_by``: one of :data:`PERIODS`.
    period: str = None
    aggregate: str = 'count'
    value_field: str = None
    limit: int = 10
    perms: list = field(default_factory=list)
    #: The id of a ``facets`` panel of the page the chart follows, as the
    #: table it filters does; ``''``: the chart shows every row.
    facets: str = ''
    #: The node the panel filters: the chart joins its group of facets
    #: (``gtdesign:<facets_target>``) in the browser.
    facets_target: str = ''
    #: The columns of the panel: the only ones a filter of the chart's
    #: endpoint (``gtfilters``) may name.
    facet_columns: list = field(default_factory=list)
    #: The ``column_conditions`` of the node the panel filters: a facet over
    #: a column it hides for the request is refused. Copied when the page is
    #: resolved, so code generated from it needs no published page.
    facet_conditions: dict = field(default_factory=dict)
    #: Computed columns of its data source (dicts).
    computed: list = field(default_factory=list)

    @property
    def circular(self):
        """Whether the chart has no axes."""
        return self.chart in ('pie', 'doughnut')


@dataclass
class StatBuild(DataBuild):
    """A tile with one number, optionally compared with the previous period."""

    subtitle: str = ''
    icon: str = 'fa fa-cubes'
    model: type = None
    datasource: str = ''
    aggregate: str = 'count'
    value_field: str = None
    #: The date column and the period of the comparison, or ``None``.
    compare_field: str = None
    period: str = 'month'
    perms: list = field(default_factory=list)
    #: Computed columns of its data source (dicts).
    computed: list = field(default_factory=list)


@dataclass
class CrudBuild(DataBuild):
    """djgentelella's classic CRUD (``CRUDView``): server rendered pages."""

    model: type = None
    form: object = None
    list_fields: list = field(default_factory=list)
    search_fields: list = field(default_factory=list)
    #: The fields of the detail page.
    detail_fields: list = field(default_factory=list)
    views: list = field(default_factory=lambda: list(CRUD_VIEWS))
    #: ``{view: [app.codename, ...]}``.
    perms: dict = field(default_factory=dict)
    #: ``'embed'``: the list in the page; ``'link'``: a tile opening it.
    mode: str = 'embed'
    paginate_by: int = 10
    #: ``{list or detail field: condition}`` and ``{page: condition}``,
    #: see :mod:`djgentelella.designs.conditions`; pages are ``create``,
    #: ``detail``, ``update`` and ``delete``.
    column_conditions: dict = field(default_factory=dict)
    action_conditions: dict = field(default_factory=dict)
    #: Optimistic locking of the update page (:mod:`djgentelella.locking`):
    #: ``CRUDView.optimistic_lock``.
    optimistic_lock: bool = False
    #: ``CRUDView.optimistic_lock_required``: a form without the version is
    #: refused.
    optimistic_lock_required: bool = False
    #: A foreign key of ``model`` to ``sites.Site``: the pages show the
    #: objects of the request's Site and the global ones (another one is a
    #: 404), and a new object gets the Site.
    site_field: str = ''
    #: ``{field: header}`` of the list and the detail (``props.column_labels``):
    #: ``CRUDView.column_labels``.
    column_labels: dict = field(default_factory=dict)


@dataclass
class FacetsBuild(DataBuild):
    """A facets panel over the rows of another node, a table."""

    #: Id of the table node it filters.
    target: str = ''
    #: Here, the columns with a facet: the panel offers nothing else.
    columns: list = field(default_factory=list)
    model: type = None
    perms: list = field(default_factory=list)
    #: Whether the target is an inline table: the facets then count the
    #: children of the page's parent.
    inline: bool = False
    #: For a target of another component (``facets_target``): the data
    #: source its rows come from, served by the data source API.
    datasource: str = ''
    #: The build of the table it filters, for code that serves the panel
    #: without a published page (:func:`~djgentelella.designs.factories.
    #: facets_viewset_for`); ``None``: the one of the page of the request.
    target_build: object = None
