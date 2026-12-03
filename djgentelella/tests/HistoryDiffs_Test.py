"""The values before and after in the history, the reason of a change, and the
export of the rows of a viewset (E8)."""

import json
from datetime import date
from decimal import Decimal
from importlib.util import find_spec
from io import BytesIO
from unittest import skipUnless
from urllib.parse import quote

from django.contrib.admin.models import LogEntry
from django.contrib.auth.models import User
from django.db import models
from django.test import SimpleTestCase, TestCase, override_settings
from django_filters import FilterSet
from openpyxl import load_workbook
from rest_framework import serializers
from rest_framework.test import APIRequestFactory, force_authenticate

from demoapp.models import Product, ProductCategory, ProductTag
from djgentelella.datasources.export import row_limit
from djgentelella.history.api import BaseViewSetWithLogs, HistoryViewSet
from djgentelella.history.diffs import (
    diff,
    is_sensitive,
    public_extra,
    redact,
    snapshot,
)
from djgentelella.history.serializers import (
    HistoryDataTableSerializer,
    HistoryRelationsMixin,
    HistorySerializer,
)
from djgentelella.history.utils import add_log
from djgentelella.models import HistoryRelation as LogRelation
from djgentelella.objectexport import ExportMixin
from djgentelella.objectmanagement import AuthAllPermBaseObjectManagement
from djgentelella.parents import ParentObjectMixin
from djgentelella.permission_management import AllPermissionByAction
from djgentelella.tests.DesignsData_Test import grant

REASON = 'Because the supplier said so'


class ProductLogSerializer(serializers.ModelSerializer):
    class Meta:
        model = Product
        fields = ['name', 'price', 'category', 'tags', 'available_since', 'description']


class LoggedProducts(BaseViewSetWithLogs):
    queryset = Product.objects.all()
    serializer_class = ProductLogSerializer
    permission_classes = (AllPermissionByAction,)
    perms = {name: ['demoapp.change_product'] for name in (
        'update', 'partial_update', 'destroy')}
    log_diffs = True


class FullHistory(HistoryRelationsMixin, HistorySerializer):
    pass


class FullHistoryTable(HistoryDataTableSerializer):
    data = serializers.ListField(child=FullHistory())


class FullHistoryViewSet(HistoryViewSet):
    serializer_class = FullHistoryTable


class DiffBase(TestCase):
    def setUp(self):
        self.user = grant(User.objects.create_user('ana'), 'demoapp.change_product',
                          'demoapp.view_product', 'admin.view_logentry')
        self.food = ProductCategory.objects.create(name='Food')
        self.tools = ProductCategory.objects.create(name='Tools')
        self.red, self.blue = [ProductTag.objects.create(name=name)
                               for name in ('red', 'blue')]
        self.product = Product.objects.create(name='Bread', price=Decimal('2.00'),
                                              category=self.food)
        self.product.tags.add(self.red)

    def call(self, viewset, method, action, data=None, user=None, **kwargs):
        headers = kwargs.pop('headers', {})
        request = getattr(APIRequestFactory(), method)(
            '/', data if method == 'get' else json.dumps(data or {}),
            **({} if method == 'get' else {'content_type': 'application/json'}),
            headers=headers)
        force_authenticate(request, user or self.user)
        return viewset.as_view({method: action})(request, **kwargs)

    def patch(self, viewset=LoggedProducts, **data):
        return self.call(viewset, 'patch', 'partial_update', data, pk=self.product.pk)

    def extra(self):
        entry = LogEntry.objects.latest('pk')
        row = entry.gt_relations.filter(content_type__isnull=True).first()
        return row.data if row else {}


class LogDiffsTests(DiffBase):
    def test_what_changed(self):
        self.patch(price='3.50', name='Bread', category=self.tools.pk,
                   tags=[self.blue.pk], available_since='2026-01-02')
        self.assertEqual(self.extra()['diffs'], {
            'price': {'old': '2.00', 'new': '3.50'},
            'category': {'old': {'id': self.food.pk, 'text': 'Food'},
                         'new': {'id': self.tools.pk, 'text': 'Tools'}},
            'tags': {'added': [{'id': self.blue.pk, 'text': 'blue'}],
                     'removed': [{'id': self.red.pk, 'text': 'red'}]},
            'available_since': {'old': None, 'new': '2026-01-02'}})

    def test_off_by_default(self):
        class Plain(LoggedProducts):
            log_diffs = False

        self.patch(Plain, price='9')
        self.assertNotIn('diffs', self.extra())

    def test_only_the_named_and_never_the_excluded(self):
        class Named(LoggedProducts):
            log_diffs = ['price', 'name']
            log_diffs_exclude = ('name',)

        self.patch(Named, price='9', name='x', description='y')
        self.assertEqual(list(self.extra()['diffs']), ['price'])

    def test_what_the_server_sets(self):
        class Owned(LoggedProducts):
            def get_save_kwargs(self, serializer, action):
                return {'status': 'active'}

        self.patch(Owned, price='2.00')
        self.assertEqual(self.extra()['diffs'],
                         {'status': {'old': 'draft', 'new': 'active'}})

    def test_the_change_and_its_entry_go_together(self):
        class Broken(LoggedProducts):
            def get_log_extra(self, instance):
                raise RuntimeError('no log')

        with self.assertRaises(RuntimeError):
            self.patch(Broken, price='9')
        self.product.refresh_from_db()
        self.assertEqual(self.product.price, 2)

    def test_a_long_text(self):
        self.patch(description='x' * 3000)
        self.patch(description='x' * 2999 + 'y')
        found = self.extra()['diffs']['description']
        self.assertTrue(found['truncated'])
        self.assertLess(len(found['new']), 2100)


class KeptTests(SimpleTestCase):
    def test_sensitive_names(self):
        for name in ('password', 'api_key', 'X-Authorization', 'user_token',
                     'private-key', 'credentials', 'client_secret'):
            self.assertTrue(is_sensitive(name), name)
        self.assertFalse(is_sensitive('name'))
        with override_settings(GT_HISTORY_SENSITIVE=['SALARY']):
            self.assertTrue(is_sensitive('salary'))
            self.assertTrue(is_sensitive('password'))

    def test_inside_a_json(self):
        self.assertEqual(
            redact({'a': [{'Authorization': 'x', 'b': 1}], 'token': {'c': 2}}),
            {'a': [{'Authorization': '***', 'b': 1}], 'token': '***'})

    def test_the_fields_of_a_model(self):
        class KeptModel(models.Model):
            name = models.CharField(max_length=9)
            password = models.CharField(max_length=9)
            options = models.JSONField(default=dict)
            raw = models.BinaryField()

            class Meta:
                app_label = 'demoapp'

        row = KeptModel(name='a', password='b', raw=b'x',
                        options={'k': 1, 'token': 'z'})
        names = ['name', 'password', 'options', 'raw', 'nope']
        self.assertEqual(snapshot(row, names), {'name': 'a'})
        self.assertEqual(snapshot(row, names, ['options']),
                         {'name': 'a', 'options': {'k': 1, 'token': '***'}})
        before = snapshot(row, ['name'])
        row.name = 'c'
        self.assertEqual(diff(before, snapshot(row, ['name'])),
                         {'name': {'old': 'a', 'new': 'c'}})


@override_settings(GT_HISTORY_ALLOWED_MODELS=None)
class SeenTests(DiffBase):
    def list(self, user=None, **params):
        response = self.call(FullHistoryViewSet, 'get', 'list', params or None, user)
        return response.data

    def test_who_may_not_see_the_object_sees_no_values(self):
        self.patch(price='9')
        reader = grant(User.objects.create_user('reader'), 'admin.view_logentry')
        self.assertIn('diffs', self.list(limit=10)['data'][0]['extra'])
        extra = self.list(reader, limit=10)['data'][0]['extra']
        self.assertNotIn('diffs', extra)
        self.assertIn('path', extra)

    def test_of_an_object_that_is_gone_nobody(self):
        self.patch(price='9')
        self.product.delete()
        self.assertNotIn('diffs', self.list(limit=10)['data'][0]['extra'])

    def test_they_are_not_found_by_counting(self):
        self.patch(price='9')
        for wanted in ({'diffs__price__new': '9.00'}, {'diffs': {}},
                       {'justification': 'x'}, {'method': 'PATCH',
                                                'diffs__price__old': '2.00'},
                       {'icontains': '9.00'}, {'regex': '9'}, {'has_key': 'diffs'},
                       {'contains': {'diffs': {}}}, {'isnull': 'x'}, {'': 1},
                       {'method__icontains': 'PAT'}, {'a\0': 1}):
            data = self.list(limit=10, extra=json.dumps(wanted))
            self.assertEqual(data['recordsFiltered'], 0, wanted)
        data = self.list(limit=10, extra=json.dumps({'method': 'PATCH'}))
        self.assertEqual(data['recordsFiltered'], 1)

    def test_some_fields(self):
        extra = {'diffs': {'a': 1, 'b': 2}, 'justification': 'x', 'ip': 'y'}
        self.assertEqual(public_extra(extra, None), extra)
        self.assertEqual(public_extra(extra, set()), {'ip': 'y'})
        self.assertEqual(public_extra(extra, {'a'}),
                         {'ip': 'y', 'justification': 'x', 'diffs': {'a': 1}})
        self.assertIsNone(public_extra(None, set()))

    def test_the_other_entries_are_as_they_were(self):
        add_log(self.user, self.product, 2, change_message='m', extra={'k': 'v'})
        reader = grant(User.objects.create_user('reader'), 'admin.view_logentry')
        self.assertEqual(self.list(reader, limit=10)['data'][0]['extra'], {'k': 'v'})


class JustificationTests(DiffBase):
    class Viewset(LoggedProducts):
        def justification_required(self, instance, action, validated_data=None):
            return action == 'destroy' or 'price' in (validated_data or {})

    def test_an_update(self):
        for data in ({}, {'_justification': 'short'}, {'_justification': 'x' * 1001},
                     {'_justification': 5}, {'_justification': 'x' * 20 + '\0'}):
            response = self.patch(self.Viewset, price='9', **data)
            self.assertEqual(response.status_code, 400, data)
            self.assertEqual(list(response.data), ['_justification'])
        self.product.refresh_from_db()
        self.assertEqual(self.product.price, 2)
        self.assertEqual(LogEntry.objects.count(), 0)
        response = self.patch(self.Viewset, price='9', _justification=REASON)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.extra()['justification'], REASON)
        self.assertEqual(self.patch(self.Viewset, name='z').status_code, 200)

    def test_not_asked_before_the_rest_is_right(self):
        response = self.patch(self.Viewset, price='not a number')
        self.assertEqual(list(response.data), ['price'])
        user = User.objects.create_user('none')
        response = self.call(self.Viewset, 'patch', 'partial_update', {'price': '9'},
                             user, pk=self.product.pk)
        self.assertEqual(response.status_code, 403)

    def test_a_deletion(self):
        def delete(**kwargs):
            return self.call(self.Viewset, 'delete', 'destroy', pk=self.product.pk,
                             **kwargs).status_code

        self.assertEqual(delete(), 400)
        self.assertTrue(Product.objects.exists())
        self.assertEqual(delete(headers={'X-GT-Justification': quote(REASON + ' ñ')}),
                         204)
        self.assertEqual(self.extra()['justification'], REASON + ' ñ')

    def test_one_that_was_not_asked_for(self):
        for wrong in ('x' * 1001, 'x' * 20 + '\0', 'short'):
            response = self.patch(self.Viewset, name=wrong[:3] + 'n',
                                  _justification=wrong)
            self.assertEqual(response.status_code, 200)
            self.assertNotIn('justification', self.extra())
        self.patch(self.Viewset, name='z', _justification=REASON)
        self.assertEqual(self.extra()['justification'], REASON)

    def test_a_body_that_is_not_read(self):
        request = APIRequestFactory().delete('/', '<x/>', content_type='text/xml')
        force_authenticate(request, self.user)
        response = LoggedProducts.as_view({'delete': 'destroy'})(
            request, pk=self.product.pk)
        self.assertEqual(response.status_code, 204)

    def test_the_diffs_are_of_one_entry(self):
        class Two(LoggedProducts):
            def perform_update(self, serializer):
                super().perform_update(serializer)
                self._add_log(self.other, 2, [], 'other')

        Two.other = self.food
        self.patch(Two, price='9')
        self.assertNotIn('diffs', self.extra())

    def test_a_perform_of_the_project(self):
        """It logs without calling super()."""
        class Own(self.Viewset):
            def perform_create(self, serializer):
                serializer.save()
                self._add_log(serializer.instance, 1, [], 'made')

        Own.perms = {'create': []}
        Own.permission_classes = ()
        response = self.call(Own, 'post', 'create', {
            'name': 'n', 'price': '1', 'category': self.food.pk, 'tags': [self.red.pk],
            '_justification': REASON})
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(self.extra()['justification'], REASON)


class ProductFilter(FilterSet):
    class Meta:
        model = Product
        fields = ['status']


class ExportProducts(ExportMixin, AuthAllPermBaseObjectManagement):
    queryset = Product.objects.all()
    serializer_class = ProductLogSerializer
    filterset_class = ProductFilter
    search_fields = ['name']
    ordering_fields = ['name', 'price']
    ordering = ('-name',)
    perms = {'list': ['demoapp.view_product']}
    export_formats = ('csv', 'json', 'ods')


class LimitTests(SimpleTestCase):
    def test_an_ods_holds_fewer(self):
        with override_settings(GT_DATASOURCE_EXPORT_MAX_ROWS=50000):
            self.assertEqual(row_limit('ods'), 10000)
            self.assertEqual(row_limit('xlsx'), 50000)
            with override_settings(GT_DATASOURCE_ODS_MAX_ROWS=None):
                self.assertEqual(row_limit('ods'), 50000)
        with override_settings(GT_DATASOURCE_EXPORT_MAX_ROWS=5):
            self.assertEqual(row_limit('ods'), 5)


class ExportViewsetTests(DiffBase):
    def setUp(self):
        super().setUp()
        for name, status in (('Alpha', 'active'), ('=Beta', 'active'),
                             ('Gamma', 'draft')):
            Product.objects.create(name=name, price=1, status=status,
                                   category=self.food,
                                   available_since=date(2026, 1, 1))

    def export(self, viewset=ExportProducts, user=None, **params):
        params.setdefault('fmt', 'json')
        response = self.call(viewset, 'get', 'export_filtered', params, user)
        if getattr(response, 'streaming', False):
            return response.status_code, b''.join(response.streaming_content).decode()
        if response.status_code == 200 and params['fmt'] == 'json':
            return 200, json.loads(response.content)
        return response.status_code, response.data if hasattr(response, 'data') \
            else response.content

    def names(self, **params):
        status, data = self.export(**params)
        self.assertEqual(status, 200, data)
        return [row['name'] for row in data['data']]

    def test_every_row_as_it_is_filtered(self):
        for params in ({}, {'status': 'active'}, {'search': 'lph'},
                       {'ordering': 'price,name'}, {'status': 'draft',
                                                    'ordering': 'name'}):
            listed = self.call(ExportProducts, 'get', 'list',
                               {**params, 'limit': 100}).data
            self.assertEqual(self.names(**params, limit=1, offset=1),
                             [row['name'] for row in listed['data']], params)
            self.assertEqual(len(listed['data']), listed['recordsFiltered'])

    def test_the_columns(self):
        _status, data = self.export()
        self.assertEqual([column['name'] for column in data['columns']], [
            'name', 'price', 'category', 'tags', 'available_since', 'description'])

        class Chosen(ExportProducts):
            export_fields = (('name', 'What'), 'category__name', ('nope', 'x'))

        _status, data = self.export(Chosen)
        self.assertEqual([(column['name'], column['label'])
                          for column in data['columns']][0], ('name', 'What'))
        self.assertEqual(len(data['columns']), 2)

        class Hidden(Chosen):
            gtdesign_hidden = frozenset({'category'})

        _status, data = self.export(Hidden)
        self.assertEqual([column['name'] for column in data['columns']], ['name'])

        class Own(ExportProducts):
            export_fields = ('name', 'category__name', 'price')

            def get_export_hidden(self):
                return {'category__name', 'price'}

        _status, data = self.export(Own)
        self.assertEqual([column['name'] for column in data['columns']], ['name'])

    def test_the_perms_of_the_parent_are_those_of_the_list(self):
        class Child(ParentObjectMixin):
            action = 'export_filtered'
            parent_perms = {'list': ['a.b']}

        self.assertEqual(Child().get_parent_perms(), ['a.b'])
        Child.parent_perms = {'list': ['a.b'], 'export_filtered': ['c.d']}
        self.assertEqual(Child().get_parent_perms(), ['c.d'])

    def test_a_relation_that_is_no_column(self):
        class Row(serializers.ModelSerializer):
            content_object = serializers.CharField()

            class Meta:
                model = LogRelation
                fields = ['object_id', 'content_object']

        class Generic(ExportProducts):
            queryset = LogRelation.objects.all()
            serializer_class = Row
            filterset_class = None
            search_fields = []
            ordering = ('pk',)

        status, data = self.export(Generic)
        self.assertEqual((status, [c['name'] for c in data['columns']]),
                         (200, ['object_id']))

    def test_the_permissions(self):
        reader = User.objects.create_user('none')
        self.assertEqual(self.export(user=reader)[0], 403)

        class Own(ExportProducts):
            perms = {'list': [], 'export_filtered': ['demoapp.delete_product']}

        self.assertEqual(self.export(Own)[0], 403)
        user = grant(self.user, 'demoapp.delete_product')
        self.assertEqual(self.export(Own, user)[0], 200)

    def test_what_is_refused(self):
        for fmt in ('xlsx', 'nope', ''):
            self.assertEqual(self.export(fmt=fmt)[0], 400, fmt)

        class Closed(ExportProducts):
            export_formats = ()

        self.assertEqual(self.export(Closed)[0], 404)

        class Small(ExportProducts):
            export_max_rows = 2

        self.assertEqual(self.export(Small)[0], 413)

    def test_it_never_reaches_the_handler(self):
        """A handler of the project rebuilds a source by its name: this one is
        nowhere."""
        def handler(request, source, params, fmt):
            raise AssertionError('called')

        with override_settings(GT_DATASOURCE_EXPORT_HANDLER=handler):
            self.assertEqual(self.export()[0], 200)

    def test_formulas_of_the_headers(self):
        class Named(ExportProducts):
            export_fields = (('name', '=HYPERLINK("x")'),)
            export_formats = ('csv', 'xlsx')

        _status, text = self.export(Named, fmt='csv')
        self.assertIn("'=HYPERLINK", text)
        request = APIRequestFactory().get('/', {'fmt': 'xlsx'})
        force_authenticate(request, self.user)
        response = Named.as_view({'get': 'export_filtered'})(request)
        sheet = load_workbook(BytesIO(response.content)).active
        self.assertEqual(sheet['A1'].data_type, 's')

    def test_formulas(self):
        _status, text = self.export(fmt='csv')
        self.assertIn("'=Beta", text)

    @skipUnless(find_spec('odf'), 'odfpy is not installed')
    def test_ods(self):
        from odf import teletype  # noqa: PLC0415 -- optional dependency
        from odf.opendocument import load  # noqa: PLC0415 -- optional dependency
        from odf.table import (  # noqa: PLC0415 -- optional dependency
            TableCell,
            TableRow,
        )
        status, content = self.export(fmt='ods')
        self.assertEqual(status, 200)
        rows = load(BytesIO(content)).getElementsByType(TableRow)
        cells = [[teletype.extractText(cell) for cell in
                  row.getElementsByType(TableCell)] for row in rows]
        self.assertEqual(len(cells), 1 + Product.objects.count())
        self.assertIn("'=Beta", [row[0] for row in cells])
        types = [cell.getAttribute('valuetype') for cell in
                 rows[1].getElementsByType(TableCell)]
        self.assertEqual(types[:2], ['string', 'float'])
        self.assertFalse(any(cell.getAttribute('formula') for row in rows
                             for cell in row.getElementsByType(TableCell)))
