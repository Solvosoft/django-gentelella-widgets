"""The widgets of 0.9.0: quantity and unit, dependent autocompletes, the errors a grid
starts with, the file viewer and the history of an object."""

import json
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

from django import forms
from django.contrib.admin.models import CHANGE
from django.contrib.auth.models import AnonymousUser, User
from django.contrib.contenttypes.models import ContentType
from django.contrib.sites.models import Site
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.base import ContentFile
from django.http import Http404, HttpResponse
from django.template import Context, Template
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from rest_framework.exceptions import PermissionDenied as DRFDenied

from demoapp.models import Department, Product, ProductCategory
from djgentelella.datasources.base import Column
from djgentelella.designs import factories
from djgentelella.designs.exposure import expose
from djgentelella.designs.grid import GridMixin
from djgentelella.feedback.conf import ANSWER_PERMISSION, REVIEW_PERMISSION
from djgentelella.feedback.views import own_q, reviewer_queryset
from djgentelella.fields.extras import Quantity, QuantityUnitField
from djgentelella.flows.base import Flow
from djgentelella.flows.models import FlowInstance, Task
from djgentelella.flows.views import visible_tasks
from djgentelella.forms.forms import GTForm
from djgentelella.history.api import HistoryViewSet
from djgentelella.history.sources import ObjectHistorySource
from djgentelella.history.utils import add_log
from djgentelella.locking import object_version
from djgentelella.models import Feedback, MenuItem
from djgentelella.parents import find_parent
from djgentelella.permission_management import views as permission_views
from djgentelella.scoped import global_row_denied, has_global_perm, using_scope
from djgentelella.tests import Scoped_Test
from djgentelella.tests.Designs_Test import design, node
from djgentelella.tests.DesignsData_Test import (
    ALL_PRODUCT_PERMS,
    DataDesignTestCase,
    grant,
    product_form,
    table,
)
from djgentelella.tests.InteractiveGrid_Test import GridTestCase
from djgentelella.tests.Scoped_Test import ScopedBase
from djgentelella.theme import views as theme_views
from djgentelella.translations import transfer, views
from djgentelella.trash.api import TrashViewSet
from djgentelella.views.select2autocomplete import BaseSelect2View, lookup_queryset
from djgentelella.widgets.selects import AutocompleteSelect

__all__ = ['QuantityTests', 'DependsTests', 'GridErrorsTests', 'DesignExportTests',
           'FileViewerTests',
           'ObjectHistoryTests',
           'GlobalRowsTests', 'GlobalRowsOfDesignsTests']

CHANGE_CATEGORY = 'demoapp.change_productcategory'
VIEW_LOG, VIEW_PRODUCT = 'admin.view_logentry', 'demoapp.view_product'
UNITS = [('g', 'grams'), ('kg', 'kilos'), ('boom', 'boom'), ('odd', 'odd')]


def to_grams(amount, unit):
    if unit == 'odd':
        raise ValidationError('not this one')
    return amount * {'g': 1, 'kg': 1000}[unit]


class QuantityForm(GTForm):
    weight = QuantityUnitField(units=lambda: UNITS, min_value=1, max_value=5000,
                               decimal_places=2, to_base=to_grams)
    other = QuantityUnitField(units=[('m', 'metres')], required=False, max_value=10)


class QuantityTests(SimpleTestCase):
    def form(self, amount='2', unit='kg', **more):
        return QuantityForm({'weight_0': amount, 'weight_1': unit, 'other_0': '',
                             'other_1': 'm', **more})

    def test_a_value(self):
        form = self.form()
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data, {
            'weight': Quantity(Decimal(2), 'kg', Decimal(2000)), 'other': None})

    def test_what_is_wrong(self):
        for amount, unit, code in (
                ('', '', 'required'), ('', 'kg', 'half'), ('2', '', 'half'),
                ('2', 'x', 'invalid_choice'), ('6', 'kg', 'max_value'),
                ('0.5', 'g', 'min_value'), ('2', 'boom', 'convert'),
                ('NaN', 'kg', 'invalid'), ('1.234', 'g', 'max_decimal_places'),
                ('2', 'odd', None)):
            form = self.form(amount, unit)
            with self.subTest(amount=amount, unit=unit):
                if code == 'convert':
                    with self.assertLogs('djgentelella.fields.extras', 'ERROR'):
                        form.is_valid()
                self.assertEqual(form.errors.as_data()['weight'][0].code, code)

    def test_the_limits_without_a_conversion(self):
        form = self.form(other_0='11')
        self.assertIn('other', form.errors)
        self.assertEqual(self.form(other_0='10').fields['other'].clean(['10', 'm']),
                         Quantity(Decimal(10), 'm', None))

    def test_the_html(self):
        for initial in ((2, 'kg'), {'amount': 2, 'unit': 'kg'},
                        Quantity(2, 'kg', 2000)):
            html = str(QuantityForm(initial={'weight': initial})['weight'])
            self.assertIn('value="2"', html)
            self.assertRegex(html, r'value="kg"\s+selected')
            self.assertIn('step="0.01"', html)
            self.assertNotIn('required', html.replace('is-required', ''))
        self.assertNotIn('---------', str(QuantityForm()['other']))

    def test_units_are_read_by_each_form(self):
        UNITS.append(('lb', 'pounds'))
        try:
            self.assertIn('pounds', str(QuantityForm()['weight']))
        finally:
            UNITS.pop()
        self.assertNotIn('pounds', str(QuantityForm()['weight']))

    def test_the_units_of_a_form(self):
        form = self.form('2', '7')
        field = form.fields['weight']
        field.units, field.to_base = [(7, 'box'), (8, 'bag')], None
        field.max_value = 3
        self.assertIn('box', str(form['weight']))
        self.assertEqual(form.fields['weight'].clean(['2', '7']), Quantity(2, 7, None))
        for wrong in (['2', 'kg'], ['4', '7']):
            with self.assertRaises(ValidationError):
                field.clean(wrong)
        field.to_base = lambda amount, unit: None
        with self.assertRaises(ValidationError):
            field.clean(['2', '7'])
        self.assertIn('grams', str(QuantityForm()['weight']))

    def test_changed(self):
        field = QuantityForm().fields['weight']
        self.assertFalse(field.has_changed(None, ['', 'kg']))
        self.assertFalse(field.has_changed((Decimal('2.00'), 'kg'), ['2', 'kg']))
        self.assertTrue(field.has_changed((2, 'kg'), ['2', 'g']))


class ProductLookup(BaseSelect2View):
    model = Product
    fields = ['name']
    depends_fields = {'category': 'category', 'state': 'status'}


class DependsTests(TestCase):
    def setUp(self):
        self.food = ProductCategory.objects.create(name='Food')
        self.tools = ProductCategory.objects.create(name='Tools')
        for name, category, status in (('Bread', self.food, 'active'),
                                       ('Apple', self.food, 'draft'),
                                       ('Saw', self.tools, 'active')):
            Product.objects.create(name=name, price=1, category=category,
                                   status=status)

    def names(self, **data):
        request = RequestFactory().get('/', {'term': 'ignored'})
        request.user = AnonymousUser()
        return sorted(row.name for row in lookup_queryset(
            ProductLookup, request, data))

    def test_the_rows(self):
        self.assertEqual(self.names(category=self.food, state='active'), ['Bread'])
        self.assertEqual(self.names(category=[self.food, self.tools],
                                    state='active'), ['Bread', 'Saw'])

    def test_none_without_a_value_or_with_a_wrong_one(self):
        for data in ({}, {'category': self.food}, {'category': None, 'state': 'active'},
                     {'category': 'x', 'state': 'active'},
                     {'category': '9' * 30, 'state': 'active'},
                     {'category': '9' * 5000, 'state': 'active'},
                     {'category': '5-', 'state': 'active'},
                     {'category': '--5', 'state': 'active'}):
            self.assertEqual(self.names(**data), [], data)

    def test_the_endpoint(self):
        view = ProductLookup.as_view({'get': 'list'})
        response = view(RequestFactory().get('/', {
            'category': self.food.pk, 'state': 'active'}))
        self.assertEqual([row['text'] for row in response.data['results']], ['Bread'])
        for query in ({}, {'category': 'x', 'state': 'active'}):
            response = view(RequestFactory().get('/', query))
            self.assertEqual(response.data['results'], [])

    def test_the_widget(self):
        class ProductForm(forms.Form):
            product = forms.ModelChoiceField(
                Product.objects.all(), widget=AutocompleteSelect(
                    'countrybasename', depends={'category': 'kind'},
                    params={'"><b>': 1}))

        html = str(ProductForm()['product'])
        self.assertIn('data-gtdepends="{&quot;category&quot;: &quot;kind&quot;}"', html)
        self.assertNotIn('"><b>', html)
        plain = AutocompleteSelect('countrybasename')
        self.assertEqual((plain.depends, plain.params), ({}, {}))

    def test_reserved_names(self):
        for wrong in ({'depends': {'term': 'x'}}, {'params': {'page': 1}}):
            with self.assertRaises(ValueError):
                AutocompleteSelect('countrybasename', **wrong)


class GridErrorsTests(GridTestCase):
    def test_the_errors_of_the_rows_of_the_page(self):
        url = self.page(column_conditions={'price': {'perm': 'demoapp.fly'}})
        seen = []

        def errors(view, objects):
            seen.extend(obj.pk for obj in objects)
            return {self.bread.pk: {'name': 'one', 'price': ['hidden'],
                                    'description': ['not a column']}, 99999: {}}

        original, GridMixin.get_initial_errors = GridMixin.get_initial_errors, errors
        try:
            response = self.client.get(url + '?limit=2')
        finally:
            GridMixin.get_initial_errors = original
        rows = {row['name']: row for row in response.json()['data']}
        self.assertEqual(rows['Bread']['_errors'], {'name': ['one']})
        self.assertNotIn('_errors', rows['Apple'])
        self.assertEqual(len(seen), 2)

    def test_none_by_default(self):
        self.assertNotIn('_errors', self.rows(self.page())['Bread'])


class DesignExportTests(DataDesignTestCase):
    def setUp(self):
        super().setUp()
        self.grant(*ALL_PRODUCT_PERMS)

    def page(self, **props):
        page = self.publish(design(table(
            export_formats=['csv', 'json', 'csv'], **props),
            forms=product_form()), path='x')
        return self.api(page, 'products')

    def test_the_rows_and_columns_of_the_table(self):
        url = self.page(column_labels={'name': 'What'})
        data = self.client.get(url + 'export/?fmt=json&search=Bre').json()
        self.assertEqual([row['name'] for row in data['data']], ['Bread'])
        self.assertIn('What', [column['label'] for column in data['columns']])
        self.assertContains(self.client.get('/designs/x'),
                            '"export_formats": ["csv", "json"]')
        self.assertEqual(self.client.get(url + 'export/?fmt=xlsx').status_code, 400)

    def test_a_hidden_column_is_not_there(self):
        url = self.page(column_conditions={'price': {'perm': 'demoapp.fly'}})
        response = self.client.get(url + 'export/?fmt=json')
        self.assertEqual(response.status_code, 200)
        body = response.content.decode()
        self.assertIn('Bread', body)
        self.assertNotIn('price', body)
        for query in ('&ordering=price', '&price=2'):
            self.assertEqual(self.client.get(url + 'export/?fmt=json' + query).content
                             .decode(), body, query)

    def test_the_permissions(self):
        url = self.page()
        self.user.user_permissions.clear()
        self.assertEqual(self.client.get(url + 'export/?fmt=csv').status_code, 403)

    def test_without_the_prop_there_is_none(self):
        page = self.publish(design(table(), forms=product_form()), path='y')
        self.assertEqual(self.client.get(self.api(page, 'products') + 'export/?fmt=csv')
                         .status_code, 404)
        errors = self.errors(design(table(export_formats=['exe']),
                                    forms=product_form()))
        self.assertTrue(errors)


class FileViewerTests(SimpleTestCase):
    def html(self, value, **more):
        return Template('{% load gtfiles %}{% file_viewer value download=download %}'
                        ).render(Context({'value': value, 'download': True, **more}))

    def test_the_kinds(self):
        for value, text in (('/m/a.pdf', 'data-pdf-url="/m/a.pdf"'),
                            ('/m/A.PDF?x=1', 'data-widget="FileViewer"'),
                            ('https://cdn.example/a.png', '<img'),
                            ('/m/a.svg', 'gt-file-viewer-link'),
                            ('/m/a.html', 'gt-file-viewer-link'),
                            ('a.docx', 'gt-file-viewer-link')):
            self.assertIn(text, self.html(value), value)
        for value in ('/m/a.svg', '/m/a.html'):
            self.assertNotIn('<img', self.html(value))

    def test_what_is_not_a_url(self):
        for value in ('javascript:alert(1)', '//evil/a.pdf', '\\\\evil\\a.pdf',
                      ' javascript:alert(1)', '\x01javascript:alert(1)',
                      'java\nscript:alert(1)', 'data:text/html,x', 'ftp://x/a.pdf',
                      '/\\evil/a.pdf', 'http://[bad/a.pdf', '', None):
            self.assertEqual(self.html(value).strip(), '', value)

    def test_the_name_is_text(self):
        self.assertNotIn('<b>', self.html('/m/%3Cb%3E.pdf'))
        self.assertNotIn('<x>', self.html('/m/"><x>.pdf'))

    def test_a_file_of_a_model(self):
        self.assertEqual(self.html(ContentFile(b'x')).strip(), '')


class ObjectHistoryTests(ScopedBase):
    def setUp(self):
        super().setUp()
        self.reader = grant(User.objects.create_user('reader'), VIEW_LOG, VIEW_PRODUCT)
        category = ProductCategory.objects.create(name='C')
        self.product, self.other = [Product.objects.create(
            name=name, price=1, category=category) for name in ('A', 'B')]
        for obj in (self.product, self.other):
            add_log(self.reader, obj, CHANGE, change_message='m', extra={'k': 'SECRET'})
        self.found = self.product
        self.source = ObjectHistorySource('tests.history', Product,
                                          lambda request: self.give())

    def give(self):
        if isinstance(self.found, Exception):
            raise self.found
        return self.found

    def rows(self, user=None):
        request = RequestFactory().get('/')
        request.user = user or self.reader
        return list(self.source.get_queryset(request))

    def test_only_those_of_the_object(self):
        self.assertEqual([row.object_id for row in self.rows()],
                         [str(self.product.pk)])
        request = RequestFactory().get('/')
        names = [column.name for column in self.source.columns(request)]
        self.assertNotIn('extra', names)
        column = next(item for item in self.source.columns(request)
                      if item.name == 'action_flag')
        self.assertIsInstance(column, Column)
        self.assertIn(CHANGE, dict(column.choices))

    def test_nothing_without_an_object_or_its_permissions(self):
        self.found = None
        self.assertEqual(self.rows(), [])
        self.found = self.reader  # of another model
        self.assertEqual(self.rows(), [])
        self.found = RuntimeError('x')
        with self.assertLogs('djgentelella.history', 'ERROR'):
            self.assertEqual(self.rows(), [])
        self.found = self.product
        for index, perm in enumerate((VIEW_LOG, VIEW_PRODUCT)):
            user = grant(User.objects.create_user('half%d' % index), perm)
            self.assertEqual(self.rows(user), [])
        self.assertEqual(self.rows(AnonymousUser()), [])
        request = RequestFactory().get('/')
        request.user = user
        self.assertFalse(self.source.may_export(request))
        request.user = self.reader
        self.assertTrue(self.source.may_export(request))

    def test_both_permissions_are_of_the_object(self):
        user = User.objects.create_user('eva')
        for perm in (VIEW_LOG, VIEW_PRODUCT):
            Scoped_Test.ROLES['eva', 'A', perm] = True
        self.assertEqual(len(self.rows(user)), 1)
        self.found = self.other
        self.assertEqual(self.rows(user), [])


class GlobalRowsTests(ScopedBase):
    """A permission of a Site is not one over the rows of every Site (E6)."""

    @override_settings(GT_SCOPE_RESOLVER=None, ALLOWED_HOSTS=['*'])
    def test_translations(self):
        site = Site.objects.create(domain='one.example', name='one')
        Site.objects.clear_cache()
        user = User.objects.create_user('eva')
        Scoped_Test.ROLES['eva', 'one', views.MENU_PERM] = True
        MenuItem.objects.create(title='global', category='main', site=None, key='g')
        MenuItem.objects.create(title='own', category='main', site=site, key='o')
        request = RequestFactory().get('/', headers={'host': 'one.example'})
        request.user, request.site = user, site

        def titles():
            with using_scope(site):
                self.assertIn('menus', views.allowed_sections(user))
                found = sorted(views._menu_items(request).values_list(
                    'title', flat=True))
                return found, views._global_sections(request)

        self.assertEqual(titles(), (['own'], []))
        with using_scope(site):
            data = json.loads(views.translations_export(request).content)
        self.assertEqual([item['key'] for item in data['menus']], ['o'])
        data['menus'] = [{'site': None, 'key': 'g', 'translations': {'es': 'X'}}]
        _summary, errors = transfer.import_translations(
            data, site=site, global_sections=[])
        self.assertTrue(errors)
        self.assertEqual(MenuItem.objects.get(key='g').translations or {}, {})
        self.assertEqual(transfer.import_translations(data, site=site)[1], [])
        grant(user, views.MENU_PERM)
        request.user = user = User.objects.get(pk=user.pk)
        self.assertEqual(titles(), (['global', 'own'], ['menus']))

    @override_settings(GT_SCOPE_RESOLVER=None, ALLOWED_HOSTS=['*'])
    def test_tasks(self):
        one, two = [Site.objects.create(domain=name + '.example', name=name)
                    for name in ('one', 'two')]
        Site.objects.clear_cache()
        content_type = ContentType.objects.get_for_model(User)
        tasks = {}
        for name, site in (('one', one), ('two', two), ('none', None)):
            instance = FlowInstance.objects.create(
                flow='demoapp.Nothing', content_type=content_type,
                object_id=str(len(tasks) + 1), state='x', site=site)
            tasks[name] = Task.objects.create(title=name, instance=instance,
                                              object_id='')
        tasks['loose'] = Task.objects.create(title='loose', object_id='')
        user = User.objects.create_user('eva')
        Scoped_Test.ROLES['eva', 'one', 'gtflows.view_task'] = True
        request = RequestFactory().get('/', headers={'host': 'one.example'})
        request.user, request.site = user, one

        def seen():
            with using_scope(one):
                listed = sorted(visible_tasks(user, request).values_list(
                    'title', flat=True))
                opened = sorted(name for name, task in tasks.items()
                                if task.can_view(user))
            return listed, opened

        self.assertEqual(seen(), (['one'], ['one']))
        user = request.user = User.objects.create_user('nobody')
        self.assertEqual(seen(), ([], []))
        request.user = user = grant(User.objects.create_user('all'),
                                    'gtflows.view_task')
        self.assertEqual(seen(), (sorted(tasks), sorted(tasks)))
        Scoped_Test.ROLES['all', 'one', 'gtflows.view_task'] = False
        self.assertEqual(seen()[0], [])
        self.assertNotIn('one', seen()[1])

    @override_settings(GT_SCOPE_FALLBACK=False)
    def test_the_cache_of_the_user_is_not_everywhere(self):
        user = User.objects.create_user('eva')
        user._perm_cache = user._user_perm_cache = {'x.y'}
        self.assertFalse(has_global_perm(user, 'x.y'))
        self.assertTrue(has_global_perm(User.objects.create_superuser('boss'), 'x.y'))
        with override_settings(GT_PERMISSION_PROVIDERS=[
                'djgentelella.tests.Scoped_Test.everywhere']):
            Scoped_Test.ROLES['eva', None, 'x.y'] = True
            self.assertTrue(has_global_perm(user, 'x.y'))

    @override_settings(GT_SCOPE_RESOLVER=None, ALLOWED_HOSTS=['*'])
    def test_the_translations_of_a_list_of_every_site(self):
        Scoped_Test.ROLES['eva', 'one', views.LOV_PERM] = True
        data = {'format': transfer.FORMAT, 'version': transfer.VERSION, 'lovs': [
            {'lov': 'demo_products', 'value': '1', 'translations': {'es': 'X'}}]}
        self.assertTrue(transfer.import_translations(
            data, request=self.request(user=User.objects.create_superuser('boss')),
            global_sections=[])[1])
        with mock.patch.object(views.lovs.LOV, 'has_permission', return_value=True):
            self.assertEqual(self.in_site(
                views.translate_lov, 'post', {'count': 0}, [views.LOV_PERM],
                name='demo_products').status_code, 403)

    def test_a_parent_of_another_scope(self):
        Scoped_Test.PARENTS['A'] = [self.lab]
        category = ProductCategory.objects.create(name='A')
        Scoped_Test.ROLES['ana', 'a', CHANGE_CATEGORY] = True
        with using_scope(self.a):
            for pk in (category.pk, 999999):
                with self.assertRaises(Http404):
                    find_parent(self.user, ProductCategory.objects.all(), pk,
                                [CHANGE_CATEGORY])
        Scoped_Test.ROLES['ana', 'lab', CHANGE_CATEGORY] = False

    def test_reassigning_is_asked_about_the_object(self):
        flow = SimpleNamespace(can_reassign=lambda user: user.has_perm('x.y'))
        category = ProductCategory.objects.create(name='A')
        Scoped_Test.PARENTS['A'] = [self.lab]
        Scoped_Test.ROLES['ana', 'a', 'x.y'] = True
        Scoped_Test.ROLES['ana', 'lab', 'x.y'] = False
        with using_scope(self.a):
            self.assertTrue(flow.can_reassign(self.user))
            self.assertFalse(Flow.allowed_about(flow, category, None,
                                                flow.can_reassign, self.user))

    @override_settings(GT_SCOPE_RESOLVER=None, ALLOWED_HOSTS=['*'])
    def test_feedback(self):
        site = Site.objects.create(domain='one.example', name='one')
        Site.objects.clear_cache()
        user = User.objects.create_user('eva')
        for perm in (REVIEW_PERMISSION, ANSWER_PERMISSION):
            Scoped_Test.ROLES['eva', 'one', perm] = True
        for owner in (site, None):
            Feedback.objects.create(text='x', site=owner)
        request = RequestFactory().get('/', headers={'host': 'one.example'})
        request.user, request.site = user, site

        def seen():
            with using_scope(site):
                return {item.site_id for item in reviewer_queryset(request)}, {
                    item.site_id for item in Feedback.objects.filter(
                        own_q(request, ANSWER_PERMISSION, 'GT_FEEDBACK_ANSWERER'))}

        self.assertEqual(seen(), ({site.pk}, {site.pk}))
        with override_settings(GT_FEEDBACK_REVIEWER=lambda request, user: True):
            self.assertEqual(seen()[0], {site.pk, None})
        request.user = grant(User.objects.create_user('all'), REVIEW_PERMISSION)
        self.assertEqual(seen(), ({site.pk, None}, {site.pk}))

    def in_site(self, view, method='get', data=None, perms=(), user=None, **kwargs):
        """The status of ``view`` in the Site "one", with ``perms`` of it only."""
        site, _new = Site.objects.get_or_create(domain='one.example',
                                                defaults={'name': 'one'})
        Site.objects.clear_cache()
        if user is None:
            user, _new = User.objects.get_or_create(username='eva')
        for perm in perms:
            Scoped_Test.ROLES[user.username, 'one', perm] = True
        request = getattr(RequestFactory(), method)(
            '/', data, headers={'host': 'one.example'})
        request.user, request.site = user, site
        request._dont_enforce_csrf_checks = True
        with using_scope(site):
            try:
                return view(request, **kwargs)
            except PermissionDenied:
                return HttpResponse(status=403)

    @override_settings(GT_SCOPE_RESOLVER=None, ALLOWED_HOSTS=['*'])
    def test_the_permissions_screen(self):
        view = permission_views.get_permission_list
        self.assertEqual(self.in_site(view, perms=[permission_views.MANAGE])
                         .status_code, 302)
        boss = User.objects.create_superuser('boss')
        self.assertNotEqual(self.in_site(view, user=boss).status_code, 302)

    @override_settings(GT_SCOPE_RESOLVER=None, ALLOWED_HOSTS=['*'])
    def test_the_theme(self):
        perms = ['djgentelella.change_sitetheme', 'djgentelella.add_sitetheme']
        for site, status in (('global', 403), (str(Site.objects.create(
                domain='two.example', name='two').pk), 403), (None, 200)):
            data = {'site': site} if site else None
            with mock.patch('djgentelella.theme.views.render',
                            return_value=HttpResponse()):
                self.assertEqual(self.in_site(
                    theme_views.theme_roller, data=data, perms=perms).status_code,
                    status, site)

    @override_settings(GT_SCOPE_RESOLVER=None, ALLOWED_HOSTS=['*'],
                       GT_HISTORY_ALLOWED_MODELS=None)
    def test_the_history_and_the_trash(self):
        user = User.objects.create_user('eva')
        category = ProductCategory.objects.create(name='C')
        add_log(user, category, CHANGE, change_message='m')
        for viewset, perm in ((HistoryViewSet, VIEW_LOG),
                              (TrashViewSet, 'djgentelella.view_trash')):
            response = self.in_site(viewset.as_view({'get': 'list'}), perms=[perm])
            self.assertEqual((response.status_code, response.data['recordsTotal']),
                             (200, 0))
        everywhere = grant(User.objects.create_user('all'), VIEW_LOG)
        response = self.in_site(HistoryViewSet.as_view({'get': 'list'}),
                                user=everywhere)
        self.assertEqual(response.data['recordsTotal'], 1)

    @override_settings(GT_SCOPE_RESOLVER=None, ALLOWED_HOSTS=['*'])
    def test_a_row_of_every_site(self):
        eva = User.objects.create_user('eva')
        site = Site.objects.create(domain='one.example', name='one')
        perms = ['demoapp.change_product']
        Scoped_Test.ROLES['eva', 'one', perms[0]] = True
        own, shared = SimpleNamespace(site=site), SimpleNamespace(site=None)
        with using_scope(site):
            self.assertFalse(global_row_denied(eva, perms, own, 'site'))
            self.assertTrue(global_row_denied(eva, perms, shared, 'site'))
            self.assertFalse(global_row_denied(eva, perms, shared, ''))
            self.assertTrue(global_row_denied(
                eva, perms, SimpleNamespace(of=shared), 'of__site'))
            everywhere = grant(User.objects.create_user('all'), *perms)
            self.assertFalse(global_row_denied(everywhere, perms, shared, 'site'))
        with override_settings(GT_PERMISSION_PROVIDERS=[]):
            self.assertFalse(global_row_denied(eva, perms, shared, 'site'))


@override_settings(**{**Scoped_Test.SETTINGS, 'GT_SCOPE_RESOLVER': None},
                   ALLOWED_HOSTS=['*'], MIDDLEWARE=[
                       'django.contrib.sessions.middleware.SessionMiddleware',
                       'django.contrib.auth.middleware.AuthenticationMiddleware',
                       'django.contrib.messages.middleware.MessageMiddleware',
                       'djgentelella.scoped.ScopeMiddleware'])
class GlobalRowsOfDesignsTests(DataDesignTestCase):
    """The rows of no Site are read, and not changed, with a role of one Site."""

    def setUp(self):
        super().setUp()
        Scoped_Test.ROLES.clear()
        expose(Department)
        self.site = Site.objects.create(domain='a.example', name='A')
        Site.objects.clear_cache()
        Scoped_Test.ROLES[self.user.username, 'A', '*'] = True
        self.client.force_login(self.user)
        self.mine = Department.objects.create(name='Mine', site=self.site)
        self.shared = Department.objects.create(name='Shared')

    def call(self, method, url, data=None):
        return getattr(self.client, method)(
            url, *([json.dumps(data)] if data is not None else []),
            content_type='application/json', headers={'host': 'a.example'})

    def statuses(self):
        page = self.publish(design(table(
            'units', model='demoapp.Department', form='unit_form', site_field='site',
            list_fields=['name']), forms={'unit_form': {
                'model': 'demoapp.Department', 'fields': ['name']}}), path='units')
        grid = self.publish(design(node('interactive_grid', 'grid', {
            'model': 'demoapp.Department', 'columns': ['name'],
            'site_field': 'site'})), path='grid')
        found = []
        for row in (self.mine, self.shared):
            url = self.api(page, 'units') + '%d/' % row.pk
            found.append([
                self.call('get', url).status_code,
                self.call('get', url + 'get_values_for_update/').status_code,
                self.call('put', url, {'name': row.name + '!'}).status_code])
        url = self.api(grid, 'grid')
        rows = self.client.get(url, headers={'host': 'a.example'}).json()['data']
        actions = {row['name'].strip('!'): row['actions']['update'] for row in rows}
        saved = self.call('post', url + 'save/', {'rows': [
            {'key': 'r', 'op': 'delete', 'id': self.shared.pk,
             '_version': object_version(Department.objects.get(pk=self.shared.pk))}]})
        return found, actions, saved.status_code

    def test_with_a_role_of_the_site(self):
        found, actions, saved = self.statuses()
        self.assertEqual(found, [[200, 200, 200], [200, 403, 403]])
        self.assertEqual(actions, {'Mine': True, 'Shared': False})
        self.assertEqual(saved, 403)
        self.assertEqual(Department.objects.get(pk=self.shared.pk).name, 'Shared')

    def test_with_the_permissions_everywhere(self):
        self.user = grant(self.user, *['demoapp.%s_department' % name for name in (
            'view', 'add', 'change', 'delete')])
        self.client.force_login(self.user)
        found, actions, saved = self.statuses()
        self.assertEqual(found, [[200, 200, 200], [200, 200, 200]])
        self.assertEqual((actions['Shared'], saved), (True, 200))

    def test_the_classic_crud(self):
        page = self.publish(design(node('crud_classic', 'crud', {
            'model': 'demoapp.Department', 'form': 'unit_form', 'site_field': 'site',
            'list_fields': ['name']}), forms={'unit_form': {
                'model': 'demoapp.Department', 'fields': ['name']}}), path='crud')
        for row, status in ((self.mine, 200), (self.shared, 403)):
            for rest in ('update', 'delete'):
                response = self.client.get(
                    self.api(page, 'crud') + '%d/%s/' % (row.pk, rest),
                    headers={'host': 'a.example'})
                self.assertEqual(response.status_code, status, (row, rest))
        self.assertEqual(self.client.get(
            self.api(page, 'crud') + '%d/' % self.shared.pk,
            headers={'host': 'a.example'}).status_code, 200)

    def test_the_site_field_of_the_exposure_counts_too(self):
        expose(Department, site_field='site')
        self.addCleanup(expose, Department)
        page = self.publish(design(table(
            'units', model='demoapp.Department', form='unit_form',
            list_fields=['name']), forms={'unit_form': {
                'model': 'demoapp.Department', 'fields': ['name']}}), path='exposed')
        url = self.api(page, 'units') + '%d/' % self.shared.pk
        self.assertEqual(self.call('put', url, {'name': 'x'}).status_code, 403)

    def test_a_new_row_of_every_site(self):
        build = SimpleNamespace(perms={'create': ['demoapp.add_department']})
        request = RequestFactory().get('/', headers={'host': 'a.example'})
        request.user, request.site = self.user, self.site
        self.assertEqual(factories.new_row_site(build, request), self.site)
        request.site = None
        with mock.patch('djgentelella.designs.factories.request_site',
                        return_value=None), self.assertRaises(DRFDenied):
            factories.new_row_site(build, request)
