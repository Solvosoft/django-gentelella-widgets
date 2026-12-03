Data sources
============

A **data source** is a Python object that names a set of rows, the columns it
exposes and who may read them. It is what an Oracle APEX region gets from a
``SELECT``, written with the ORM instead of SQL. On top of a data source
djgentelella runs a query engine driven by a JSON document (filters, search,
ordering, grouping, aggregates, pivot and facets), exports the result as CSV,
XLSX, JSON or PDF, and serves both as REST endpoints that a table, a facets
panel and an export menu consume.

Data sources live in ``djgentelella.datasources``, an app with no models:

.. code:: python

    INSTALLED_APPS = [
        ...
        'djgentelella',
        'rest_framework',
        'djgentelella.datasources',   # app label: gtdatasources
    ]

The XLSX export needs ``openpyxl``, the ODS one ``odfpy`` (without it, there is none) and the PDF export ``xhtml2pdf`` (0.2.28 or
later); install them with the extras ``pip install "djgentelella[export,pdf]"``.
CSV and JSON need nothing.

Declaring a data source
-----------------------

Write them in ``<app>/gtdatasources.py``. The module is imported from
``AppConfig.ready()``, like ``gtflows.py``, so the sources exist in management
commands and Celery workers too.

.. code:: python

    from djgentelella.datasources.base import (
        Column, FunctionDataSource, ModelDataSource, register_datasource)

    from . import models

    # A model, all of its fields.
    register_datasource(ModelDataSource(models.Order))

    # A subclass, registered with no arguments.
    @register_datasource
    class CustomerSource(ModelDataSource):
        model = models.Customer
        name = 'sales.customers'
        fields = ['id', 'name', 'country', 'country__region', 'created']
        site_field = 'site'

    # Rows computed in Python: any function that returns a queryset.
    def overdue(request):
        return models.Invoice.objects.filter(due__lt=date.today(), paid=False)

    register_datasource(FunctionDataSource(overdue, [
        Column('number', 'Number', 'string'),
        Column('customer', 'Customer', 'fk'),
        Column('total', 'Total', 'decimal'),
        Column('due', 'Due', 'date'),
    ], name='sales.overdue', perms=['sales.view_invoice']))

``get_datasource('sales.customers')`` returns a registered source and
``register_datasource`` replaces a name that already exists.

ModelDataSource
~~~~~~~~~~~~~~~

``ModelDataSource(model, *, name=None, label=None, fields=None, exclude=(),
queryset=None, perms=None, site_field=None, columns=None)``; every argument can
be a class attribute instead.

``name``
    Registry key; ``<app_label>.<model_name>`` by default.
``fields`` / ``exclude``
    The columns. By default every concrete field and forward many-to-many.
    A field can be an ORM path across relations, ``'country__name'``.
``queryset``
    Base queryset, ``model._default_manager.all()`` by default.
``perms``
    Permissions the user needs, all of them. ``None`` (the default) means the
    model's ``view`` permission; ``[]`` means nobody is checked, anonymous
    users included.
``site_field``
    The field holding a ``django.contrib.sites`` Site. Rows are limited to the
    current Site and to the global ones (field empty), with the same rule the
    menus and settings follow: the current Site is
    ``djgentelella.sites.get_current_site(request)`` (``request.site``, else
    the Site of the host, never ``SITE_ID``; see :doc:`sites`).
``columns``
    Extra or replacement ``Column`` objects, by name.

The column kind comes from the model field:

==============================================  ============
Field                                           Kind
==============================================  ============
``CharField``, ``EmailField``, ``UUIDField``…   ``string``
``TextField``                                   ``text``
``IntegerField`` and the rest of its family     ``integer``
``DecimalField``, ``FloatField``                ``decimal``
``BooleanField``                                ``boolean``
``DateField``                                   ``date``
``DateTimeField``                               ``datetime``
``ForeignKey``, ``OneToOneField``               ``fk``
``ManyToManyField``                             ``m2m``
any field with ``choices``                      ``choices``
``JSONField``                                   ``json``
==============================================  ============

Numeric columns are ``aggregatable`` unless they are the primary key;
many-to-many columns are not ``sortable``; file fields are not
``filterable``. A ``GTPointField`` (``"lat,lng"``) is a ``string`` column
with ``extra={'point': True}``: what a map reads its points from.

Writing one by hand
~~~~~~~~~~~~~~~~~~~

Anything that answers three questions is a data source:

.. code:: python

    class DataSource:
        name: str
        label: str
        def columns(self, request) -> list[Column]: ...
        def get_queryset(self, request) -> QuerySet: ...  # already filtered
        def has_permission(self, request) -> bool: ...    # checks self.perms

``perms`` on ``DataSource`` and ``FunctionDataSource`` is ``None`` by
default, which lets in **any authenticated user** and nobody else. A list
asks for all of its permissions (and a logged-in user); ``perms=[]`` opens
the source to anyone, anonymous users included, so a public source is always
written as such. ``ModelDataSource`` turns ``None`` into the model's ``view``
permission instead. ``FunctionDataSource`` checks the permission before it
calls its function, so ``fn`` never runs for a user without it: its
``get_queryset`` then returns ``model._default_manager.none()`` if the source
was given ``model=``, and raises ``PermissionDenied`` otherwise. Remember that ``djgentelella.urls`` serves every
registered source (see `REST API`_).

**Columns for a Site, without a request.** A design page of a Site is
validated and published without a request (``publishing.validate(document,
site=...)``, ``gtdesigns_publish``). The engine then asks
``source.columns_for_site(site)``, which by default is
``columns(site_request(site))`` -- a synthetic request of that Site with an
anonymous user (:doc:`sites`) --, so a source whose columns depend on the
Site of the request validates the same as when it serves. When it has no
columns for that Site (an App being imported, whose sources come after its
pages), ``columns(None)`` is used, as before. A source may override it. ``source_column_map(source, request=None, *, site=None)`` is the
same lookup as a function: for the request; without one, for the Site; with
neither, ``column_map(None)``.

``search_mode`` (``'auto'``, ``'fulltext'`` or ``'icontains'``) and
``search_config`` (the PostgreSQL text search configuration, such as
``'spanish'``) tune the search.

Sources that do not live in the project's database
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

A source can read its rows from somewhere else -- an external API, a file, a
computation -- as long as ``get_queryset`` answers a queryset (djodo, for
one, loads the rows of a REST API into an in-memory SQLite table). Three
hooks make that fit:

``project_model``
    The model of the project behind the source: its rows are rows of that
    model and their pks its pks, so a row link, an edit or a ``pk__in`` reach
    them. ``ModelDataSource`` and ``FunctionDataSource`` answer their
    ``model``; any other source answers ``None`` unless it says otherwise,
    and then the components only read it (see the read-only tables of
    :doc:`designs`). djgentelella used to read ``getattr(source, 'model',
    None)`` for this: a ``model`` attribute is still read when there is no
    ``project_model``, with a ``DeprecationWarning`` -- declare
    ``project_model = None`` on a source whose ``model`` is something else.
    ``project_model_of(source)`` reads it for any object.

``get_queryset(request, params=None)``
    A source whose ``get_queryset`` takes ``params`` gets the parameter
    document the query functions are about to apply, normalized by
    ``parse_params`` (``None`` when there is none). ``apply_params``,
    ``aggregate``, ``pivot``, ``facets``, the exports and the API all read
    the rows through ``query.source_queryset(source, request, params)``,
    which passes it only to a source whose signature has it, so the other
    sources are called as always. It is a hint, to narrow what the source
    reads (filters an API understands): the queryset may hold more rows than
    the filters select, never fewer, because the filters, the search and the
    ordering are applied on it all the same. ``facets`` hands each facet the
    document without that facet's own filter, or it would only count the
    values already picked.

``DataSourceUnavailable``
    What ``get_queryset`` (or the evaluation of its queryset) raises when the
    rows cannot be read right now: the API is down, it timed out, it answered
    garbage. Not a bad request -- that is a ``ValidationError``, a 400 --
    but a DRF ``APIException``, so every endpoint of djgentelella answers it
    with ``{"detail": ...}`` and **503**; ``status=502`` when the upstream
    answered something unusable, ``status=504`` when it did not answer in
    time, and ``retry_after=<seconds>`` for a ``Retry-After`` header.

.. code:: python

    from djgentelella.datasources.base import (
        Column, DataSource, DataSourceUnavailable, register_datasource)

    @register_datasource
    class Rates(DataSource):
        name = 'finance.rates'
        project_model = None

        def columns(self, request):
            return [Column('currency', 'Currency', 'string'),
                    Column('rate', 'Rate', 'decimal')]

        def get_queryset(self, request, params=None):
            wanted = [f['value'] for f in (params or {}).get('filters', [])
                      if f['column'] == 'currency' and f['op'] == 'eq']
            try:
                return load_rates(only=wanted)     # a queryset over the rows read
            except ProviderError as error:
                raise DataSourceUnavailable(str(error), status=502)

Building the queryset should not read the rows: ``validate_params`` builds it
and never evaluates it (see below), so a source that reads on the first
evaluation is never read by a validation.

The key of a row
~~~~~~~~~~~~~~~~

``source.row_key(row)`` is a stable text that identifies a row (a dict keyed
by column name, as ``serialize_rows`` gives it), at most
``ROW_KEY_MAX_LENGTH`` (100) characters: what an index, a cache or a bookmark
of the rows keeps. With ``key_columns`` (a class attribute, or the
``key_columns=`` of ``FunctionDataSource``), their values -- one as text,
several as a JSON list; else, for a source over a model, its ``pk``; else a
hash of the whole row without its ``pk`` (``'h:<sha1>'``: the position of a
row of an external API is not who it is), which changes when any value does. A
key longer than the limit becomes its hash. A restricted source answers its
source's key; a subclass overrides it when it knows better.

.. code:: python

    class Rates(DataSource):
        key_columns = ('currency',)

Query parameters
----------------

Everything below takes the same JSON document, which is also what a saved
report stores. Every key is optional:

.. code:: json

    {
      "search": "text",
      "filters": [{"column": "status", "op": "in", "value": ["A", "B"]}],
      "ordering": ["-created"],
      "columns": ["id", "customer", "total"],
      "group_by": ["status"],
      "aggregates": [{"column": "total", "fn": "sum"}],
      "pivot": {"rows": "customer", "columns": "status",
                "value": {"column": "total", "fn": "sum"}},
      "highlights": [{"filter": {"column": "total", "op": "gt", "value": 1000},
                      "css": "table-danger"}]
    }

Every column, operator and value is checked against ``columns()`` before it
reaches the ORM. An unknown column, an operator the column's kind does not
allow or a value that cannot be read as that kind raise ``ValidationError``
(a 400 from the API), so a document can never reach a field the source does
not expose.

A ``decimal`` value has to be a finite number: ``NaN`` and the infinities
are refused, and so is a number with more whole digits than its column holds
(``max_digits - decimal_places`` of a model ``DecimalField``, which
``ModelDataSource`` copies into ``Column.max_digits`` and
``Column.decimal_places``) or past ``10**±1000`` on any decimal column. They
are a ``ValidationError`` too, not a database error.

Validating a document
~~~~~~~~~~~~~~~~~~~~~

To check a document before storing it -- a saved report, a subscription --
without running it, use ``validate_params``:

.. code:: python

    from djgentelella.datasources.query import validate_params

    clean, errors = validate_params(source, request, params)
    if errors:
        for error in errors:      # Error(path, message), str() 'path: message'
            print(error)          # $.aggregates[0]: sum is not allowed on nombre.
    else:
        save(clean)               # normalized: every key, as parse_params()

It reports **every** problem with the JSON path of its entry: the filters
(``$.filters[i]``), the ordering, the ``columns`` (unknown or listed twice),
the ``group_by`` entries, the aggregates, the pivot (``$.pivot.rows``...) and
the highlights (a ``filter`` object and CSS class names in ``css``). When
that passes and the user may read the source, the queryset is built -- not
run -- so the ORM checks the values too; ``build=False`` skips that, and then
``get_queryset`` is not even called. ``validate_params`` **never evaluates**
the queryset: no row is read, no ``count()``, no ``exists()``.
``strict=True`` also refuses unknown keys, at the top level and inside the
entries. ``clean`` is ``None`` when there are errors.

The checks of one entry are public as well: ``group_expr(colmap, item,
index=0)`` and ``aggregate_expr(colmap, spec)`` take ``source.column_map()``
and raise ``ValidationError`` (they were ``_group_expr`` and
``_aggregate_expr``, names that still work).

Filters
~~~~~~~

Several filters are combined with AND.

.. list-table::
   :header-rows: 1
   :widths: 15 50 35

   * - Operator
     - Value
     - Kinds
   * - ``eq``
     - a value
     - all
   * - ``ne``
     - a value; rows where the column is empty match too
     - all but ``m2m``
   * - ``lt``, ``lte``, ``gt``, ``gte``
     - a value
     - numeric, dates
   * - ``in``
     - a list
     - all but ``boolean`` and ``json``
   * - ``contains`` (case-sensitive), ``icontains``, ``startswith``
     - text
     - ``string``, ``text``
   * - ``isnull``
     - ``true`` or ``false``
     - all
   * - ``between``
     - ``[low, high]``, inclusive; ``null`` leaves that side open
     - numeric, dates
   * - ``date_period``
     - ``{"period": "month", "date": "2026-10-15"}`` or
       ``{"period": "month", "offset": -1}``
     - ``date``, ``datetime``

``fk`` and ``m2m`` values are primary keys, ``choices`` values are the stored
keys. ``date_period`` selects the period (``year``, ``quarter``, ``month``,
``week`` or ``day``) that holds ``date``, or the one ``offset`` periods away
from today: ``{"period": "month", "offset": -1}`` is last month. A filter on a
many-to-many goes through a subquery, so a row that matches two related
objects is still one row.

Search
~~~~~~

``search`` looks in the ``string`` and ``text`` columns. On PostgreSQL, with
``django.contrib.postgres`` installed, it is full-text search with
``SearchVector`` and ``SearchQuery``: plain words are prefixes (``"gam"``
finds *Gamma*, as in a search box being typed into) and quotes, ``or`` and a
leading ``-`` follow the web search syntax. Anywhere else, SQLite included, it
is ``icontains`` on each column.

Grouping, aggregates and pivot
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Functions: ``count``, ``count_distinct``, ``sum``, ``avg``, ``min`` and
``max``. ``sum`` and ``avg`` need an aggregatable column, ``min`` and ``max``
an aggregatable or date one; ``count`` takes no column to count rows.

.. code:: python

    from djgentelella.datasources import query

    query.aggregate(source, request, {
        'group_by': ['status', {'column': 'created', 'period': 'month'}],
        'aggregates': [{'column': 'total', 'fn': 'sum'}, {'fn': 'count'}]})
    # [{'status': 'A', 'status__display': 'Open', 'created': date(2026, 1, 1),
    #   'total__sum': Decimal('120.00'), 'count': 3}, ...]

A ``group_by`` entry is a column or ``{"column", "period"}`` for dates. Without
``group_by`` the result is one row of totals. The groups come in the order of
their values; ``order_by_value=True`` puts the largest first aggregate first
(an empty one counts as 0) and ``limit=N`` keeps the first ``N`` -- both in
the database, which is how the charts of designs read their top groups.
The parameter document can ask for it too, ``"order_by_value": true`` (a
boolean; ``parse_params`` keeps the key only when the document has it), so a
saved report comes back ordered by its count; ``order_by_value=`` given to the
call wins over the document.

``min`` and ``max`` take a ``date`` or ``datetime`` column besides the
aggregatable ones -- the last visit of each user, say::

    query.aggregate(source, request, {
        'group_by': ['username'], 'order_by_value': True,
        'aggregates': [{'column': 'created_at', 'fn': 'max'}, {'fn': 'count'}]})

``sum`` and ``avg`` still need an aggregatable column.

**At most ``GT_DATASOURCE_MAX_GROUPS`` groups** (1000 by default): without a
``limit``, more groups than that is a ``ValidationError`` (a 400 from the
API) instead of a result, since grouping by a column with a value per row
would load the whole table. The same cap applies to the rows and, separately,
to the columns of a pivot.

``query.pivot`` crosses ``rows`` by ``columns`` and returns
``{"rows", "columns", "data", "row_labels", "column_labels"}``, where
``data[i][j]`` is the value of ``rows[i]`` and ``columns[j]``. When the pivot
columns are known in advance (a ``choices`` or ``boolean`` column) the table
is a single ``values().annotate()`` query with one ``Case/When`` aggregate per
column; otherwise the column values come from the data and the table is
composed in Python.

Facets
~~~~~~

``query.facets(source, request, params, ['status', 'total', 'created'])``
counts the rows per value of each column. As in APEX's Faceted Search, the
count of a facet applies **every filter except its own**, plus the search:
choosing a status narrows the other facets and keeps the other statuses
visible.

Each entry is ``{"value", "label", "count", "op"}``; ``op`` and ``value`` are
the filter that selects it. Value columns list their values (``in``, or
``eq`` for booleans, ``isnull`` for the empty one), numeric columns five
ranges (``between``) and date columns periods (``date_period``), by year,
month or day depending on how far apart the data is.

Highlights
~~~~~~~~~~

``highlights`` paints the rows that match a filter: the ``rows`` endpoint sets
``DT_RowClass`` (DataTables puts it on the ``<tr>``), XLSX turns it into
conditional formatting and PDF into a row background. The Bootstrap
``table-*`` classes have a color in both; any other class gets yellow, and
``#rrggbb`` (six hexadecimal digits) is used as is; anything else that starts
with ``#`` is ignored.

REST API
--------

``djgentelella.urls`` serves every registered source under
``gtapis/datasources/<name>/``:

.. list-table::
   :header-rows: 1
   :widths: 25 50 25

   * - URL
     - Answer
     - URL name
   * - ``<name>/``
     - ``{"name", "label", "columns", "formats"}``
     - ``gtdatasource``
   * - ``<name>/rows``
     - a page in the DataTables format: ``data``, ``recordsTotal``,
       ``recordsFiltered``, ``draw``
     - ``gtdatasource-rows``
   * - ``<name>/aggregate``
     - ``query.aggregate``
     - ``gtdatasource-aggregate``
   * - ``<name>/pivot``
     - ``query.pivot``
     - ``gtdatasource-pivot``
   * - ``<name>/facets``
     - ``query.facets`` of ``?columns=a,b``
     - ``gtdatasource-facets``
   * - ``<name>/export``
     - a file, ``?fmt=csv|xlsx|json|pdf``
     - ``gtdatasource-export``

The parameters go as ``?params=<json>`` on a GET or in a POST body, either
``{"params": {...}}`` or the document itself (in a POST, the facet columns are
``"facets"``). ``rows`` pages with ``offset``/``limit`` (or DataTables'
``start``/``length``, up to ``GT_DATASOURCE_MAX_PAGE_SIZE``, 1000) and also
reads the ``search`` and ``ordering`` that ``formatDataTableParams`` sends.
Every endpoint calls ``has_permission`` and answers **403** when it says no;
an unknown source is a 404, bad parameters a 400 and a source that cannot read
its rows now (``DataSourceUnavailable``) a 503 -- or the 502/504 it carries.

Rows of a scope
---------------

``ModelDataSource(..., scope_field='laboratory__organization')`` limits the rows to
those of the scope of the request (:doc:`scoped_permissions`), as ``site_field`` does
with the Site: none without a scope, or with one of another model.
``scope_field={'lab.organization': 'laboratory__organization', 'lab.laboratory':
'laboratory'}`` chooses the path by the model of the scope, ``'pk'`` is the row itself,
and ``scope_global=True`` adds the rows with none. It limits rows; **who may read them
there is said by the permissions**: with the scope in the URL, anyone can name another.

The URLs can go under a prefix, ``path('org/<int:org_pk>/',
include('djgentelella.datasources.urls'))``. With ``GT_DATASOURCE_URL_KWARGS =
['org_pk']`` the template tags, the facets and the tables of a page under it use it
(``datasource_url(name, endpoint, request)``). ``gt_datasource_url``, ``gt_facets`` and
``gt_facet_chips`` take the context of the template. Designs and flows are by Site.

Computed columns
----------------

.. code:: json

    {"computed": [{"name": "total", "label": "Total", "type": "decimal",
                   "expr": {"op": "mul", "args": [{"column": "price"},
                                                  {"column": "quantity"}]}}]}

An expression is data: a column the source exposes to the request, a literal, or
``add``, ``sub``, ``mul``, ``div``, ``round`` (with 0 to 6 literal decimals),
``coalesce`` or ``concat``; at most 50 nodes, 8 levels and 20 columns, and none
uses another. The ``type`` is ``string``, ``integer``, ``decimal``, ``boolean``,
``date`` or ``datetime``. Numbers are decimals with 6 places, the same in every
database; a division by zero is null, and ``concat`` takes a null as empty. The
column is filtered, ordered, grouped, aggregated, faceted and exported as any
other; it is not searched. The source needs a model.

The endpoints apply them. Code that runs a document itself does it with
``computed.with_computed(source, params)``, which wraps the source (its rows,
permission and columns are the source's), and ``validate_params`` checks them
(``$.computed[0]``).

Control breaks
--------------

.. code:: json

    {"break": [{"column": "category",
                "aggregates": [{"column": "total", "fn": "sum"}]},
               {"column": "date", "period": "month"}]}

Up to 3 levels. The rows come ordered by them, then by ``ordering`` and the pk,
and ``rows`` answers besides ``break``: ``{"levels", "groups", "rows", "total"}``.
Each of ``groups`` has its ``level``, ``key``, ``display``, ``count`` and
``aggregates`` (``{"total__sum": ...}``) of the **whole group** under the filters
and the search, not of the page; ``rows`` says the groups of each row and ``total``
is of every row. They cost a query per level and one more. Only the groups of the
page are read, at most ``GT_DATASOURCE_MAX_GROUPS``. ``breaks.break_groups(source,
request, params, rows)`` is the same for code. XLSX and PDF draw a row per group,
JSON carries ``break`` and CSV stays as rows. ``gtCreateDataSourceTable`` draws them.

In a design, ``computed`` goes in the regions, the charts and stats over a
``datasource`` and the list mode of ``object_management``; ``break`` in ``cards``
and that list. The document defines them and a request cannot (400). A computed
column that uses a column hidden from the request is hidden too, and the breaks
and aggregates over it are left out. The builds name them ``computed`` and
``break_by``.

Exports
-------

``djgentelella.datasources.export.export(source, request, params, fmt)``
returns the ``HttpResponse``. All formats honour the filters, search, ordering,
``columns``, ``aggregates`` and ``highlights``.

``csv``
    Streamed, a chunk of rows at a time; a header row of labels, UTF-8 with a
    BOM so a spreadsheet opens it right. The first chunk
    (``CHUNK_SIZE``, 1000 rows) is read **before** the response is returned,
    so a source that fails to read is an HTTP error (400, 503) and not a file
    cut after its header; a failure in a later chunk can only cut the stream,
    and is logged. A text cell that starts with ``=``,
    ``+``, ``-``, ``@``, a tab or a carriage return gets a leading ``'``, so a
    spreadsheet never runs it as a formula (CSV injection); numbers are left
    alone.
``json``
    ``{"source", "columns", "data", "aggregates", "truncated", "limit"}``,
    the rows as the API gives them.
``xlsx``
    One sheet: bold frozen header, typed cells, a totals row with the
    aggregates, and the highlights as conditional formatting (or as fills when
    the rule has no formula form, as for ``fk`` columns). Text that starts
    with ``=`` is stored as text, never as a formula. Control characters
    that XML does not allow (``\x00``-``\x08``, ``\x0b``, ``\x0c``,
    ``\x0e``-``\x1f``) are dropped.
``pdf``
    ``gentelella/datasources/export_pdf.html`` rendered by xhtml2pdf: an A4
    landscape table whose header repeats on every page, the totals at the end
    and "Page N of M" in an ``@page`` frame. Override the template like any
    other; ``GT_DATASOURCE_PDF_MAX_ROWS`` (5000) caps the rows.

JSON and XLSX are built in memory, so ``GT_DATASOURCE_EXPORT_MAX_ROWS``
(50000; ``None`` for no limit) caps their rows: JSON then says
``"truncated": true`` and the sheet ends with a note. The totals are always
those of every row. CSV streams and has no cap. ODS is cut at the smaller of that
setting and ``GT_DATASOURCE_ODS_MAX_ROWS`` (10000; ``None`` to use only the first),
because ``odfpy`` holds the whole file as a tree.

``EXPORTERS`` maps a format to a function ``(source, request, params) ->
HttpResponse``; add one, or replace one, with the decorator:

.. code:: python

    from djgentelella.datasources.export import register_exporter

    @register_exporter('txt')
    def export_txt(source, request, params):
        ...

Formats that depend on the request
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

``EXPORTERS`` holds the formats every request has. A format that only some
requests have -- the PDF layouts of the current application, those the user
may print -- comes from a **resolver**, a callable ``(request) -> {format:
exporter}``:

.. code:: python

    from djgentelella.datasources.export import register_exporter_resolver

    @register_exporter_resolver
    def app_layouts(request):
        return {'pdf:%s' % layout.slug: layout.exporter
                for layout in printable_layouts(request)}

``available_exporters(request)`` is ``EXPORTERS`` plus what every resolver in
``EXPORTER_RESOLVERS`` returns for that request (a resolver's format with the
name of a static one wins), and ``available_formats(request)`` their names
(``csv``, ``xlsx``, ``json``, ``pdf`` first, the others by name). That is
what the API accepts in ``fmt``, what the source endpoint lists
(sorted) in ``formats``, what ``{% gt_datasource_export %}`` offers without
``formats`` and what ``gtCreateDataSourceTable`` shows without ``formats``
(reordered by ``gt_datasource_menu_formats``: ``csv``, ``xlsx``, ``json``,
``pdf`` first, the others by name): a
layout of another application is neither listed nor accepted. A resolver that
raises is logged and adds nothing. ``unregister_exporter_resolver`` takes one
out. To list or check the formats of another Site -- a report subscription of
another application, a job --, pass a request of that Site:
``available_formats(site_request(site, user))``
(``djgentelella.sites.site_request``, see :doc:`sites`).

``export(source, request, params, fmt, max_rows=None, max_bytes=None)`` raises
``ExportTooLarge`` past a limit; ``max_rows`` and ``max_bytes`` attributes of
the exporter are limits too, and the smallest counts. The API answers 413; a
file already streaming is cut by failing, so it does not look complete. An
exporter may have a ``gt_meta`` dict (``label``, ``group`` and whatever the
project wants), which the info endpoint gives as ``format_meta``.

**Sources that depend on the request.** ``register_datasource_resolver(fn)``
(``datasources.base``) adds ``fn(request) -> {name: DataSource}``, asked once
per request; a source registered in code wins over one with its name.
``get_datasource(name, request)`` finds both and ``get_datasource(name)`` only
those in code. Publishing a page asks with ``site_request(page.site)``. A
resolver that raises is logged and adds nothing.

Taking over the export endpoint
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

``GT_DATASOURCE_EXPORT_HANDLER`` is a callable (or its dotted path)
``(request, source, params, fmt) -> HttpResponse | None`` the export endpoint
asks first, once the format is known to exist for the request. A response is
the answer -- a 303 to a background job for a large export, say --, and
``None`` lets the export run as usual:

.. code:: python

    # settings.py
    GT_DATASOURCE_EXPORT_HANDLER = 'myapp.jobs.export_handler'

    # myapp/jobs.py
    def export_handler(request, source, params, fmt):
        if apply_params(source, request, params).count() < 10000:
            return None
        job = start_job('myapp.jobs.export_job', {...}, request.user)
        return redirect(job)

Only the endpoint (``export.handle_export``) calls it: ``export()`` never
does, so the job that exports with it does not come back to the handler.
Before the handler, ``handle_export`` checks the parameters with
``validate_params``: an unknown column or a wrong aggregate is a
``ValidationError`` (a 400 from the API) at once, not an error of the job.

A subclass of ``DataSourceExportView`` with ``use_export_handler = False``
(``handle_export(..., use_handler=False)``) always answers the file itself,
without the handler.

.. _export-jobs:

Exports in the background
~~~~~~~~~~~~~~~~~~~~~~~~~

``djgentelella.export_jobs`` is an optional app with such a handler:

.. code:: python

    INSTALLED_APPS += ['djgentelella.export_jobs']   # and migrate
    GT_DATASOURCE_EXPORT_HANDLER = 'djgentelella.export_jobs.handler'

An export of more than ``GT_EXPORT_JOB_MIN_ROWS`` rows answers 202 with
``{"job": pk, "url": state}``, or a 303 to the list of exports for a browser. Celery
does it when there is a ``CELERY_BROKER_URL`` (``clean_export_jobs`` is for the beat);
otherwise ``manage.py process_export_jobs``, from cron, which also gives up those that
stopped. ``manage.py delete_expired_exports`` deletes the old ones.

* It runs as whoever asked, read again (an inactive user fails), in the Site, the scope
  (:doc:`scoped_permissions`), the URL, the language and the time zone of the request.
  What a middleware of the project adds to the request, or to the context, is for
  ``GT_EXPORT_JOB_PREPARE``, ``(user, request)``.
* The permissions count when it runs and when it is downloaded, both in the scope of the
  job. Only its owner downloads it. The files have no public URL.
* Only the sources ``get_datasource(name, request)`` gives, and a scope that is a saved
  object: anything else is exported at once.

.. list-table::
   :header-rows: 1

   * - Setting
     - Default
   * - ``GT_EXPORT_JOB_MIN_ROWS``
     - 5000
   * - ``GT_EXPORT_JOB_MAX_ACTIVE``
     - 3 per user, the rest are a 400
   * - ``GT_EXPORT_JOB_MAX_ROWS``, ``GT_EXPORT_JOB_MAX_BYTES``
     - None: those of the exporter
   * - ``GT_EXPORT_JOB_DAYS``
     - 7
   * - ``GT_EXPORT_JOB_STALE_MINUTES``
     - 30 without a sign of life
   * - ``GT_EXPORT_JOB_PENDING_HOURS``
     - 24 waiting without anyone taking it
   * - ``GT_EXPORT_JOB_ROOT``
     - ``gt_exports`` beside ``MEDIA_ROOT``; one directory per project
   * - ``GT_EXPORT_JOB_PREPARE``
     - None

Refusing instead of cutting
~~~~~~~~~~~~~~~~~~~~~~~~~~~

The JSON and XLSX exports hold at most ``GT_DATASOURCE_EXPORT_MAX_ROWS`` rows
(50000), the PDF ``GT_DATASOURCE_PDF_MAX_ROWS`` (5000) and the ODS
``GT_DATASOURCE_ODS_MAX_ROWS`` (10000); past it the file is cut. With ``GT_DATASOURCE_EXPORT_REFUSE_OVER_LIMIT = True`` an export with
more rows than its format's limit is refused instead: a 400 *"The export has
more than N rows: narrow it with filters."*, before the handler and for CSV
too (which otherwise streams every row).

Restricted sources and your own endpoints
-----------------------------------------

``restricted(source, columns, *, name=None, label=None, perms=None)`` (or
``source.with_columns(columns)``) is the source with only those columns, in
its own order: only they are listed, filtered, searched, ordered, grouped
and exported; a filter on another column is a 400. Its rows, permission and
``project_model`` are the source's; ``perms`` adds permissions on top of the
source's own check. ``get_queryset(request, params=None)`` passes the
parameters on to a source that takes them. It is the boundary for a report
per role, an API for a group of users or the tools of an assistant::

    from djgentelella.datasources import api
    from djgentelella.datasources.base import restricted

    class SalesForAgents(api.DataSourceRowsView):
        def get_source(self, name):
            source = super().get_source(name)   # 404 / 403 as usual
            return restricted(source, ['date', 'product', 'amount'])

``DataSourceView.get_source(name)`` is the hook for that: the source the
endpoint serves, after the 404 and the 403 of the base class. A view of the
project that reads the body of the request the way these do uses
``djgentelella.datasources.api.request_body(request)``: the JSON object (or
the form fields of a POST) as a dict, a 400 for any other JSON document.

Query timeout
-------------

``GT_DATASOURCE_QUERY_TIMEOUT`` (seconds, ``None`` by default) stops the
queries of a request of the data source API that run longer, and the answer
is a **504** (``DataSourceUnavailable``). On PostgreSQL it is
``statement_timeout``, set for the request only; on SQLite a progress
handler; other databases run without a limit. A view sets its own with
``query_timeout`` (``0``: none). ``query_timeout(seconds)`` in
``djgentelella.datasources.base`` is the context manager, for a project's
own code. A CSV export streams its rows after the view returns: the timeout
does not cover them (the row cap above does).

Widgets
-------

``gentelella/js/base/gt_facets.js`` (part of ``base.js``) has a table, two
filter widgets and an export menu. Every widget that names the same source
(and ``group``, if a page has two tables over one source) shares one
parameter document: a facet writes its filter there and the table, the other
facets, the chips and the export menu reload.

.. code:: html+django

    {% load gtdatasources %}
    <div class="row">
      <div class="col-md-3">
        {% gt_facets 'sales.orders' 'status,customer,total,created' %}
      </div>
      <div class="col-md-9">
        {% gt_facet_chips 'sales.orders' 'status,customer' %}
        {% gt_datasource_export 'sales.orders' %}
        <table id="orders" class="table w-100"></table>
      </div>
    </div>

    {% block js %}
    <script>
      gtCreateDataSourceTable('#orders', '{% gt_datasource_url "sales.orders" %}', {
        columns: ['number', 'customer', 'status', 'total', 'created']
      });
    </script>
    {% endblock %}

``gt_facets``
    ``GTFacets``, the side panel: checkboxes with counts for values, radios
    for ranges and periods, and a from/to range under numeric and date
    columns.
``gt_facet_chips``
    ``GTFacetChips``, the "smart filters": the active filters as removable
    chips and a dropdown per column with its values and counts.
``gt_datasource_export``
    ``GTDataSourceExport``, a menu that downloads what the page shows now:
    the formats of the request by default (see `Formats that depend on the
    request`_), ``formats='csv,pdf'`` to restrict it.
``gtCreateDataSourceTable(id, url, options)``
    A server side DataTable built on ``gtCreateDataTable`` from the source's
    columns, with an export button of the formats the source endpoint lists
    (``formats: [...]`` picks them, ``formats: []`` hides it). Options:
    ``columns``, ``group``, ``params`` (a base document) and any
    ``gtCreateDataTable`` option. Returns a promise of the DataTable. Every
    cell is escaped (the ``display_name`` of ``fk`` and ``m2m`` columns
    included) and so are the column titles: values that users write never
    reach the page as HTML.

All three tags take ``group`` and ``params`` too. The widgets are registered
in ``document.gtwidgets``, so markup added later is initialised by
``gt_find_initialize``. After changing the JavaScript, rebuild ``base.js``
with ``python manage.py createbasejs``.

Demo
----

``demoapp/gtdatasources.py`` registers ``demoapp.person`` and
``demoapp.purchases``; the page ``/datasources/`` (menu *Data sources*) shows
the table, the facets, the chips and the export menu over the first.

Tests
-----

``djgentelella/tests/Datasources_Test.py`` runs on SQLite. The full-text
search tests are tagged ``postgresql`` and skip themselves elsewhere; run them
with ``demo/settings_postgres.py``::

    cd demo
    PGHOST=localhost PGPORT=5432 PGUSER=postgres PGPASSWORD=... PGDATABASE=demo \
    DJANGO_SETTINGS_MODULE=demo.settings_postgres \
    python manage.py test djgentelella.tests.Datasources_Test
