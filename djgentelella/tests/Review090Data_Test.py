"""What the review of 0.9.0 found in the data sources, the LOVs and the exports:
each of these failed before its fix."""

import json
import os
import shutil
import tempfile
from datetime import date, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.sites.models import Site
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection, transaction
from django.test import (
    RequestFactory,
    SimpleTestCase,
    TestCase,
    override_settings,
)
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from rest_framework import serializers
from rest_framework.test import APIRequestFactory, force_authenticate

from demoapp.models import Product
from djgentelella import lov_store
from djgentelella.datasources import api, export as export_module
from djgentelella.datasources.base import RestrictedDataSource
from djgentelella.datasources.computed import ComputedDataSource
from djgentelella.datasources.export import export, pdf_context
from djgentelella.datasources.query import facets
from djgentelella.export_jobs import jobs
from djgentelella.jsonutils import encodable, loads
from djgentelella.models import ListOfValues
from djgentelella.notification import get_site_url
from djgentelella.serializers.lov import LOVSerializerField
from djgentelella.serializers.timeline import DateSerializer
from djgentelella.tests import Computed_Test as computed_test, Scoped_Test

User = get_user_model()


def op(name, *args):
    return {'op': name, 'args': list(args)}


class HostileInputTests(computed_test.ComputedBase):
    def post(self, body, view=api.DataSourceRowsView, **query):
        url = '/?' + '&'.join('%s=%s' % item for item in query.items())
        request = APIRequestFactory().post(
            url, body if isinstance(body, str) else json.dumps(body),
            content_type='application/json')
        force_authenticate(request, self.user)
        return view.as_view()(request, name='tests.computed').status_code

    def test_numbers_out_of_range(self):
        self.assertEqual(self.post('{"limit": 1e400}'), 200)
        # PostgreSQL compares it and finds none; SQLite cannot take it.
        self.assertIn(self.post({'filters': [
            {'column': 'id', 'op': 'in', 'value': [10 ** 30]}]}), (200, 400))
        self.assertEqual(self.post('{"filters": [{"column": "price", "op": "gte", '
                                   '"value": 0, "x": 1e400}]}'), 400)

    def test_a_computed_number_too_large(self):
        expr = op('mul', {'column': 'price'}, 1e17, 1e17, 1e17)
        for _index in range(5):
            expr = op('mul', expr, 1e17, 1e17, 1e17, 1e17)
        spec = {'computed': [{'name': 'x', 'type': 'decimal', 'expr': expr}],
                'columns': ['x']}
        for view, query in ((api.DataSourceRowsView, {}),
                            (api.DataSourceFacetsView, {'columns': 'x'})):
            # PostgreSQL aborts the transaction, here the one of the test.
            # savepoint() is deprecated in Django 6.1.
            before = getattr(transaction, 'savepoint_create', None) \
                or transaction.savepoint
            before = before()
            self.assertEqual(self.post(spec, view, **query), 400)
            transaction.savepoint_rollback(before)

    def test_parameters_of_another_type(self):
        self.assertEqual(self.post({'facets': 5}, api.DataSourceFacetsView), 400)
        self.assertEqual(self.post({'ordering': [1]}, ordering='name'), 400)

    def test_lone_surrogates(self):
        self.assertEqual(self.post('{"search": "\\ud800"}'), 400)
        self.assertEqual(self.post({'filters': [
            {'column': 'name', 'op': 'eq', 'value': '\ud800'}]}), 400)
        self.assertEqual(self.post({'computed': [{
            'name': 'x', 'type': 'string',
            'expr': op('concat', {'column': 'name'}, '\ud800')}]}), 400)

    def test_the_facet_of_a_date_with_rows_without_one(self):
        found = facets(self.source, self.request, {}, ['available_since'])
        empty = found['available_since'][-1]
        self.assertEqual((empty['value'], empty['op'], empty['count']),
                         (None, 'isnull', 1))


class JSONTests(SimpleTestCase):
    def test_only_what_is_json(self):
        for text in ('NaN', '[Infinity]', '{"a": -Infinity}', '1e400', '[' * 100000):
            with self.assertRaises(ValueError):
                loads(text)
        self.assertEqual(loads('[1, 2.5, 1e3]'), [1, 2.5, 1000.0])
        self.assertTrue(encodable({'a': [date(2026, 1, 1), 'é', 2.5]}))
        for value in ('\ud800', float('nan'), float('inf'), {'\ud800': 1},
                      Decimal('Infinity')):
            self.assertFalse(encodable({'a': value}))


class ExportBreaksTests(computed_test.ComputedBase):
    PARAMS = {'break': [{'column': 'category'}], 'columns': ['name']}

    def run_with(self, change, function):
        grouped = export_module.grouped

        def then_change(*args):
            found = grouped(*args)
            change()
            return found

        with mock.patch.object(export_module, 'grouped', then_change):
            return function()

    def test_a_row_that_comes_in_between(self):
        for fmt in ('xlsx', 'json'):
            def add(name='A%s' % fmt):
                Product.objects.create(name=name, price=1, status='active',
                                       category=self.food)

            self.assertEqual(self.run_with(add, lambda fmt=fmt: export(
                self.source, self.request, self.PARAMS, fmt).status_code), 200)

    def test_the_groups_are_those_of_each_row(self):
        params = {**self.PARAMS, 'ordering': ['name']}
        with mock.patch.object(export_module, 'serialize_rows',
                               wraps=export_module.serialize_rows) as read:
            first = pdf_context(self.source, self.request, params)
            self.assertTrue(read.called)
        # A row read for the groups and gone from the file.
        drill = Product.objects.get(name='Apple')
        rows = export_module.iter_rows

        def without(source, request, queryset, columns, display=True, **kwargs):
            return (row for row in rows(source, request, queryset, columns,
                                        display=display, **kwargs)
                    if not display or row['pk'] != drill.pk)

        with mock.patch.object(export_module, 'iter_rows', without):
            second = pdf_context(self.source, self.request, params)
        self.assertEqual(len(second['rows']), len(first['rows']) - 1)

        def titles(context):
            return [group['cells'][0]['text'] for row in context['rows']
                    for group in row['groups']]

        self.assertEqual(titles(first), titles(second))


class MayExportTests(SimpleTestCase):
    def test_the_rule_of_the_source_is_asked(self):
        source = SimpleNamespace(
            name='x', perms=[], get_label=lambda: 'x', specs=[],
            has_permission=lambda request: True, may_export=lambda request: False)
        self.assertFalse(ComputedDataSource(source, []).may_export(None))
        self.assertFalse(RestrictedDataSource(source, ['a']).may_export(None))
        source.may_export = lambda request: True
        self.assertTrue(ComputedDataSource(source, []).may_export(None))
        self.assertTrue(RestrictedDataSource(source, ['a']).may_export(None))
        request = SimpleNamespace(user=None)
        self.assertFalse(RestrictedDataSource(
            source, ['a'], perms=['a.b']).may_export(request))


class OrphanFilesTests(TestCase):
    def test_only_the_files_of_jobs_are_deleted(self):
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root)
        mine = ('7-20200101000000', '7-20200101000000_aB3dE6g')
        for name in ('backup.sql', '7-report', *mine):
            path = os.path.join(root, name)
            open(path, 'w').close()
            os.utime(path, (1, 1))
        with override_settings(GT_EXPORT_JOB_ROOT=root):
            self.assertEqual(jobs.delete_orphans(), 2)
        self.assertEqual(sorted(os.listdir(root)), ['7-report', 'backup.sql'])


class LovImportTests(TestCase):
    def setUp(self):
        self.client.force_login(User.objects.create_superuser('root'))

    def send(self, text):
        return self.client.post(reverse('gt_lovs_import'), {
            'file': SimpleUploadedFile('a.json', text.encode(), 'application/json')},
            headers={'host': 'testserver'})

    def test_files_that_cannot_be_kept(self):
        for text in ('[{"name": "a", "label": "\\ud800"}]',
                     '[{"name": "a", "translations": {"es": {"x": "\\ud800"}}}]',
                     '[{"name": "a", "translations": {"es": {"%s": "x"}}}]'
                     % ('v' * 300),
                     '[{"name": "a", "perms": [NaN]}]'):
            self.assertLess(self.send(text).status_code, 500, text[:60])
            self.assertFalse(ListOfValues.objects.exists(), text[:60])

    def test_errors(self):
        site = Site.objects.create(domain='z', name='z')
        for data, where in (({'name': 'a', 'label': '\ud800'}, '$'),
                            ({'name': 'a', 'translations': {'es': {'v' * 300: 'x'}}},
                             '$.translations.es'),
                            ({'name': 'a' * 100}, '$.name')):
            found = lov_store.lov_errors(data, site=site)
            self.assertIn(where, [error.path for error in found])
        self.assertEqual(lov_store.lov_errors({'name': 'a' * 100}), [])


class LovLabelTests(TestCase):
    def setUp(self):
        ListOfValues.objects.create(name='rv.x', login_required=False, entries=[
            {'value': 'one', 'label': 'One'}, {'value': 'two', 'label': 'Two'}])
        self.rows = [Product.objects.create(name=name, price=1)
                     for name in ('one', 'two')]
        self.request = RequestFactory().get('/')
        self.request.user = User.objects.create_superuser('root')

        class Row(serializers.ModelSerializer):
            name = LOVSerializerField('rv.x')

            class Meta:
                model = Product
                fields = ['name']

        self.serializer = Row

    def texts(self, **context):
        return [row['name']['text'] for row in self.serializer(
            self.rows, many=True, context={'request': self.request, **context}).data]

    def test_every_row_has_its_label(self):
        self.assertEqual(self.texts(), ['One', 'Two'])
        self.assertEqual(self.texts(gt_page=self.rows), ['One', 'Two'])
        found = [self.serializer(row, context={'request': self.request}).data
                 for row in self.rows]
        context = {'request': self.request}
        self.assertEqual([row['name']['text'] for row in found], ['One', 'Two'])
        self.assertEqual([self.serializer(row, context=context).data['name']['text']
                          for row in self.rows], ['One', 'Two'])

    def test_one_nested_in_another(self):
        outer, inner = self.rows

        class Outer(serializers.Serializer):
            other = serializers.SerializerMethodField()
            name = LOVSerializerField('rv.x')

            def get_other(serializer, obj):
                return self.serializer(inner, context=serializer.context).data

        row, = Outer([outer], many=True, context={
            'request': self.request, 'gt_page': [outer]}).data
        self.assertEqual((row['name']['text'], row['other']['name']['text']),
                         ('One', 'Two'))

    def test_a_dotted_source(self):
        class Wrapped(serializers.Serializer):
            label = LOVSerializerField('rv.x', source='item.name')

        rows = [SimpleNamespace(item=row) for row in self.rows]
        found = Wrapped(rows, many=True, context={
            'request': self.request, 'gt_page': rows}).data
        self.assertEqual([row['label']['text'] for row in found], ['One', 'Two'])

    def test_a_parent_is_not_read_for_its_pk(self):
        ListOfValues.objects.filter(name='rv.x').update(depends_on=['category'])

        def queries(many):
            rows = list(Product.objects.all())[:many]
            with CaptureQueriesContext(connection) as found:
                list(self.serializer(rows, many=True, context={
                    'request': self.request, 'gt_page': rows}).data)
            return len(found)

        category = computed_test.ProductCategory.objects.create(name='C')
        Product.objects.update(category=category)
        queries(1)
        self.assertEqual(queries(1), queries(2))


@override_settings(**{**Scoped_Test.SETTINGS, 'GT_SCOPE_RESOLVER': None},
                   ALLOWED_HOSTS=['*'])
class GlobalLovTests(TestCase):
    def test_a_role_of_a_scope_does_not_reach_the_global_lists(self):
        def provider(user, perm, scope, *, obj=None, request=None):
            return None if scope is None else True

        site = Site.objects.create(domain='a.example', name='A')
        Site.objects.clear_cache()
        self.addCleanup(Site.objects.clear_cache)
        row = ListOfValues.objects.create(name='global')
        self.client.force_login(
            User.objects.create_user('ana'),
            backend='django.contrib.auth.backends.ModelBackend')
        middleware = [*settings.MIDDLEWARE]
        if 'djgentelella.scoped.ScopeMiddleware' not in middleware:
            middleware.append('djgentelella.scoped.ScopeMiddleware')
        with override_settings(
                MIDDLEWARE=middleware, GT_PERMISSION_PROVIDERS=[provider],
                GT_SCOPE_RESOLVER=lambda request: site):
            response = self.client.post(reverse('gt_lovs_delete', args=[row.pk]),
                                        headers={'host': 'nosite.example'})
        self.assertEqual(response.status_code, 403)
        self.assertTrue(ListOfValues.objects.filter(pk=row.pk).exists())


class SmallThingsTests(TestCase):
    def test_the_url_of_a_view_without_arguments(self):
        request = RequestFactory().get('/')
        for kwargs in ({}, {'args': []}, {'kwargs': None}):
            self.assertEqual(get_site_url(request, 'gt_lovs', **kwargs),
                             'http://testserver' + reverse('gt_lovs'))

    def test_the_time_of_a_datetime(self):
        found = DateSerializer().to_representation(
            datetime(2026, 1, 2, 3, 4, 5, 6000))
        self.assertEqual(found, {'year': 2026, 'month': 1, 'day': 2, 'hour': 3,
                                 'minute': 4, 'second': 5, 'millisecond': 6})
        self.assertEqual(DateSerializer().to_representation(date(2026, 1, 2)),
                         {'year': 2026, 'month': 1, 'day': 2})

    def test_an_upload_without_a_file(self):
        self.client.force_login(User.objects.create_user('ana'))
        for name in ('tinymce_upload_image', 'tinymce_upload_video'):
            self.assertEqual(self.client.post(reverse(name)).status_code, 400)
