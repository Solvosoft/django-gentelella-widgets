"""``computed`` and ``break`` in the nodes of a design."""

import json
from decimal import Decimal
from unittest import mock

from django.contrib.auth.models import Permission
from django.core.exceptions import ValidationError
from django.test import RequestFactory
from django.urls import reverse

from demoapp.models import Product
from djgentelella.datasources.base import (
    ModelDataSource,
    register_datasource,
    unregister_datasource,
)
from djgentelella.designs import computed, engine
from djgentelella.designs.builds import ChartBuild, StatBuild
from djgentelella.designs.data_components import stat_page_context, table_page_context
from djgentelella.designs.regions import CardsBuild
from djgentelella.tests.Computed_Test import DOUBLE, col, op
from djgentelella.tests.Designs_Test import design, node
from djgentelella.tests.DesignsData_Test import DataDesignTestCase, grant

SOURCE = 'tests.computed.designs'
BREAK = [{'column': 'category', 'aggregates': [{'column': 'double', 'fn': 'sum'},
                                               {'fn': 'count'}]}]
#: Who sees the price.
PRICE = {'perm': 'demoapp.change_product'}


class ComputedDesignTests(DataDesignTestCase):
    def setUp(self):
        super().setUp()
        register_datasource(ModelDataSource(
            Product, name=SOURCE, perms=[],
            fields=['id', 'name', 'price', 'status', 'category']))
        self.addCleanup(unregister_datasource, SOURCE)
        self.user = grant(self.user, 'demoapp.view_product')
        self.client.force_login(self.user)

    def cards(self, **props):
        return design(node('cards', 'list', {
            'datasource': SOURCE, 'title_field': 'name', 'fields': ['double'],
            'computed': [DOUBLE], 'ordering': ['name'], **props}))

    def table(self, **props):
        return design(node('object_management', 'list', {
            'datasource': SOURCE, 'list_fields': ['name', 'double'],
            'computed': [DOUBLE], 'ordering': ['name'], **props}))

    def get(self, page, **params):
        return self.client.get(self.api(page, 'list'), params)

    def see_prices(self):
        self.user.user_permissions.add(Permission.objects.get(
            codename='change_product'))

    def test_what_publishing_refuses(self):
        for build in (self.cards, self.table):
            for change, where in (
                    ({'computed': [{**DOUBLE, 'expr': col('nope')}]}, 'computed[0]'),
                    ({'computed': [{**DOUBLE, 'name': 'price'}]}, 'computed[0]'),
                    ({'break': [{'column': 'nope'}]}, 'break[0]'),
                    ({'break': [{'column': 'category', 'x': 1}]}, 'break[0]')):
                errors = self.errors(build(**change))
                self.assertTrue(any(where in error for error in errors),
                                (change, errors))
            self.assertEqual(self.errors(build(**{'break': BREAK})), [])
        errors = self.errors(self.table(search_fields=['double']))
        self.assertTrue(errors)
        for kind in ('calendar', 'map', 'tree', 'metrics'):
            errors = self.errors(design(node(kind, 'x', {
                'datasource': SOURCE, 'break': BREAK})))
            self.assertTrue(any('break' in error for error in errors), kind)
        errors = self.errors(design(node('chart', 'x', {
            'model': 'demoapp.Product', 'group_by': 'status', 'computed': [DOUBLE]})))
        self.assertTrue(any('computed' in error for error in errors), errors)

    def test_cards(self):
        page = self.publish(self.cards(**{'break': BREAK}))
        data = self.get(page).json()
        values = {card['title']: card['fields'][0]['value'] for card in data['data']}
        self.assertEqual(Decimal(values['Bread'].replace(',', '.')), 8)
        opened = [card['title'] for card in data['data'] if card['groups']]
        self.assertEqual(opened, ['Apple', 'Hammer'])
        self.assertIn('Food (2)', data['data'][0]['groups'][0]['title'])
        self.assertEqual(len(data['data'][0]['groups'][0]['totals']), 2)

    def test_a_list(self):
        page = self.publish(self.table(**{'break': BREAK}))
        data = self.get(page, limit=1).json()
        self.assertEqual(Decimal(str(data['data'][0]['double'])), 4)
        group, = data['break']['groups']
        self.assertEqual((group['display'], group['count']), ('Food', 2))
        self.assertEqual(Decimal(str(group['aggregates']['double__sum'])), 12)
        # The search counts in the subtotals.
        group, = self.get(page, search='Apple').json()['break']['groups']
        self.assertEqual(group['count'], 1)
        response = self.get(page, ordering='-double')
        names = [row['name'] for row in response.json()['data']]
        self.assertEqual(names, ['Bread', 'Apple', 'Hammer'])
        html = self.client.get(reverse('gt-design-page', args=[page.path]))
        self.assertContains(html, 'Double')

    def test_without_them_nothing_is_added(self):
        page = self.publish(self.table(computed=[], list_fields=['name']))
        self.assertNotIn('break', self.get(page).json())
        page = self.publish(self.cards(computed=[], fields=[]), path='b')
        card = self.get(page).json()['data'][0]
        self.assertNotIn('groups', card)

    def test_a_hidden_column_hides_what_is_computed_with_it(self):
        conditions = {'fields': ['price', 'double'],
                      'column_conditions': {'price': PRICE}}
        page = self.publish(self.cards(**conditions, **{'break': BREAK}))
        response = self.get(page)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()['data'][0]['fields'], [])
        group = response.json()['break']['groups'][0]
        self.assertEqual(set(group['aggregates']), {'count'})
        for params in ({'filters': [{'column': 'double', 'op': 'gt', 'value': 1}]},
                       {'ordering': ['double']}):
            self.assertEqual(self.get(page, params=json.dumps(params)).status_code,
                             400)
        self.see_prices()
        fields = self.get(page).json()['data'][0]['fields']
        self.assertEqual(len(fields), 2)

    def test_the_same_in_a_list(self):
        page = self.publish(self.table(
            list_fields=['name', 'price', 'double'],
            column_conditions={'price': PRICE}, **{'break': [
                {'column': 'double'}, {'column': 'category', 'aggregates': [
                    {'column': 'price', 'fn': 'sum'}]}]}))
        data = self.get(page).json()
        self.assertEqual(set(data['data'][0]) & {'price', 'double'}, set())
        self.assertEqual([level['column'] for level in data['break']['levels']],
                         ['category'])
        self.assertEqual(data['break']['groups'][0]['aggregates'], {})
        html = self.client.get(reverse('gt-design-page', args=[page.path]))
        self.assertNotContains(html, 'Double')
        self.see_prices()
        self.assertIn('double', self.get(page).json()['data'][0])

    def test_the_client_defines_none(self):
        page = self.publish(self.cards())
        for key in ('computed', 'break'):
            params = '{"%s": [{"column": "status"}]}' % key
            self.assertEqual(self.get(page, params=params).status_code, 400)

    def test_a_source_that_changed_is_a_400(self):
        for build in (self.cards, self.table):
            page = self.publish(build(), path=build.__name__)
            self.assertEqual(self.get(page).status_code, 200)
            with mock.patch.object(computed, 'with_computed',
                                   side_effect=ValidationError('no')):
                self.assertEqual(self.get(page).status_code, 400)

    def test_a_stat_and_a_chart(self):
        request = RequestFactory().get('/')
        request.user = self.user
        build = StatBuild('s', 'stat', datasource=SOURCE, aggregate='sum',
                          value_field='double', computed=[DOUBLE],
                          perms=['demoapp.view_product'])
        self.assertEqual(stat_page_context(build, request)['stat']['value'], 72)
        page = self.publish(design(node('chart', 'list', {
            'datasource': SOURCE, 'group_by': 'status', 'aggregate': 'sum',
            'value_field': 'double', 'computed': [DOUBLE],
            'perms': ['demoapp.view_product']})))
        self.assertEqual(self.get(page).status_code, 200)
        self.assertTrue(ChartBuild('c', 'chart').computed == [])

    def test_the_context_of_a_list_without_a_page(self):
        page = self.publish(self.table())
        build = self.build_of(page)
        request = RequestFactory().get('/')
        request.user = self.user
        config = table_page_context(build, request, '/x/')['config']
        self.assertIn('Double', str(config))

    def build_of(self, page):
        return engine.resolve_page(page)[0].nodes['list'].build

    def test_the_fields_of_the_builds(self):
        build = CardsBuild('c', 'cards', computed=[DOUBLE], break_by=BREAK)
        self.assertEqual((build.computed, build.break_by), ([DOUBLE], BREAK))
        self.assertEqual(computed.omitted_columns(build, {'name': 1}), {'double'})
        self.assertEqual(computed.omitted_columns(build, {'price': 1}), set())
        nested = CardsBuild('c', 'cards', computed=[{**DOUBLE, 'expr': op(
            'add', 1, op('mul', col('a'), col('b')))}])
        self.assertEqual(computed.omitted_columns(nested, {'a': 1}), {'double'})
