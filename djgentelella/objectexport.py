"""Export the rows of a viewset as they are filtered, searched and ordered."""

from django.core.exceptions import FieldDoesNotExist, ValidationError
from django.http import Http404
from django.utils.text import slugify
from django.utils.translation import gettext as _
from rest_framework.decorators import action
from rest_framework.response import Response

from djgentelella.datasources.base import ModelDataSource
from djgentelella.datasources.export import ExportTooLarge, available_formats, export


class QuerySetSource(ModelDataSource):
    """The rows of a viewset, not registered anywhere: its queryset, with its order,
    and whoever may list them."""

    keep_ordering = True

    def __init__(self, queryset, fields, labels=None):
        self.labels = labels or {}
        model = queryset.model
        super().__init__(model, name=slugify(str(model._meta.verbose_name_plural))
                         or 'export', fields=fields, perms=[], queryset=queryset)

    def has_permission(self, request):
        return True

    def column_for(self, path):
        column = super().column_for(path)
        if path in self.labels:
            column.label = self.labels[path]
        return column


class ExportMixin:
    """``GET export/?fmt=``: every row of the list -- its filters, its search and its
    ordering, not a page -- as one of :attr:`export_formats`. Before
    ``BaseObjectManagement``.

    It takes the ``perms`` of ``export_filtered`` or, without an entry, those of
    ``list``. It does not call ``list()``: what a ``list()`` of the project narrows
    goes in ``get_queryset()``, ``filter_queryset()``, the permission classes or
    :meth:`get_export_queryset`.
    """

    export_formats = ()
    #: ``(field, label)`` pairs or names, ORM paths; empty: the model fields of the
    #: row, with those a column condition hides left out. The values are those of the
    #: model, not of the serializer: one that masks a value needs this list.
    export_fields = ()
    export_max_rows = 50000
    export_max_bytes = None

    def check_permissions(self, request):
        if getattr(self, 'action', None) != 'export_filtered' or \
                'export_filtered' in (getattr(self, 'perms', None) or {}):
            return super().check_permissions(request)
        self.action = 'list'
        try:
            return super().check_permissions(request)
        finally:
            self.action = 'export_filtered'

    def get_export_queryset(self):
        return self.filter_queryset(self.get_queryset())

    def get_export_hidden(self):
        """The columns whoever asks may not see, of ``export_fields`` too."""
        return getattr(self, 'gtdesign_hidden', None) or ()

    def _row_fields(self):
        """``{name: source}`` of the fields a row of ``list`` has."""
        self.action = 'list'
        try:
            serializer = self.get_serializer(
                {'data': [], 'draw': 1, 'recordsTotal': 0, 'recordsFiltered': 0})
        finally:
            self.action = 'export_filtered'
        data = serializer.fields.get('data')
        fields = data.child.fields if hasattr(getattr(data, 'child', None), 'fields') \
            else serializer.fields
        return {name: field.source for name, field in fields.items()
                if not field.write_only}

    def get_export_fields(self, queryset):
        """``[(path, label or None)]`` of the columns."""
        hidden = set(self.get_export_hidden())
        if self.export_fields:
            pairs = [item if isinstance(item, (list, tuple)) else (item, None)
                     for item in self.export_fields]
        else:
            pairs = [(source, None) for source in self._row_fields().values()]
        found = []
        for path, label in pairs:
            try:
                field = queryset.model._meta.get_field(path.split('__')[0])
            except (FieldDoesNotExist, AttributeError):
                continue
            if {path, path.split('__')[0]} & hidden or not field.concrete and \
                    not field.many_to_many or field.auto_created and \
                    not field.concrete:
                continue
            found.append((path, label))
        return found

    @action(detail=False, methods=['get'], url_path='export')
    def export_filtered(self, request, *args, **kwargs):
        if not self.export_formats:
            raise Http404()
        fmt = request.query_params.get('fmt', '')
        if fmt not in self.export_formats or fmt not in available_formats(request):
            return Response({'detail': _('Unknown export format: %s') % fmt},
                            status=400)
        queryset = self.get_export_queryset()
        pairs = self.get_export_fields(queryset)
        source = QuerySetSource(queryset, [path for path, _label in pairs],
                                {path: label for path, label in pairs if label})
        try:
            return export(source, request, {}, fmt, max_rows=self.export_max_rows,
                          max_bytes=self.export_max_bytes)
        except ExportTooLarge as error:
            return Response({'detail': error.messages}, status=413)
        except ValidationError as error:
            return Response({'detail': error.messages}, status=400)
