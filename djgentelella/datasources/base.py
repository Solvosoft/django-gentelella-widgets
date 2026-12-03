"""The ``DataSource`` interface and its registry.

A data source answers three questions -- which columns, which rows, who may
look -- and nothing else. Filtering, grouping and exporting are done by
``query`` and ``export`` against any object that answers them, so a project
can write a source by hand (:class:`DataSource`), derive one from a model
(:class:`ModelDataSource`) or wrap a function (:class:`FunctionDataSource`).

Sources live in ``<app>/gtdatasources.py`` and are registered with
:func:`register_datasource`; the module is imported from the app's
``AppConfig.ready()``, like ``gtflows``.
"""

import hashlib
import inspect
import json
import logging
import sys
import time
import warnings
from contextlib import contextmanager
from dataclasses import dataclass, field as dc_field

from django.apps import apps
from django.conf import settings
from django.core.exceptions import (
    FieldDoesNotExist,
    PermissionDenied,
)
from django.db import (
    DEFAULT_DB_ALIAS,
    OperationalError,
    connections,
    models,
    transaction,
)
from django.urls import NoReverseMatch, reverse
from django.utils.text import capfirst
from django.utils.translation import gettext_lazy as _
from rest_framework import status
from rest_framework.exceptions import (
    APIException,
    ValidationError as DRFValidationError,
)

from djgentelella.autodiscover import autodiscover_once
from djgentelella.scoped import for_request, scope_of
from djgentelella.sites import get_current_site, site_q, site_request

logger = logging.getLogger(__name__)

#: Every column kind the query engine understands.
KINDS = ('string', 'text', 'integer', 'decimal', 'boolean', 'date', 'datetime',
         'fk', 'm2m', 'choices', 'json')
NUMERIC_KINDS = ('integer', 'decimal')
TEXT_KINDS = ('string', 'text')
DATE_KINDS = ('date', 'datetime')


class DataSourceUnavailable(APIException):
    """The rows of a source cannot be read right now: the external API it
    reads is down, timed out or answered something it cannot use.

    It is not a bad request (that is a ``ValidationError``, a 400): the same
    parameters may work later. A DRF ``APIException``, so every endpoint of
    djgentelella -- the data source API, the components of a design -- answers
    it with its ``status_code`` and ``{"detail": ...}``:

    * 503 (the default): the source is unavailable;
    * 502 (``status=502``): the source upstream answered, but with an error
      or a body it cannot read;
    * 504 (``status=504``): the source upstream did not answer in time.

    ``retry_after`` (seconds) becomes the ``Retry-After`` header.
    """
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    default_detail = _('The data source is not available right now.')
    default_code = 'datasource_unavailable'
    #: The status codes it may carry.
    STATUSES = (status.HTTP_502_BAD_GATEWAY, status.HTTP_503_SERVICE_UNAVAILABLE,
                status.HTTP_504_GATEWAY_TIMEOUT)

    def __init__(self, detail=None, code=None, *, status=None, retry_after=None):
        super().__init__(detail, code)
        if status is not None:
            if status not in self.STATUSES:
                raise ValueError('DataSourceUnavailable takes a status of %s, '
                                 'not %r' % (self.STATUSES, status))
            self.status_code = status
        #: DRF's exception handler sends it as ``Retry-After``.
        self.wait = retry_after


def query_timeout_seconds():
    """``GT_DATASOURCE_QUERY_TIMEOUT``: the longest a query of the data
    source API may run, in seconds (None, the default: no limit)."""
    value = getattr(settings, 'GT_DATASOURCE_QUERY_TIMEOUT', None)
    return float(value) if value else None


def _timed_out():
    return DataSourceUnavailable(_('The query took too long: narrow it with '
                                   'filters.'), status=504)


@contextmanager
def query_timeout(seconds=None, using=DEFAULT_DB_ALIAS):
    """Stop the queries run inside after ``seconds`` (by default
    :func:`query_timeout_seconds`) and raise :class:`DataSourceUnavailable`
    (504) instead.

    On PostgreSQL it is ``statement_timeout``, set for the block only (in a
    transaction, restored on the way out); on SQLite a progress handler that
    interrupts the statement. Other databases run without a limit. Rows read
    after the block -- a streamed CSV export -- are not covered.
    """
    seconds = query_timeout_seconds() if seconds is None else seconds
    connection = connections[using]
    if not seconds or connection.vendor not in ('postgresql', 'sqlite'):
        yield
        return
    if connection.vendor == 'postgresql':
        with transaction.atomic(using=using):
            with connection.cursor() as cursor:
                cursor.execute('SHOW statement_timeout')
                previous = cursor.fetchone()[0]
                cursor.execute("SELECT set_config('statement_timeout', %s, true)",
                               ['%dms' % max(1, int(seconds * 1000))])
            try:
                with transaction.atomic(using=using):
                    yield
            except OperationalError as error:
                # 57014, query_canceled: the message is in the server's language.
                cause = error.__cause__
                if '57014' in (getattr(cause, 'sqlstate', None),
                               getattr(cause, 'pgcode', None)):
                    raise _timed_out() from error
                raise
            with connection.cursor() as cursor:
                cursor.execute("SELECT set_config('statement_timeout', %s, true)",
                               [previous])
        return
    connection.ensure_connection()
    raw = connection.connection
    deadline = time.monotonic() + seconds
    raw.set_progress_handler(lambda: int(time.monotonic() > deadline), 1000)
    try:
        yield
    except OperationalError as error:
        if 'interrupted' in str(error):
            raise _timed_out() from error
        raise
    finally:
        raw.set_progress_handler(None, 0)


def api_error(error, key='detail'):
    """The exception an endpoint raises for ``error``, a Django
    ``ValidationError`` caught around a query: a DRF ``ValidationError``
    (400) with its messages under ``key``, unless ``error`` is also a
    :class:`DataSourceUnavailable`, which stays itself (503/502/504).

    ``raise api_error(error)`` in an ``except ValidationError as error``:
    a source may raise a class that inherits from both (one that keeps the
    ``messages`` of a ``ValidationError`` while its callers move to
    ``DataSourceUnavailable``) and it must not become a bad request.
    """
    if isinstance(error, DataSourceUnavailable):
        return error
    return DRFValidationError({key: error.messages})


def takes_params(source):
    """Whether ``source.get_queryset`` takes the query parameters: its
    signature has a ``params`` argument (``get_queryset(request,
    params=None)``)."""
    method = getattr(source, 'get_queryset', None)
    if method is None:
        return False
    try:
        return 'params' in inspect.signature(method).parameters
    except (TypeError, ValueError):
        return False


def project_model_of(source):
    """The model of the project behind ``source`` -- its rows are rows of that
    model, its pks are that model's -- or None: :attr:`DataSource.
    project_model`, and for an object that is no :class:`DataSource` its
    ``model`` attribute (deprecated)."""
    if isinstance(source, DataSource):
        return source.project_model
    if hasattr(source, 'project_model'):
        return source.project_model
    return _deprecated_model(source)


_warned = set()


def _deprecated_model(source):
    model = getattr(source, 'model', None)
    if model is not None:
        key = type(source)
        if key not in _warned:
            _warned.add(key)
            warnings.warn(
                '%s.%s: djgentelella reads the "model" attribute of a data '
                'source as the model of the project behind it; declare '
                '"project_model" instead (None for a source whose rows are '
                'not rows of a model of the project). "model" stops being '
                'read in a future version.' % (key.__module__, key.__qualname__),
                DeprecationWarning, stacklevel=3)
    return model


#: The longest key :meth:`DataSource.row_key` returns.
ROW_KEY_MAX_LENGTH = 100


def _row_hash(data):
    text = json.dumps(data, default=str, sort_keys=True, ensure_ascii=False,
                      separators=(',', ':'))
    return hashlib.sha1(text.encode('utf-8'), usedforsecurity=False).hexdigest()


@dataclass
class Column:
    """One column a data source exposes.

    ``name`` is the ORM path the queries run on (``'total'``,
    ``'cliente__nombre'``); ``kind`` decides which operators and aggregates
    are allowed on it. ``aggregatable`` defaults to True for numeric kinds.
    """
    name: str
    label: str
    kind: str
    filterable: bool = True
    sortable: bool = True
    aggregatable: bool = None
    choices: list = None
    #: Free hints for the widgets (format, width, ...). Not used by queries.
    #: ``{'point': True}``: a ``GTPointField`` (``"lat,lng"``), what a map
    #: reads its points from (:class:`ModelDataSource` marks it).
    extra: dict = dc_field(default_factory=dict)
    #: The size of a ``decimal`` column (a model ``DecimalField``'s): a filter
    #: value with more whole digits than ``max_digits - decimal_places`` is
    #: refused by ``coerce_value``. None: only the generic limits apply.
    max_digits: int = None
    decimal_places: int = None

    def __post_init__(self):
        if self.kind not in KINDS:
            raise ValueError('Unknown column kind %r for %r'
                             % (self.kind, self.name))
        if self.aggregatable is None:
            self.aggregatable = self.kind in NUMERIC_KINDS

    def as_dict(self):
        """The column as its API describes it."""
        return {
            'name': self.name, 'label': str(self.label), 'kind': self.kind,
            'filterable': self.filterable, 'sortable': self.sortable,
            'aggregatable': self.aggregatable,
            'choices': ([[value, str(label)] for value, label in self.choices]
                        if self.choices is not None else None),
            'extra': self.extra,
        }


class DataSource:
    """Base class. Subclasses implement :meth:`columns` and
    :meth:`get_queryset`; :meth:`has_permission` checks ``perms``.

    ``perms`` is a list of permission names the user needs all of. ``None``
    (the default) only asks for an authenticated user; an empty list means
    anyone may read the source, anonymous users included, and has to be
    written on purpose.
    """
    name = ''
    label = ''
    #: None: any authenticated user. [] : nobody is checked.
    perms = None
    #: Search engine: 'auto' (full-text on PostgreSQL, icontains elsewhere),
    #: 'fulltext' or 'icontains'.
    search_mode = 'auto'
    #: Text search configuration for SearchVector/SearchQuery ('spanish',
    #: 'simple', ...). None uses the database default.
    search_config = None
    #: The columns whose values identify a row (:meth:`row_key`) of a source
    #: without a model: the id of a record of an external API, a code...
    key_columns = ()

    def may_export(self, request):
        """Whether ``request`` may have what it exported of this source, asked when a
        file made before is downloaded."""
        return self.has_permission(request)

    def columns(self, request):
        """The columns ``request`` may see: a list of :class:`Column`."""
        raise NotImplementedError

    def row_key(self, row):
        """A stable text that identifies ``row`` (a dict keyed by column name,
        as :func:`~djgentelella.datasources.query.serialize_rows` gives it),
        at most :data:`ROW_KEY_MAX_LENGTH` characters: what an index, a cache
        or a bookmark of the rows keeps.

        * with :attr:`key_columns`, their values (one: as text; several: a
          JSON list);
        * else, for a source over a model (:attr:`project_model`), its
          ``pk``;
        * else a hash of the whole row (``'h:<sha1>'``, the ``pk`` left out:
          the position of a row of an external API is not who it is), which
          changes when any value of the row does.

        A key longer than the limit is replaced by its hash. A subclass
        overrides it when it knows better.
        """
        if self.key_columns:
            values = [row.get(name) for name in self.key_columns]
            if len(values) == 1:
                key = '' if values[0] is None else str(values[0])
            else:
                key = json.dumps(values, default=str, ensure_ascii=False,
                                 separators=(',', ':'))
        elif project_model_of(self) is not None and 'pk' in row:
            key = str(row['pk'])
        else:
            data = {name: value for name, value in row.items() if name != 'pk'}
            key = 'h:' + _row_hash(data)
        if len(key) > ROW_KEY_MAX_LENGTH:
            key = 'h:' + _row_hash(key)
        return key

    def get_queryset(self, request):
        """The rows ``request`` may read, as a queryset.

        A subclass may take the query parameters too, as
        ``get_queryset(self, request, params=None)``: the query functions
        (:func:`~djgentelella.datasources.query.source_queryset`) then pass
        the parameter document they are about to apply, already normalized
        by ``parse_params`` -- ``None`` when there is none. It is a hint, for
        a source that can narrow what it reads (an external API with filters
        of its own): the queryset may hold more rows than the filters select,
        never fewer, because the filters, the search and the ordering are
        applied on it all the same.

        Building the queryset should not read the rows: ``validate_params``
        builds it to let the ORM check the values, and reading them is the
        job of whoever evaluates it. An error reading them is
        :class:`DataSourceUnavailable`.
        """
        raise NotImplementedError

    @property
    def project_model(self):
        """The model of the project the rows are rows of -- their pks are pks
        of it, so a row link, an edit or a ``pk__in`` reach them -- or None
        (rows read from an external API, computed in Python...).

        A subclass sets it, as a class attribute or a property. Without it,
        a ``model`` attribute is still read, with a ``DeprecationWarning``.
        """
        return _deprecated_model(self)

    def has_permission(self, request):
        """Whether the user of ``request`` has the ``perms`` of the source."""
        if self.perms is not None and not list(self.perms):
            return True
        user = getattr(request, 'user', None)
        if user is None or not user.is_authenticated:
            return False
        with for_request(request):
            return bool(self.perms is None or user.has_perms(list(self.perms)))

    def get_label(self):
        """The label, or the name when it has none."""
        return self.label or self.name

    def column_map(self, request):
        """:meth:`columns` by name."""
        return {column.name: column for column in self.columns(request)}

    def columns_for_site(self, site):
        """The columns for ``site`` when there is no request: a design page
        of that Site validated, published or resolved offline.

        By default :meth:`columns` of a synthetic request of the Site
        (:func:`~djgentelella.sites.site_request`, an anonymous user): a
        source whose columns depend on the Site of the request answers the
        same as for a real one. A source may override it (for example to
        read them for a given user, or without a request at all).
        """
        return self.columns(site_request(site))

    def __repr__(self):
        return '<%s %s>' % (type(self).__name__, self.name)

    def with_columns(self, columns, **kwargs):
        """This source with only ``columns``: :func:`restricted`."""
        return restricted(self, columns, **kwargs)


class RestrictedDataSource(DataSource):
    """``source`` reduced to the columns of ``allowed``, in the source's
    order: only they are listed, filtered, searched, ordered, grouped and
    exported. The rows, the permission and the model are the source's.

    ``label`` and ``perms`` replace the source's when given (``perms`` is
    then checked *besides* the source's own ``has_permission``).
    """

    def __init__(self, source, allowed, *, name=None, label=None, perms=None):
        self.source = source
        self.allowed = list(allowed)
        self.name = name or source.name
        self.label = label or source.get_label()
        self.perms = source.perms if perms is None else perms
        self.extra_perms = perms
        self.search_mode = getattr(source, 'search_mode', 'auto')
        self.search_config = getattr(source, 'search_config', None)

    @property
    def project_model(self):
        return project_model_of(self.source)

    def _only(self, columns):
        allowed = set(self.allowed)
        return [column for column in columns if column.name in allowed]

    def columns(self, request):
        return self._only(self.source.columns(request))

    def columns_for_site(self, site):
        return self._only(self.source.columns_for_site(site))

    def row_key(self, row):
        """The source's key of ``row``."""
        return self.source.row_key(row)

    def get_queryset(self, request, params=None):
        """The source's rows; ``params`` goes on when the source takes it."""
        if takes_params(self.source):
            return self.source.get_queryset(request, params=params)
        return self.source.get_queryset(request)

    def has_permission(self, request):
        if not self.source.has_permission(request):
            return False
        if self.extra_perms is None:
            return True
        return DataSource.has_permission(self, request)

    def may_export(self, request):
        return self.source.may_export(request) and (
            self.extra_perms is None or DataSource.has_permission(self, request))

    def get_label(self):
        return self.label


def restricted(source, columns, *, name=None, label=None, perms=None):
    """A :class:`RestrictedDataSource`: ``source`` with only ``columns``
    (names). A per-user report, an API for a role, a tool of an assistant:
    whatever must reach a source through a list of allowed columns."""
    return RestrictedDataSource(source, columns, name=name, label=label,
                                perms=perms)


def source_column_map(source, request=None, *, site=None):
    """``{name: Column}`` of ``source``: for ``request``; without one, for
    ``site`` (:meth:`DataSource.columns_for_site`), or ``column_map(None)``
    when that gives none; with neither, ``source.column_map(None)``. What
    the design engine validates a page with
    (:meth:`~djgentelella.designs.components.ResolveContext.source_columns`).
    """
    if request is None and site is not None:
        for_site = getattr(source, 'columns_for_site', None)
        columns = for_site(site) if for_site is not None else \
            source.columns(site_request(site))
        if columns:
            return {column.name: column for column in columns}
        # No columns for that Site (yet: an App being imported has its
        # sources after its pages): what the source answers without a
        # request, as before there was a hook.
    return source.column_map(request)


def model_field_kind(model_field):
    """The column kind of a model field."""
    if model_field.many_to_many:
        return 'm2m'
    if model_field.is_relation:
        return 'fk'
    if getattr(model_field, 'choices', None):
        return 'choices'
    if isinstance(model_field, models.BooleanField):
        return 'boolean'
    # DateTimeField is a DateField, so it has to be tested first.
    if isinstance(model_field, models.DateTimeField):
        return 'datetime'
    if isinstance(model_field, models.DateField):
        return 'date'
    if isinstance(model_field, (models.IntegerField, models.AutoField)):
        return 'integer'
    if isinstance(model_field, (models.DecimalField, models.FloatField)):
        return 'decimal'
    if isinstance(model_field, models.JSONField):
        return 'json'
    if isinstance(model_field, models.TextField):
        return 'text'
    return 'string'


def is_point_field(model_field):
    """Whether ``model_field`` is a ``GTPointField`` (``"lat,lng"``).

    Without importing it: ``djgentelella.fields.maps`` imports the widgets,
    which import the models, and this module is imported while the app
    registry is still loading (``djgentelella.search``). A model with such a
    field has imported it already."""
    maps = sys.modules.get('djgentelella.fields.maps')
    return maps is not None and isinstance(model_field, maps.GTPointField)


def resolve_field_path(model, path):
    """The model field at the end of an ORM path like ``'country__name'``,
    and the verbose names along it."""
    names = []
    current = model
    field = None
    for part in path.split('__'):
        if current is None:
            raise FieldDoesNotExist('%s has no field %r' % (model, path))
        field = current._meta.get_field(part)
        names.append(str(getattr(field, 'verbose_name', part)))
        current = field.related_model if field.is_relation else None
    return field, names


class ModelDataSource(DataSource):
    """A data source over a model, with its columns taken from the fields.

    :param fields: field names or ORM paths (``'country__name'``) to expose;
        by default every concrete field and forward many-to-many.
    :param exclude: names to leave out of the default list.
    :param queryset: base queryset; ``model._default_manager.all()`` if None.
    :param perms: permissions needed; the model's ``view`` permission if None,
        nobody checked if ``[]``.
    :param site_field: field holding the Site; rows are then limited to the
        current Site and the global ones (``site_field`` empty), as the Site
        rule of :mod:`djgentelella.sites` says.
    :param scope_field: path of the field holding the scope of the request
        (:func:`djgentelella.scoped.scope_of`), or ``{'app.model': path}`` by the
        model of the scope: only its rows, none without a scope or with one of
        another model. ``scope_global=True`` adds those with none. It limits the
        rows; who may read them there is said by the permissions.
    """

    model = None
    #: None: the model's view permission. [] : nobody is checked.
    perms = None
    fields = None
    exclude = ()
    queryset = None
    site_field = None
    scope_field = None
    scope_global = False

    def __init__(self, model=None, *, name=None, label=None, fields=None,
                 exclude=None, queryset=None, perms=None, site_field=None,
                 columns=None, scope_field=None, scope_global=None):
        # Every argument can also be a class attribute, so a subclass can be
        # registered with ``@register_datasource`` and no arguments.
        self.model = model = model or self.model
        if model is None:
            raise ValueError('ModelDataSource needs a model')
        opts = model._meta
        self.name = name or self.name or opts.label_lower
        self.label = label or self.label or opts.verbose_name_plural
        if fields is not None:
            self.fields = fields
        if exclude is not None:
            self.exclude = tuple(exclude)
        if queryset is not None:
            self.queryset = queryset
        if perms is None:
            perms = self.perms
        if perms is None:
            perms = ['%s.view_%s' % (opts.app_label, opts.model_name)]
        self.perms = list(perms)
        if site_field is not None:
            self.site_field = site_field
        if scope_field is not None:
            self.scope_field = scope_field
        if scope_global is not None:
            self.scope_global = scope_global
        self.extra_columns = {column.name: column for column in columns or ()}

    @property
    def project_model(self):
        return self.model

    def field_names(self):
        """The paths of the columns: ``fields``, or the model's less ``exclude``."""
        if self.fields is not None:
            return list(self.fields)
        opts = self.model._meta
        names = [f.name for f in opts.concrete_fields]
        names += [f.name for f in opts.many_to_many]
        return [name for name in names if name not in self.exclude]

    def column_for(self, path):
        """The column of a field path."""
        if path in self.extra_columns:
            return self.extra_columns[path]
        model_field, names = resolve_field_path(self.model, path)
        kind = model_field_kind(model_field)
        choices = None
        if kind == 'choices':
            choices = list(model_field.flatchoices)
        label = capfirst(' '.join(names)) if len(names) > 1 else capfirst(names[0])
        return Column(
            name=path, label=label, kind=kind, choices=choices,
            max_digits=getattr(model_field, 'max_digits', None)
            if isinstance(model_field, models.DecimalField) else None,
            decimal_places=getattr(model_field, 'decimal_places', None)
            if isinstance(model_field, models.DecimalField) else None,
            sortable=kind != 'm2m',
            # Summing primary keys says nothing.
            aggregatable=kind in NUMERIC_KINDS and not model_field.primary_key,
            # A file is a path in the database: searchable, never a facet.
            filterable=not isinstance(model_field, models.FileField),
            # A GTPointField is a "lat,lng" string: the map's point column.
            extra={'point': True} if is_point_field(model_field) else {},
        )

    def columns(self, request):
        result = [self.column_for(name) for name in self.field_names()]
        known = {column.name for column in result}
        result += [column for name, column in self.extra_columns.items()
                   if name not in known]
        return result

    def base_queryset(self, request):
        """The rows before any filter: the place to limit them by request."""
        if self.queryset is not None:
            return self.queryset.all()
        return self.model._default_manager.all()

    def get_queryset(self, request):
        if not self.has_permission(request):
            return self.model._default_manager.none()
        queryset = self.base_queryset(request)
        if self.site_field:
            queryset = queryset.filter(site_q(get_current_site(request),
                                              field=self.site_field))
        if self.scope_field:
            queryset = self.in_scope(queryset, request)
        return queryset

    def in_scope(self, queryset, request):
        """``queryset`` limited by :attr:`scope_field`."""
        return scope_rows(queryset, self.scope_field, scope_of(request),
                          self.scope_global)


def scope_rows(queryset, scope_field, scope, with_global=False):
    """The rows of ``queryset`` of ``scope``, by ``scope_field`` -- a path, or
    ``{'app.model': path}`` --; none when there is no scope, or it is not of the
    model the path leads to."""
    meta = getattr(scope, '_meta', None)
    if meta is None or scope.pk is None:
        return queryset.none()
    path = scope_field.get(meta.label_lower) if isinstance(scope_field, dict) \
        else scope_field
    if path is None:
        return queryset.none()
    target = _path_model(queryset.model, path)
    if target is None or not isinstance(scope, target):
        return queryset.none()
    condition = models.Q(**{path: scope.pk if path == 'pk' else scope})
    if with_global:
        condition |= models.Q(**{path + '__isnull': True})
    return queryset.filter(condition)


def _path_model(model, path):
    """The model a path of relations leads to, or ``None``; ``pk`` is its own."""
    if path == 'pk':
        return model
    for part in path.split('__'):
        try:
            model = model._meta.get_field(part).related_model
        except FieldDoesNotExist:
            return None
        if model is None:
            return None
    return model


def datasource_url(name, endpoint='', request=None):
    """The URL of the data source ``name`` (or of one of its endpoints). With
    ``request``, under the prefix it is in: the URL kwargs of
    ``GT_DATASOURCE_URL_KWARGS`` (``['org_pk']``) are kept."""
    view = 'gtdatasource-' + endpoint if endpoint else 'gtdatasource'
    match = getattr(getattr(request, '_request', request), 'resolver_match', None)
    kept = {key: match.kwargs[key] for key in
            getattr(settings, 'GT_DATASOURCE_URL_KWARGS', None) or ()
            if key in match.kwargs} if match is not None else {}
    if kept:
        try:
            return reverse(view, kwargs={'name': name, **kept})
        except NoReverseMatch:
            pass
    return reverse(view, kwargs={'name': name})


class FunctionDataSource(DataSource):
    """A data source computed in Python: ``fn(request)`` returns the queryset.

    ``columns`` is a list of :class:`Column` or a callable ``(request) ->
    list[Column]``. ``perms`` works as in :class:`DataSource`: ``None`` (the
    default) asks for an authenticated user, ``[]`` opens it to anyone.

    ``key_columns`` names the columns that identify a row
    (:meth:`DataSource.row_key`), for rows that are not of a model.

    ``fn`` only runs for a user with permission. For anyone else
    :meth:`get_queryset` returns ``model._default_manager.none()`` when
    ``model`` is given, and raises ``PermissionDenied`` when it is not (the
    API views check the permission first and answer 403 anyway).
    """

    def __init__(self, fn, columns, *, name=None, label=None, perms=None,
                 search_mode=None, model=None, key_columns=None):
        self.fn = fn
        if key_columns is not None:
            self.key_columns = tuple(key_columns)
        self.model = model
        self._columns = columns
        self.name = name or '%s.%s' % (fn.__module__.split('.')[0], fn.__name__)
        self.label = label or self.name
        self.perms = None if perms is None else list(perms)
        if search_mode:
            self.search_mode = search_mode

    @property
    def project_model(self):
        return self.model

    def columns(self, request):
        if callable(self._columns):
            return list(self._columns(request))
        return list(self._columns)

    def get_queryset(self, request):
        if not self.has_permission(request):
            if self.model is not None:
                return self.model._default_manager.none()
            raise PermissionDenied()
        return self.fn(request)


_registry = {}


def register_datasource(source_or_class):
    """Register a data source (an instance, or a class built with no
    arguments). Usable as a class decorator; returns its argument. A name
    registered twice is replaced."""
    source = source_or_class() if isinstance(source_or_class, type) \
        else source_or_class
    if not source.name:
        raise ValueError('A data source needs a name: %r' % source)
    if source.name in _registry:
        logger.debug('Data source %s replaced', source.name)
    _registry[source.name] = source
    return source_or_class


def unregister_datasource(name):
    """Forget the source ``name``, if there is one."""
    _registry.pop(name, None)


def autodiscover():
    """Import ``gtdatasources`` from every installed app that has one, once."""
    autodiscover_once('gtdatasources')


#: Callables ``(request) -> {name: DataSource}`` for the sources that depend on
#: the request: those of the current application, say.
DATASOURCE_RESOLVERS = []
_RESOLVED_ATTR = '_gt_datasources'


def register_datasource_resolver(resolver):
    """Add ``resolver`` to :data:`DATASOURCE_RESOLVERS` (once); usable as a
    decorator. A source registered in code wins over a resolved one with its
    name."""
    if resolver not in DATASOURCE_RESOLVERS:
        DATASOURCE_RESOLVERS.append(resolver)
    return resolver


def unregister_datasource_resolver(resolver):
    """Forget a resolver, if it is registered."""
    if resolver in DATASOURCE_RESOLVERS:
        DATASOURCE_RESOLVERS.remove(resolver)


def resolved_datasources(request):
    """``{name: DataSource}`` of every resolver for ``request``, asked once per
    request. One that raises adds nothing (and is logged)."""
    if request is None or not DATASOURCE_RESOLVERS:
        return {}
    request = getattr(request, '_request', request)  # a DRF request
    cached = getattr(request, _RESOLVED_ATTR, None)
    if cached is None:
        cached = {}
        for resolver in list(DATASOURCE_RESOLVERS):
            try:
                found = dict(resolver(request) or {})
            except Exception:
                logger.exception('Data source resolver %r failed', resolver)
                continue
            cached.update({name: source for name, source in found.items()
                           if isinstance(name, str) and isinstance(source, DataSource)})
        setattr(request, _RESOLVED_ATTR, cached)
    return cached


def get_datasource(name, request=None):
    """The registered data source called ``name``, or -- with ``request`` --
    the one a resolver gives it; KeyError if none."""
    if apps.ready:
        # Also when the app is not in INSTALLED_APPS, so ready() never ran.
        autodiscover()
    if name in _registry:
        return _registry[name]
    return resolved_datasources(request)[name]


def get_datasources():
    """A copy of the registry, ``{name: source}``."""
    if apps.ready:
        autodiscover()
    return dict(_registry)
