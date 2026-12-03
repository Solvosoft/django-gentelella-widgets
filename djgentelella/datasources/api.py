"""REST endpoints of the data sources, under ``gtapis/datasources/<name>/``.

=====================  ====================================================
``<name>/``            the source: its label and columns (what the widgets
                       build the table and the facets from)
``<name>/rows``        a page of rows in the DataTables format, so
                       ``gtCreateDataTable`` reads it unchanged
``<name>/aggregate``   ``query.aggregate``
``<name>/pivot``       ``query.pivot``
``<name>/facets``      ``query.facets`` of ``?columns=a,b``
``<name>/export``      ``export.export`` as ``?fmt=csv|xlsx|json|pdf``, or
                       ``GT_DATASOURCE_EXPORT_HANDLER``'s answer
=====================  ====================================================

The query parameters (the document of
:mod:`djgentelella.datasources.query`) travel as JSON: ``?params=<json>`` on a GET, or a
POST whose body is ``{"params": {...}}``, the parameter document itself, or a
form with a ``params`` field. Every endpoint checks the source's
``has_permission`` and answers 403 when it says no; bad parameters are a 400,
and a source that cannot read its rows now
(:class:`~djgentelella.datasources.base.DataSourceUnavailable`) a 503 -- or
the 502/504 it carries.
"""

import json
from decimal import InvalidOperation

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import DataError
from django.http import Http404
from django.utils.translation import gettext as _
from rest_framework import status
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from rest_framework.views import APIView

from djgentelella.jsonutils import encodable
from djgentelella.pagination import MAX_NUMBER
from djgentelella.parsers import SafeParsersMixin

from .base import DataSourceUnavailable, get_datasource, query_timeout
from .breaks import break_columns, break_groups
from .computed import with_computed
from .export import (
    ExportTooLarge,
    available_exporters,
    available_formats,
    exporter_meta,
    handle_export,
)
from .query import (
    aggregate,
    apply_params,
    facets,
    highlight_classes,
    parse_params,
    pivot,
    selected_columns,
    serialize_rows,
    source_queryset,
)

#: The largest page the rows endpoint serves.
MAX_PAGE_SIZE = getattr(settings, 'GT_DATASOURCE_MAX_PAGE_SIZE', 1000)


#: Body keys that travel next to the parameters and are not part of them.
PAGING_KEYS = ('draw', 'offset', 'limit', 'start', 'length', 'fmt', 'facets')


def _int(value, default):
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):  # 1e400
        return default


class DataSourceView(SafeParsersMixin, APIView):
    """Base of the endpoints: finds the source, checks it may be read and
    reads the parameters.

    Hooks for a subclass (a project's own endpoint over the same machinery):

    ``get_source(name)``
        the source the endpoint serves; 404 for an unknown name and 403 when
        the request may not read it. Override it to serve another object --
        :func:`~djgentelella.datasources.base.restricted` columns of a
        source for a role, a source built for the request -- and keep the
        permission check.
    ``query_timeout``
        seconds a request's queries may run (``None``: the setting
        ``GT_DATASOURCE_QUERY_TIMEOUT``; ``0``: no limit). Past it the answer
        is a 504.
    """

    query_timeout = None

    def get_source(self, name):
        try:
            source = get_datasource(name, self.request)
        except KeyError as exc:
            raise Http404(_('No data source %s') % name) from exc
        if not source.has_permission(self.request):
            raise PermissionDenied()
        return source

    def get_params(self, request):
        data = request.query_params
        if request.method == 'POST':
            data = request.data
        raw = data.get('params') if hasattr(data, 'get') else None
        posted = request.method == 'POST' and isinstance(request.data, dict)
        if raw is None and posted:
            # The body is the parameter document itself, next to the paging
            # keys of the rows endpoint.
            raw = {k: v for k, v in request.data.items() if k not in PAGING_KEYS}
        if isinstance(raw, list):
            raw = raw[0] if raw else None
        params = parse_params(raw)
        # The keys gt_datatables' formatDataTableParams sends next to them.
        search = request.query_params.get('search')
        if search and not params['search']:
            if '\0' in search:
                raise ValidationError(_('"search" must be a string.'))
            params['search'] = search
        ordering = request.query_params.get('ordering')
        if ordering:
            params['ordering'] = [ordering] + [
                item for item in params['ordering']
                if not isinstance(item, str)
                or item.lstrip('-') != ordering.lstrip('-')]
        return params

    def handle_exception(self, exc):
        if isinstance(exc, (DataError, OverflowError, InvalidOperation)):
            # A number the database cannot hold or its driver cannot read.
            return Response({'detail': [_('A value is out of range.')]},
                            status=status.HTTP_400_BAD_REQUEST)
        if isinstance(exc, ExportTooLarge):
            return Response({'detail': exc.messages},
                            status=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE)
        # DataSourceUnavailable first: a source error that is both (a class
        # in transition, or one that carries ``messages``) is a 503, not a 400.
        if isinstance(exc, ValidationError) and \
                not isinstance(exc, DataSourceUnavailable):
            return Response({'detail': exc.messages},
                            status=status.HTTP_400_BAD_REQUEST)
        return super().handle_exception(exc)

    def get(self, request, name, **kwargs):
        source = self.get_source(name)
        params = self.get_params(request)
        source = with_computed(source, params)
        with query_timeout(self.query_timeout):
            response = self.answer(request, source, params)
        if params and params.get('computed') and not encodable(
                getattr(response, 'data', None)):
            # SQLite answers the infinity.
            raise ValidationError(_('A value is out of range.'))
        return response

    def post(self, request, name, **kwargs):
        request_body(request)
        return self.get(request, name, **kwargs)

    def answer(self, request, source, params):
        raise NotImplementedError


class DataSourceInfoView(DataSourceView):
    """The name, the label and the columns of a source."""

    def get_params(self, request):
        return None

    def answer(self, request, source, params):
        data = {
            'name': source.name,
            'label': str(source.get_label()),
            'columns': [c.as_dict() for c in source.columns(request)],
            'formats': sorted(available_formats(request)),
        }
        # Only the formats that say something of themselves.
        meta = {fmt: exporter_meta(fmt, exporter) for fmt, exporter
                in available_exporters(request).items() if hasattr(exporter, 'gt_meta')}
        if meta:
            data['format_meta'] = meta
        return Response(data)


class DataSourceRowsView(DataSourceView):
    """A page of rows of a source."""

    def answer(self, request, source, params):
        data = request.data if request.method == 'POST' and hasattr(
            request.data, 'get') else request.query_params
        offset = min(max(0, _int(data.get('offset', data.get('start')), 0)), MAX_NUMBER)
        limit = _int(data.get('limit', data.get('length')), 10)
        if limit < 0 or limit > MAX_PAGE_SIZE:
            limit = MAX_PAGE_SIZE
        queryset = apply_params(source, request, params)
        columns = selected_columns(source, request, params)
        # The columns of the breaks, read with the rows also when not shown.
        shown = {column.name for column in columns}
        extra = [column for column in break_columns(source, request, params)
                 if column.name not in shown]
        rows = serialize_rows(source, request, queryset[offset:offset + limit],
                              columns + extra)
        css = highlight_classes(source, request, queryset,
                                [row['pk'] for row in rows], params['highlights'])
        for row in rows:
            if row['pk'] in css:
                row['DT_RowClass'] = css[row['pk']]
        groups = break_groups(source, request, params, rows) \
            if params.get('break') else None
        for column in extra:
            for row in rows:
                del row[column.name]
        filtered = queryset.count()
        # Without filters nor a search every row is selected: no second COUNT.
        total = filtered if not params['filters'] and \
            not (params['search'] or '').strip() \
            else source_queryset(source, request, {}).count()
        body = {
            'data': rows,
            'recordsTotal': total,
            'recordsFiltered': filtered,
            'draw': _int(data.get('draw'), 0),
        }
        if groups is not None:
            body['break'] = groups
        return Response(body)


class DataSourceAggregateView(DataSourceView):
    """Aggregates of a source by group."""

    def answer(self, request, source, params):
        return Response(aggregate(source, request, params))


class DataSourcePivotView(DataSourceView):
    """A source crossed by two columns."""

    def answer(self, request, source, params):
        return Response(pivot(source, request, params))


class DataSourceFacetsView(DataSourceView):
    """The values of some columns of a source, with their counts."""

    def answer(self, request, source, params):
        # ?columns=a,b; in a POST body it is "facets", because "columns" is
        # the parameter that picks the columns of the rows.
        columns = request.query_params.get('columns')
        if columns is None and request.method == 'POST':
            columns = request_body(request).get('facets')
        if isinstance(columns, str):
            columns = [name for name in columns.split(',') if name]
        if not columns:
            raise ValidationError(_('"columns" is required.'))
        if not isinstance(columns, list):
            raise ValidationError(_('"%s" must be a list.') % 'facets')
        return Response(facets(source, request, params, columns))


class DataSourceExportView(DataSourceView):
    """A source as a file."""

    #: Whether ``GT_DATASOURCE_EXPORT_HANDLER`` gets the export first; a
    #: subclass that must always answer the file itself sets it to False.
    use_export_handler = True

    def answer(self, request, source, params):
        fmt = request.query_params.get('fmt')
        if fmt is None and request.method == 'POST':
            fmt = request_body(request).get('fmt')
        if fmt is not None and not isinstance(fmt, str):
            raise ValidationError(_('"fmt" has to be a string.'))
        return handle_export(source, request, params, fmt or 'csv',
                             use_handler=self.use_export_handler)


def request_body(request):
    """The body of a DRF ``request`` as a dict (the JSON object, or the form
    fields of a POST); any other JSON document (a list, a number) is a
    ``ValidationError``, a 400."""
    if not hasattr(request.data, 'get'):
        raise ValidationError(_('The body has to be a JSON object.'))
    return request.data


def params_json(params):
    """The parameter document as the ``params`` query string value."""
    return json.dumps(params or {}, separators=(',', ':'))
