"""The same rule through every channel: a hidden column, a role taken away, the sums
of the same rows, and the pages as they are deployed."""

import json
from decimal import Decimal
from unittest import mock

from django.contrib.auth.models import Permission, User
from django.test import Client, TestCase, override_settings
from django.urls import reverse, set_script_prefix

from demoapp.models import Product, ProductCategory
from djgentelella.datasources.base import (
    DataSourceUnavailable,
    ModelDataSource,
    register_datasource,
    unregister_datasource,
)
from djgentelella.designs import engine, factories, publishing
from djgentelella.tests.Designs_Test import design, node
from djgentelella.tests.DesignsData_Test import product_form, table

from .base import endpoint

HIDDEN = {'column_conditions': {'price': {'perm': 'demoapp.nobody_has_it'}}}
SOURCE = 'scenarios.products'
PERMS = ['view', 'add', 'change', 'delete']
#: Prices no other column has, whose order is not the one of the names.
PRICES = {'Alfa': '770.31', 'Beta': '110.31', 'Gamma': '440.31'}


@override_settings(ALLOWED_HOSTS=['*'], LANGUAGE_CODE='en', PASSWORD_HASHERS=[
    'django.contrib.auth.hashers.MD5PasswordHasher'])
class ChannelCase(TestCase):
    def setUp(self):
        engine.clear_cache()
        factories.clear_cache()
        self.user = User.objects.create_user('channel', '', 'x')
        self.user.user_permissions.set(Permission.objects.filter(
            codename__in=['%s_product' % name for name in PERMS]
            + ['view_productcategory']))
        self.client.force_login(self.user)
        category = ProductCategory.objects.create(name='C')
        for name, price in PRICES.items():
            Product.objects.create(name=name, price=Decimal(price), status='active',
                                   category=category)
        register_datasource(ModelDataSource(
            Product, name=SOURCE, perms=['demoapp.view_product'],
            fields=['name', 'price', 'status', 'category']))
        self.addCleanup(unregister_datasource, SOURCE)

    def publish(self, *nodes, path='channels', forms=None):
        page, errors = publishing.publish(design(*nodes, forms=forms or {}), path=path)
        self.assertEqual([str(error) for error in errors], [])
        return page


class HiddenColumnTests(ChannelCase):
    def pages(self):
        yield self.publish(table('t', export_formats=['json', 'csv'], **HIDDEN),
                           forms=product_form(), path='c1'), 't'
        yield self.publish(node('interactive_grid', 'g', {
            'model': 'demoapp.Product', 'columns': ['name', 'price', 'status'],
            **HIDDEN}), path='c2'), 'g'
        yield self.publish(node('cards', 'c', {
            'model': 'demoapp.Product', 'title_field': 'name',
            'fields': ['price', 'status'], 'ordering': ['name'], **HIDDEN}),
            path='c3'), 'c'
        yield self.publish(node('object_management', 'l', {
            'datasource': SOURCE, 'list_fields': ['name', 'price', 'status'],
            **HIDDEN}), path='c4'), 'l'

    #: What would tell the values, or their order, apart.
    PROBES = [{'ordering': 'price'}, {'ordering': '-price'}, {'price': '770.31'},
              {'price__gt': '400'}, {'search': '770'},
              {'gtfilters': json.dumps([{'column': 'price', 'op': 'gt',
                                         'value': '400'}])},
              {'params': json.dumps({'ordering': ['price']})},
              {'params': json.dumps({'filters': [{'column': 'price', 'op': 'gt',
                                                  'value': '400'}]})},
              {'params': json.dumps({'search': '770'})},
              {'params': json.dumps({'computed': [{
                  'name': 'x', 'label': 'x', 'type': 'decimal',
                  'expr': {'op': 'add', 'args': [{'column': 'price'}, 1]}}]})},
              {'params': json.dumps({'break': [{'column': 'price'}]})}]

    def test_no_channel_tells_it(self):
        for page, name in self.pages():
            url = endpoint(page, name)
            for rest in ('', 'export/'):
                if rest and name != 't':
                    continue
                base = {'fmt': 'json'} if rest else {}
                plain = self.client.get(url + rest, base).content.decode()
                self.assertIn('Alfa', plain, name)
                names = [item for item in PRICES if item in plain]
                order = sorted(names, key=plain.index)
                for probe in [{}, *self.PROBES]:
                    with self.subTest(node=name, rest=rest, probe=probe):
                        response = self.client.get(url + rest, {**base, **probe})
                        self.assertLess(response.status_code, 500)
                        text = response.content.decode()
                        for price in PRICES.values():
                            self.assertNotIn(price, text)
                        if response.status_code == 200 and 'Alfa' in text:
                            found = [item for item in PRICES if item in text]
                            self.assertEqual(sorted(found, key=text.index), order)
                        elif response.status_code == 200:
                            # None is as good as an answer only for a search, which
                            # looks in what is seen.
                            self.assertIn('search', json.dumps(probe))

    def test_the_page_does_not_either(self):
        for page, _name in self.pages():
            body = self.client.get(reverse('gt-design-page', args=[page.path]))
            self.assertEqual(body.status_code, 200)
            self.assertNotIn('770.31', body.content.decode())
            self.assertNotIn('&quot;price&quot;', body.content.decode())


class RetiredRoleTests(ChannelCase):
    def test_the_next_request_sees_nothing(self):
        pages = [
            (self.publish(table('t', export_formats=['json']), forms=product_form(),
                          path='r1'), 't', ['', 'export/?fmt=json']),
            (self.publish(node('interactive_grid', 'g', {
                'model': 'demoapp.Product', 'columns': ['name'],
                'actions': ['update']}), path='r2'),
             'g', ['']),
            (self.publish(node('cards', 'c', {
                'model': 'demoapp.Product', 'title_field': 'name'}), path='r3'),
             'c', ['']),
            (self.publish(node('stat', 's', {
                'model': 'demoapp.Product', 'aggregate': 'count'}), path='r4'),
             's', [''])]
        urls = [endpoint(page, name) + rest
                for page, name, rests in pages for rest in rests]
        urls.append(reverse('gtdatasource-rows', args=[SOURCE]))
        urls.append(reverse('gtdatasource-export', args=[SOURCE]) + '?fmt=json')
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 200, url)
        self.user.user_permissions.clear()  # with the session open
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 403, url)
        for page, _name, _rests in pages:
            response = self.client.get(reverse('gt-design-page', args=[page.path]))
            self.assertNotContains(response, 'Alfa', status_code=response.status_code)
        self.user.is_active = False
        self.user.save()
        for url in urls:
            self.assertIn(self.client.get(url).status_code, (302, 401, 403), url)


class CoherenceTests(ChannelCase):
    def test_the_same_rows_add_up_to_the_same(self):
        page = self.publish(
            node('stat', 's', {'datasource': SOURCE, 'aggregate': 'sum',
                               'value_field': 'price'}),
            node('metrics', 'm', {'datasource': SOURCE, 'metrics': [
                {'label': 'Total', 'fn': 'sum', 'column': 'price'}]}),
            node('chart', 'h', {'datasource': SOURCE, 'chart': 'bar',
                                'group_by': 'status', 'aggregate': 'sum',
                                'value_field': 'price'}), path='sums')
        total = sum(Decimal(price) for price in PRICES.values())
        found = {
            'stat': self.client.get(endpoint(page, 's')).json()['value'],
            'metrics': self.client.get(endpoint(page, 'm')).json()['metrics'][0][
                'value'],
            'chart': sum(self.client.get(endpoint(page, 'h')).json()['data'][
                'datasets'][0]['data']),
        }
        for name, view, params in (
                ('rows', 'rows', {}), ('export', 'export', {'fmt': 'json'})):
            data = self.client.get(reverse('gtdatasource-' + view, args=[SOURCE]),
                                   {**params, 'limit': 100}).json()['data']
            found[name] = sum(Decimal(str(row['price'])) for row in data)
        text = b''.join(self.client.get(
            reverse('gtdatasource-export', args=[SOURCE]), {'fmt': 'csv'}
        ).streaming_content).decode()
        self.assertEqual(text.count('.31'), len(PRICES))
        aggregate = self.client.get(reverse('gtdatasource-aggregate', args=[SOURCE]), {
            'params': json.dumps({'aggregates': [{'column': 'price', 'fn': 'sum'}]})})
        found['aggregate'] = aggregate.json()[0]['price__sum']
        for name, value in found.items():
            self.assertAlmostEqual(float(value), float(total), 2, name)


class DependencyTests(ChannelCase):
    def test_a_source_that_is_down_leaves_the_page(self):
        page = self.publish(
            node('stat', 's', {'datasource': SOURCE, 'aggregate': 'count'}),
            node('heading', 'h', {'title': 'Still here'}), path='down')
        url = reverse('gt-design-page', args=[page.path])
        self.assertContains(self.client.get(url), 'Still here')
        with mock.patch.object(ModelDataSource, 'get_queryset',
                               side_effect=DataSourceUnavailable('down')):
            response = self.client.get(url)
        self.assertContains(response, 'Still here')

    def test_a_cache_that_is_down_is_not_a_leak(self):
        page = self.publish(table('t'), forms=product_form(), path='cache')
        self.user.user_permissions.clear()
        with override_settings(CACHES={'default': {
                'BACKEND': 'django.core.cache.backends.dummy.DummyCache'}}):
            self.assertEqual(self.client.get(endpoint(page, 't')).status_code, 403)


class DeploymentTests(ChannelCase):
    def test_under_a_script_prefix(self):
        page = self.publish(table('t', export_formats=['csv']),
                            node('stat', 's', {'model': 'demoapp.Product',
                                               'aggregate': 'count'}),
                            forms=product_form(), path='prefixed')
        self.addCleanup(set_script_prefix, '/')
        client = Client(SCRIPT_NAME='/app')
        client.force_login(self.user)
        set_script_prefix('/app/')  # what the WSGI handler does
        response = client.get('/designs/prefixed')
        self.assertEqual(response.status_code, 200)
        body = response.content.decode()
        self.assertIn('/app/gtapis/designs/%d/t/' % page.pk, body)
        self.assertNotIn('"/gtapis/', body)
        self.assertNotIn('"/designs/', body)

    def test_the_errors_of_production(self):
        page = self.publish(table('t'), forms=product_form(), path='prod')
        with override_settings(DEBUG=False):
            for url in (endpoint(page, 'nope'), '/designs/nope',
                        reverse('gtdatasource-rows', args=['nope'])):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 404, url)
                self.assertNotIn('Traceback', response.content.decode())
