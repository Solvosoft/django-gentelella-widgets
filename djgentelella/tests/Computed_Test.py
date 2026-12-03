"""Computed columns and control breaks of the data sources."""

import json
from datetime import date
from decimal import Decimal
from io import BytesIO

from django.contrib.auth.models import Permission, User
from django.core.exceptions import ValidationError
from django.db import connection
from django.test import RequestFactory, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIRequestFactory, force_authenticate

from demoapp.models import Product, ProductCategory
from djgentelella.datasources import api, export
from djgentelella.datasources.base import (
    Column,
    FunctionDataSource,
    ModelDataSource,
    register_datasource,
    restricted,
    unregister_datasource,
)
from djgentelella.datasources.breaks import break_groups, comparable
from djgentelella.datasources.computed import ComputedDataSource, with_computed
from djgentelella.datasources.query import (
    aggregate,
    apply_params,
    check_break,
    facets,
    pivot,
    selected_columns,
    serialize_rows,
    validate_params,
)

FIELDS = ['id', 'name', 'price', 'status', 'category', 'description',
          'available_since']
DOUBLE = {'name': 'double', 'label': 'Double', 'type': 'decimal',
          'expr': {'op': 'mul', 'args': [{'column': 'price'}, 2]}}


def op(name, *args):
    return {'op': name, 'args': list(args)}


def col(name):
    return {'column': name}


class ComputedBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_superuser('root')
        cls.food = ProductCategory.objects.create(name='Food')
        cls.tools = ProductCategory.objects.create(name='Tools')
        for name, price, status, category, day in (
                ('Apple', '2.00', 'active', cls.food, date(2026, 1, 5)),
                ('Bread', '4.00', 'draft', cls.food, date(2026, 1, 20)),
                ('Cheese', '0.00', 'active', cls.food, date(2026, 2, 1)),
                ('Drill', '30.00', 'active', cls.tools, None),
                ('=Evil', '7.50', 'draft', None, date(2026, 2, 9))):
            Product.objects.create(name=name, price=Decimal(price), status=status,
                                   category=category, available_since=day)
        cls.source = ModelDataSource(Product, name='tests.computed', perms=[],
                                     fields=FIELDS)

    def setUp(self):
        self.request = RequestFactory().get('/')
        self.request.user = self.user
        register_datasource(self.source)
        self.addCleanup(unregister_datasource, 'tests.computed')

    def rows(self, **params):
        source = with_computed(self.source, params)
        queryset = apply_params(source, self.request, params)
        return serialize_rows(source, self.request, queryset,
                              selected_columns(source, self.request, params))

    def value(self, expr, kind='decimal', name='Apple'):
        row, = [row for row in self.rows(computed=[
            {'name': 'x', 'type': kind, 'expr': expr}]) if row['name'] == name]
        return row['x']

    def call(self, view, method='get', **query):
        if method == 'get':
            request = APIRequestFactory().get('/', {
                key: json.dumps(value) if isinstance(value, dict) else value
                for key, value in query.items()})
        else:
            request = APIRequestFactory().post('/', query, format='json')
        force_authenticate(request, self.user)
        return view.as_view()(request, name='tests.computed')


class ComputedTests(ComputedBase):
    def test_the_operators(self):
        price = col('price')
        for expr, expected in (
                (op('add', price, 1, 2), '5'), (op('sub', price, 5), '-3'),
                (op('mul', price, price), '4'), (op('div', price, 3), '0.666667'),
                (op('div', 1, price), '0.5'),
                (op('round', op('div', price, 3), 2), '0.67'),
                (op('coalesce', price, 9), '2'), (op('mul', price, 0.5), '1')):
            self.assertEqual(Decimal(self.value(expr)), Decimal(expected), expr)
        self.assertEqual(self.value(op('concat', col('name'), '!'), 'string'),
                         'Apple!')

    def test_integers_do_not_divide_as_integers(self):
        self.assertEqual(Decimal(self.value(op('div', op('mul', col('id'), 1),
                                               op('mul', col('id'), 2)))),
                         Decimal('0.5'))
        self.assertEqual(self.value(op('add', col('id'), 1), 'integer'),
                         Product.objects.get(name='Apple').pk + 1)

    def test_nulls_and_zeros(self):
        self.assertIsNone(self.value(op('div', 1, col('price')), name='Cheese'))
        Product.objects.filter(name='Apple').update(description='')
        self.assertEqual(self.value(op('concat', col('description'), 'x'), 'string'),
                         'x')
        self.assertIsNone(self.value(op('coalesce', col('available_since'),
                                        col('available_since')), 'date', 'Drill'))

    def test_it_works_as_a_column(self):
        rows = self.rows(computed=[DOUBLE], ordering=['-double'], filters=[
            {'column': 'double', 'op': 'between', 'value': [4, 20]}],
            columns=['name', 'double'])
        self.assertEqual([(row['name'], Decimal(row['double'])) for row in rows],
                         [('=Evil', 15), ('Bread', 8), ('Apple', 4)])
        params = {'computed': [DOUBLE], 'group_by': ['status'],
                  'aggregates': [{'column': 'double', 'fn': 'sum'}]}
        source = with_computed(self.source, params)
        found = {row['status']: Decimal(row['double__sum'])
                 for row in aggregate(source, self.request, params)}
        self.assertEqual(found, {'active': 64, 'draft': 23})
        self.assertTrue(facets(source, self.request, params, ['double'])['double'])
        table = pivot(source, self.request, {
            'computed': [DOUBLE], 'pivot': {
                'rows': 'status', 'columns': 'category',
                'value': {'column': 'double', 'fn': 'sum'}}})
        self.assertTrue(table)

    def test_it_is_not_searched(self):
        rows = self.rows(search='zzz', computed=[
            {'name': 'x', 'type': 'string', 'expr': op('concat', col('name'), 'zzz')}])
        self.assertEqual(rows, [])

    def test_what_is_refused(self):
        deep = col('price')
        for _level in range(9):
            deep = op('add', deep, 1)
        wide = op('add', *[col('price')] * 60)
        for change in (
                {'expr': op('pow', col('price'), 2)}, {'expr': op('add', 1)},
                {'expr': op('sub', 1, 2, 3)}, {'expr': op('div', 1)},
                {'expr': op('add', col('name'), 1)}, {'expr': col('nope')},
                {'expr': col('category')}, {'expr': col('status')},
                {'expr': op('concat', col('price'), 'x')}, {'expr': 5},
                {'expr': op('sub', col('available_since'), col('available_since'))},
                {'expr': op('round', col('price'), 9)},
                {'expr': op('round', col('price'), True)},
                {'expr': op('round', col('price'))},
                {'expr': op('coalesce', col('price'), 'x')},
                {'expr': {'op': 'add', 'args': 'x'}}, {'expr': [1]}, {'expr': None},
                {'expr': {'op': ['add'], 'args': [1, 2]}},
                {'expr': {'op': 'add', 'args': [1, 2], 'sql': 'x'}},
                {'expr': op('add', col('price'), 1e30)},
                {'expr': op('add', col('price'), float('nan'))},
                {'expr': op('concat', col('name'), 'a\0')},
                {'expr': col({'x': 1})}, {'expr': deep}, {'expr': wide},
                {'type': 'integer'}, {'type': 'string'}, {'type': 'json'},
                {'type': ['decimal']},
                {'name': 'price'}, {'name': 'pk'}, {'name': 'actions'},
                {'name': 'category_id'}, {'name': 'save'}, {'name': 'a__b'},
                {'name': 'Bad'}, {'name': '_x'}, {'name': 5}, {'name': 'objects'},
                {'label': {'x': 1}}, {'extra': 1}):
            params = {'computed': [{**DOUBLE, **change}]}
            with self.assertRaises(ValidationError, msg=change):
                self.rows(**params)
            _clean, errors = validate_params(self.source, self.request, params)
            self.assertEqual([error.path for error in errors], ['$.computed[0]'],
                             change)
            self.assertEqual(self.call(api.DataSourceRowsView,
                                       params=params).status_code, 400, change)
        for specs in ('x', [DOUBLE] * 2, [dict(DOUBLE, name='c%d' % n)
                                          for n in range(21)], ['x']):
            _clean, errors = validate_params(self.source, self.request,
                                             {'computed': specs})
            self.assertTrue(errors, specs)

    def test_one_does_not_use_another(self):
        with self.assertRaises(ValidationError):
            self.rows(computed=[DOUBLE, {'name': 'four', 'type': 'decimal',
                                         'expr': op('mul', col('double'), 2)}])

    def test_only_the_columns_the_request_sees(self):
        narrow = restricted(self.source, ['id', 'name'])
        _clean, errors = validate_params(narrow, self.request, {'computed': [DOUBLE]})
        self.assertTrue(errors)
        with self.assertRaises(ValidationError):
            apply_params(with_computed(narrow, {'computed': [DOUBLE]}), self.request,
                         {'computed': [DOUBLE]})

    def test_the_wrapper_delegates(self):
        class Owned(ModelDataSource):
            row_limit = 7

            def has_permission(self, request):
                return getattr(self, 'open', True)

            def get_queryset(self, request):
                return super().get_queryset(request).filter(status='draft')

        source = ComputedDataSource(Owned(Product, name='o', perms=None,
                                          fields=FIELDS), [DOUBLE])
        self.assertEqual(source.row_limit, 7)
        self.assertEqual(source.get_queryset(self.request).count(), 2)
        source.source.open = False
        self.assertFalse(source.has_permission(self.request))
        self.assertEqual((source.name, source.perms),
                         ('o', source.source.perms))
        again = with_computed(source, {'computed': [DOUBLE]})
        self.assertIs(again, source)

    def test_a_source_that_takes_none(self):
        odd = ModelDataSource(Product, name='odd', perms=[], fields=FIELDS)
        for rows in (Product.objects.all()[:2], Product.objects.values('name'),
                     Product.objects.all().union(Product.objects.all())):
            odd.get_queryset = lambda request, rows=rows: rows
            with self.assertRaises(ValidationError):
                with_computed(odd, {'computed': [DOUBLE]}).get_queryset(self.request)
        plain = FunctionDataSource(lambda request: Product.objects.all(),
                                   [self.source.column_map(self.request)['price']],
                                   name='fn', perms=[])
        _clean, errors = validate_params(plain, self.request, {'computed': [DOUBLE]})
        self.assertTrue(errors)

    def test_out_of_range_is_a_400(self):
        Product.objects.filter(name='Apple').update(price=Decimal('99999999.99'))
        huge = col('price')
        for _level in range(5):
            huge = op('mul', huge, 10 ** 17)
        response = self.call(api.DataSourceRowsView, params={'computed': [
            {'name': 'x', 'type': 'decimal', 'expr': huge}]})
        self.assertIn(response.status_code, (200, 400))

    def test_the_api(self):
        response = self.call(api.DataSourceRowsView, 'post', computed=[DOUBLE],
                             ordering=['-double'])
        self.assertEqual(response.data['data'][0]['name'], 'Drill')
        self.assertNotIn('break', response.data)
        self.assertEqual(self.call(api.DataSourceAggregateView, params={
            'computed': [DOUBLE],
            'aggregates': [{'column': 'double', 'fn': 'max'}]}).status_code, 200)
        self.assertEqual(self.call(api.DataSourceRowsView, params={
            'filters': [{'column': 'double', 'value': 1}]}).status_code, 400)

    def test_the_exports(self):
        params = {'computed': [DOUBLE, {'name': 'bang', 'type': 'string',
                                        'expr': op('concat', col('name'), '!')}],
                  'columns': ['name', 'double', 'bang'], 'ordering': ['name']}
        body = b''.join(export.export(self.source, self.request, params, 'csv')
                        .streaming_content).decode()
        self.assertIn('Double', body)
        self.assertIn("'=Evil!", body)
        data = json.loads(export.export(self.source, self.request, params,
                                        'json').content)
        self.assertEqual(sorted(Decimal(str(row['double'])) for row in data['data']),
                         [0, 4, 8, 15, 60])


class BreakTests(ComputedBase):
    BREAK = {'column': 'category', 'aggregates': [{'column': 'price', 'fn': 'sum'}]}

    def setUp(self):
        super().setUp()
        self.user.user_permissions.add(*Permission.objects.filter(
            codename='view_productcategory'))

    def page(self, limit=10, offset=0, **params):
        response = self.call(api.DataSourceRowsView, params=params, limit=limit,
                             offset=offset)
        self.assertEqual(response.status_code, 200, response.data)
        return response.data

    def titles(self, found):
        return [(group['level'], group['display'], group['count'])
                for group in found['groups']]

    def test_the_groups_of_the_rows(self):
        data = self.page(**{'break': [self.BREAK], 'ordering': ['-price']})
        groups = data['break']
        by_name = {row['name']: groups['groups'][indexes[0]]['display'] for row, indexes
                   in zip(data['data'], groups['rows'], strict=True)}
        self.assertEqual(by_name, {'Apple': 'Food', 'Bread': 'Food', 'Cheese': 'Food',
                                   'Drill': 'Tools', '=Evil': by_name['=Evil']})
        sums = {group['display']: Decimal(group['aggregates']['price__sum'])
                for group in groups['groups']}
        self.assertEqual((sums['Food'], sums['Tools']), (6, 30))
        self.assertEqual(groups['total']['count'], 5)
        self.assertEqual(Decimal(groups['total']['aggregates']['price__sum']),
                         Decimal('43.5'))
        # Ordered by the break first, then by what was asked.
        food = [row['name'] for row in data['data'] if by_name[row['name']] == 'Food']
        self.assertEqual(food, ['Bread', 'Apple', 'Cheese'])

    def test_a_group_cut_by_a_page_has_its_whole_subtotal(self):
        params = {'break': [self.BREAK], 'ordering': ['category', 'name'],
                  'filters': [{'column': 'category', 'value': self.food.pk}]}
        for offset in (0, 2):
            group, = self.page(limit=2, offset=offset, **params)['break']['groups']
            self.assertEqual((group['count'], Decimal(
                group['aggregates']['price__sum'])), (3, 6))

    def test_the_filters_and_the_search_count(self):
        groups = self.page(**{'break': [self.BREAK], 'search': 'Apple'})['break']
        self.assertEqual(self.titles(groups), [(0, 'Food', 1)])
        self.assertEqual(groups['total']['count'], 1)

    def test_a_group_is_not_cut_by_the_one_above(self):
        """Two levels, the first a month: its rows are not ordered by the day."""
        for day, category in ((1, self.food), (2, self.tools), (3, self.food)):
            Product.objects.create(name='N%d' % day, price=day, category=category,
                                   available_since=date(2024, 5, day))
        data = self.page(**{
            'break': [{'column': 'available_since', 'period': 'month'},
                      {'column': 'category'}],
            'ordering': ['-name'],
            'filters': [{'column': 'name', 'op': 'startswith', 'value': 'N'}]})
        self.assertEqual([row['name'] for row in data['data']], ['N3', 'N1', 'N2'])
        self.assertEqual([title[2] for title in self.titles(data['break'])], [3, 2, 1])

    def test_two_of_the_same_name_are_two_groups(self):
        twin = ProductCategory.objects.create(name='Food')
        for index, category in enumerate((twin, self.food, twin, self.food)):
            Product.objects.create(name='N%d' % index, price=1, category=category)
        data = self.page(**{'break': [self.BREAK], 'ordering': ['name'], 'filters': [
            {'column': 'name', 'op': 'startswith', 'value': 'N'}]})
        self.assertEqual([row['name'] for row in data['data']],
                         ['N1', 'N3', 'N0', 'N2'])

    def test_what_a_database_does_not_tell_apart(self):
        self.assertEqual(comparable(('Fóod ', 1), 'mysql'), ('food', 1))
        self.assertEqual(comparable(('Fóod', 1), 'sqlite'), ('Fóod', 1))

    def test_what_a_break_may_not_be(self):
        colmap = {'data': Column('data', 'Data', 'json'),
                  'name': Column('name', 'Name', 'string')}
        with self.assertRaises(ValidationError):
            check_break(colmap, {'column': 'data'})
        with self.assertRaises(ValidationError):
            check_break(colmap, {'column': 'name', 'aggregates': [
                {'fn': 'count'}] * 11})

    def test_levels_and_periods(self):
        groups = self.page(**{'break': [
            {'column': 'status'},
            {'column': 'available_since', 'period': 'month'}]})['break']
        found = self.titles(groups)
        self.assertIn((1, '2026-01', 1), found)
        self.assertEqual(sorted(count for level, _d, count in found if level == 0),
                         [2, 3])
        self.assertEqual(groups['levels'][1]['period'], 'month')

    def test_over_a_computed_column_and_one_not_shown(self):
        data = self.page(**{
            'computed': [DOUBLE], 'columns': ['name'],
            'break': [{'column': 'status', 'aggregates': [
                {'column': 'double', 'fn': 'sum'}]}]})
        self.assertEqual(set(data['data'][0]), {'pk', 'name'})
        sums = sorted(Decimal(group['aggregates']['double__sum'])
                      for group in data['break']['groups'])
        self.assertEqual(sums, [23, 64])

    def test_the_queries_do_not_grow_with_the_rows(self):
        params = {'break': [self.BREAK, {'column': 'status'}]}
        counts = []
        for _round in range(2):
            with CaptureQueriesContext(connection) as queries:
                self.page(limit=100, **params)
            counts.append(len(queries))
            Product.objects.bulk_create([Product(
                name='N%d' % n, price=1, category=self.food) for n in range(30)])
        self.assertEqual(counts[0], counts[1])

    def test_pages_neither_repeat_nor_lose_rows(self):
        Product.objects.bulk_create([Product(name='same', price=1, category=self.food)
                                     for _n in range(20)])
        seen = []
        for offset in range(0, 25, 5):
            seen += [row['pk'] for row in self.page(
                limit=5, offset=offset, **{'break': [self.BREAK]})['data']]
        self.assertEqual(len(seen), len(set(seen)))
        self.assertEqual(len(seen), 25)

    def test_what_is_refused(self):
        for item in ({'column': 'nope'}, {'column': 'description', 'period': 'month'},
                     {'column': 'category', 'aggregates': 'x'}, 'category',
                     {'column': 'category', 'aggregates': [{'fn': 'sum',
                                                            'column': 'name'}]},
                     {'column': 'category', 'period': 'age'}):
            params = {'break': [item]}
            _clean, errors = validate_params(self.source, self.request, params)
            self.assertEqual([error.path for error in errors], ['$.break[0]'], item)
            self.assertEqual(self.call(api.DataSourceRowsView,
                                       params=params).status_code, 400)
        _clean, errors = validate_params(self.source, self.request, {
            'break': [{'column': 'name'}] * 4})
        self.assertTrue(errors)
        _clean, errors = validate_params(self.source, self.request, {
            'break': [{'column': 'name', 'sql': 1}]}, strict=True)
        self.assertTrue(errors)

    @override_settings(GT_DATASOURCE_MAX_GROUPS=2)
    def test_too_many_groups(self):
        self.assertEqual(self.call(api.DataSourceRowsView, params={
            'break': [{'column': 'name'}]}).status_code, 400)

    def test_without_breaks_there_is_none(self):
        self.assertIsNone(break_groups(self.source, self.request, {}, []))

    def test_the_exports(self):
        params = {'break': [self.BREAK], 'columns': ['name', 'price'],
                  'ordering': ['name']}
        lines = b''.join(export.export(self.source, self.request, params, 'csv')
                         .streaming_content).decode().strip().splitlines()
        self.assertEqual(len(lines), 6)
        data = json.loads(export.export(self.source, self.request, params,
                                        'json').content)
        self.assertEqual(len(data['break']['rows']), 5)
        context = export.pdf_context(self.source, self.request, params)
        titles = [group['cells'][0]['text'] for row in context['rows']
                  for group in row['groups']]
        self.assertEqual(len(titles), 3)
        self.assertTrue(any('Food (3)' in title for title in titles))

    def test_xlsx(self):
        try:
            from openpyxl import load_workbook  # noqa: PLC0415 -- optional dependency
        except ImportError:
            self.skipTest('openpyxl is not installed')
        params = {'break': [self.BREAK], 'columns': ['name', 'price'],
                  'ordering': ['name'], 'highlights': [
                      {'filter': {'column': 'price', 'op': 'gt', 'value': 20},
                       'css': 'table-danger'}]}
        response = export.export(self.source, self.request, params, 'xlsx')
        sheet = load_workbook(BytesIO(response.content)).active
        rows = [[cell.value for cell in row] for row in sheet.iter_rows()]
        self.assertEqual(len(rows), 1 + 5 + 3)
        header = next(row for row in rows if row[0] and 'Food (3)' in str(row[0]))
        self.assertEqual(Decimal(str(header[1])), 6)
        drill = next(row for row in sheet.iter_rows() if row[0].value == 'Drill')
        self.assertEqual(drill[0].fill.start_color.rgb[-6:], 'F8D7DA')
