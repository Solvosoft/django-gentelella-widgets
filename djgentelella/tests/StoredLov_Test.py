"""Lists of values in the database, by Site (E4)."""

import json
import tempfile
from io import StringIO

from django import forms
from django.contrib.auth.models import Permission, User
from django.contrib.sites.models import Site
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import CommandError, call_command
from django.db import IntegrityError, connection, transaction
from django.test import RequestFactory, TestCase, override_settings, skipUnlessDBFeature
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from rest_framework import serializers

from demoapp.models import Product, ProductCategory
from djgentelella.datasources.base import (
    ModelDataSource,
    register_datasource,
    unregister_datasource,
)
from djgentelella.designs import publishing
from djgentelella.fields.lov import LOVChoiceField, LOVIntegerChoiceField
from djgentelella.forms.dynamic import When
from djgentelella.forms.dynamic_server import DynamicActionsSerializerMixin
from djgentelella.forms.forms import GTForm
from djgentelella.lov import get_lov, get_lovs, register_lov, unregister_lov
from djgentelella.lov_store import (
    DBLOV,
    LOVUnavailable,
    clean_lov,
    export_lovs,
    import_lovs,
    validate_lovs,
)
from djgentelella.models import ListOfValues, LOVTranslation
from djgentelella.serializers.lov import LOVSerializerField
from djgentelella.tests.Designs_Test import design, node
from djgentelella.tests.DesignsData_Test import DataDesignTestCase, grant
from djgentelella.translations import store
from djgentelella.widgets.lov import LOVSelect

SOURCE = 'tests.lovs.products'


def entries(*values, **extra):
    return [{'value': value, 'label': value.title(), **extra} for value in values]


@override_settings(ALLOWED_HOSTS=['*'])
class LovBase(TestCase):
    def setUp(self):
        Site.objects.clear_cache()
        self.site_a = Site.objects.create(domain='a.example', name='A')
        self.site_b = Site.objects.create(domain='b.example', name='B')
        self.user = User.objects.create_user('ana')
        for name, overridable in (('sl.open', True), ('sl.fixed', False)):
            register_lov(name, overridable=overridable)(
                lambda request, q='': [('code', 'Code')])
            self.addCleanup(unregister_lov, name)

    def lov(self, name='sl.x', site=None, **kwargs):
        kwargs.setdefault('entries', entries('one', 'two'))
        return ListOfValues.objects.create(name=name, site=site, **kwargs)

    def request(self, host='a.example', user=None):
        request = RequestFactory().get('/', HTTP_HOST=host)
        request.user = user or self.user
        return request

    def values(self, name, site):
        return [value for value, _label in get_lov(name, site).page(None)[0]]


class StoredLovResolutionTests(LovBase):
    def test_the_site_then_global_then_code(self):
        self.assertEqual(self.values('sl.open', self.site_a), ['code'])
        self.lov('sl.open', entries=entries('global'))
        self.lov('sl.open', self.site_a, entries=entries('own'))
        self.assertEqual(self.values('sl.open', self.site_a), ['own'])
        self.assertEqual(self.values('sl.open', self.site_b), ['global'])
        self.assertEqual(self.values('sl.open', None), ['global'])
        self.assertEqual([v for v, _l in get_lov('sl.open').page(None)[0]], ['code'])

    def test_one_disabled_hides_what_is_behind(self):
        self.lov('sl.open', self.site_a, enabled=False)
        with self.assertRaises(LookupError):
            get_lov('sl.open', self.site_a)
        self.assertNotIn('sl.open', get_lovs(site=self.site_a))
        self.assertEqual(self.values('sl.open', self.site_b), ['code'])
        ListOfValues.objects.all().delete()
        self.assertEqual(self.values('sl.open', self.site_a), ['code'])

    def test_the_code_that_does_not_allow_it_always_wins(self):
        for enabled in (True, False):
            ListOfValues.objects.all().delete()
            self.lov('sl.fixed', self.site_a, enabled=enabled)
            self.assertEqual(self.values('sl.fixed', self.site_a), ['code'])
            self.assertEqual(type(get_lovs(site=self.site_a)['sl.fixed']).__name__,
                             'LOV')

    def test_another_site_is_not_there(self):
        self.lov(site=self.site_a)
        with self.assertRaises(LookupError):
            get_lov('sl.x', self.site_b)
        self.assertIn('sl.x', get_lovs(site=self.site_a))
        self.assertNotIn('sl.x', get_lovs(site=self.site_b))
        self.assertNotIn('sl.x', get_lovs())

    def test_the_owner(self):
        self.lov(site=self.site_a, owner='me')
        self.assertEqual(list(get_lovs(owner='me', site=self.site_a)), ['sl.x'])

    def test_read_once_per_request(self):
        self.lov(site=self.site_a)
        request = self.request()
        with self.assertNumQueries(1):
            get_lov('sl.x', self.site_a, request)
            get_lov('sl.x', self.site_a, request)

    @skipUnlessDBFeature('supports_partial_indexes')
    def test_a_name_once_per_scope(self):
        for site in (None, self.site_a):
            self.lov(site=site)
            with self.assertRaises(IntegrityError), transaction.atomic():
                self.lov(site=site)

    def test_the_endpoint(self):
        self.lov(site=self.site_a, entries=entries('one', 'two') + entries(
            'off', enabled=False))
        self.client.force_login(self.user)
        url = reverse('gt-lov', args=['sl.x'])
        body = self.client.get(url, HTTP_HOST='a.example').json()
        self.assertEqual([item['id'] for item in body['results']], ['one', 'two'])
        body = self.client.get(url, {'q': 'TW'}, HTTP_HOST='a.example').json()
        self.assertEqual([item['id'] for item in body['results']], ['two'])
        self.assertEqual(self.client.get(url, HTTP_HOST='b.example').status_code, 404)
        self.client.logout()
        self.assertEqual(self.client.get(url, HTTP_HOST='a.example').status_code, 403)

    def test_the_permissions(self):
        self.lov(site=self.site_a, perms=['demoapp.view_product'])
        self.client.force_login(self.user)
        url = reverse('gt-lov', args=['sl.x'])
        self.assertEqual(self.client.get(url, HTTP_HOST='a.example').status_code, 403)
        grant(self.user, 'demoapp.view_product')
        self.assertEqual(self.client.get(url, HTTP_HOST='a.example').status_code, 200)

    def test_parents(self):
        row = self.lov(depends_on=['pais'], entries=[
            {'value': 'sj', 'label': 'San José', 'parents': {'pais': 'cr'}},
            {'value': 'pa', 'label': 'Panamá', 'parents': {'pais': 'pa'}},
            {'value': 'any', 'label': 'Any'}])
        lov = DBLOV(row)
        self.assertEqual([v for v, _l in lov.page(None, {'pais': 'cr'})[0]],
                         ['sj', 'any'])
        self.assertEqual([v for v, _l in lov.page(None, {})[0]], ['any'])
        self.assertFalse(lov.contains('pa', {'pais': 'cr'}))

    def test_translations_of_two_sites_do_not_mix(self):
        for site in (self.site_a, self.site_b, None):
            self.lov(site=site, entries=entries('one'))
        self.assertEqual(store.save_lov('sl.x', {'one': {'en': 'One A'}}, self.site_a),
                         [])
        self.assertEqual(store.save_lov('sl.x', {'one': {'en': 'One'}}, None), [])
        self.assertTrue(store.save_lov('sl.nope', {}, self.site_a))
        self.assertEqual(sorted(LOVTranslation.objects.values_list('lov', flat=True)),
                         sorted(['%d/sl.x' % self.site_a.pk, 'sl.x']))


class SourceTests(LovBase):
    def setUp(self):
        super().setUp()
        self.food = ProductCategory.objects.create(name='Food')
        self.tools = ProductCategory.objects.create(name='Tools')
        self.bread = Product.objects.create(name='Bread', price=1, status='active',
                                            category=self.food)
        self.saw = Product.objects.create(name='Saw', price=1, status='active',
                                          category=self.tools)
        Product.objects.create(name='Old', price=1, status='draft',
                               category=self.food)
        self.source = ModelDataSource(
            Product, name=SOURCE, perms=['demoapp.view_product'],
            fields=['id', 'name', 'status', 'category'])
        register_datasource(self.source)
        self.addCleanup(unregister_datasource, SOURCE)
        self.row = self.lov(
            site=self.site_a, kind='datasource', entries=[], depends_on=['cat'],
            source={'datasource': SOURCE, 'value': 'pk', 'label': 'name',
                    'parents': {'cat': 'category'}, 'search': ['name'],
                    'filters': [{'column': 'status', 'value': 'active'}]})
        self.lov_ = DBLOV(self.row)

    def test_as_whoever_asks(self):
        parents = {'cat': self.food.pk}
        with self.assertRaises(LOVUnavailable):
            self.lov_.page(self.request(), parents)
        self.assertFalse(self.lov_.has_permission(self.request()))
        self.user = grant(self.user, 'demoapp.view_product')
        self.assertTrue(self.lov_.has_permission(self.request()))
        rows, _more = self.lov_.page(self.request(), parents)
        self.assertEqual(rows, [(self.bread.pk, 'Bread')])
        self.assertEqual(self.lov_.page(self.request(), {})[0], [])
        self.assertEqual(self.lov_.page(self.request(), parents, 'zz')[0], [])
        self.assertTrue(self.lov_.contains(str(self.bread.pk), parents,
                                           self.request()))
        self.assertFalse(self.lov_.contains(str(self.saw.pk), parents, self.request()))
        self.assertFalse(self.lov_.contains('x', parents, self.request()))
        self.assertEqual(self.lov_.labels([self.bread.pk, 9999], parents,
                                          self.request()),
                         {str(self.bread.pk): 'Bread'})

    def test_a_column_the_request_does_not_see_is_a_404(self):
        self.user = grant(self.user, 'demoapp.view_product')
        self.client.force_login(self.user)
        url = reverse('gt-lov', args=['sl.x'])
        query = {'cat': self.food.pk}
        self.assertEqual(self.client.get(url, query, HTTP_HOST='a.example')
                         .status_code, 200)
        register_datasource(ModelDataSource(Product, name=SOURCE, perms=[],
                                            fields=['id', 'status', 'category']))
        self.assertEqual(self.client.get(url, query, HTTP_HOST='a.example')
                         .status_code, 404)
        unregister_datasource(SOURCE)
        self.assertEqual(self.client.get(url, query, HTTP_HOST='a.example')
                         .status_code, 403)

    def test_a_form(self):
        class Order(forms.Form):
            cat = forms.CharField()
            item = LOVChoiceField('sl.x')

        for user, valid in ((self.user, False),
                            (grant(User.objects.create_user('eva'),
                                   'demoapp.view_product'), True)):
            form = Order({'cat': self.food.pk, 'item': self.bread.pk})
            form.request = self.request(user=user)
            self.assertEqual(form.is_valid(), valid)


class CheckTests(LovBase):
    def errors(self, *data, **kwargs):
        return [error.path for error in validate_lovs(list(data), **kwargs)]

    def test_what_is_refused(self):
        good = {'name': 'sl.x', 'entries': entries('one')}
        self.assertEqual(self.errors(good), [])
        for change, path in (
                ({'name': 'a/b'}, '$[0].name'), ({'name': ''}, '$[0].name'),
                ({'name': 'sl.fixed'}, '$[0].name'), ({'name': 5}, '$[0].name'),
                ({'kind': 'sql'}, '$[0].kind'), ({'extra': 1}, '$[0]'),
                ({'entries': entries('a', 'a')}, '$[0].entries[1].value'),
                ({'entries': [{'value': 1, 'label': 'x'}]}, '$[0].entries[0].value'),
                ({'entries': [{'value': 'x'}]}, '$[0].entries[0]'),
                ({'entries': entries('a', parents={'pais': 'cr'})},
                 '$[0].entries[0].parents'),
                ({'depends_on': ['request']}, '$[0].depends_on[0]'),
                ({'depends_on': ['a', 'a']}, '$[0].depends_on[1]'),
                ({'depends_on': ['A b']}, '$[0].depends_on[0]'),
                ({'perms': ['demoapp.nope']}, '$[0].perms[0]'),
                ({'page_size': 0}, '$[0].page_size'),
                ({'source': {'datasource': 'x'}}, '$[0].source'),
                ({'translations': {'xx': {'one': 'x'}}}, '$[0].translations')):
            found = self.errors({**good, **change})
            self.assertTrue(any(item.startswith(path) for item in found),
                            (change, found))
        self.assertIn('$[1].name', self.errors(good, good))
        self.assertTrue(self.errors('x') and validate_lovs({}))
        self.assertTrue(self.errors({'name': 'sl.open', 'depends_on': ['a'],
                                     'entries': []}))

    def test_a_source(self):
        register_datasource(ModelDataSource(
            Product, name=SOURCE, perms=['demoapp.view_product'],
            fields=['id', 'name', 'tags', 'category']))
        self.addCleanup(unregister_datasource, SOURCE)
        source = {'datasource': SOURCE, 'value': 'pk', 'label': 'name'}
        data = {'name': 'sl.x', 'kind': 'datasource', 'source': source}
        self.assertEqual(self.errors(data), [])
        for change in ({'datasource': 'nope'}, {'value': 'price'}, {'label': 'tags'},
                       {'label': ''}, {'search': ['price']},
                       {'parents': {'cat': 'category'}},
                       {'filters': [{'column': 'price', 'value': 1}]},
                       {'filters': [{'column': 'id', 'op': 'contains', 'value': 1}]}):
            self.assertTrue(self.errors({**data, 'source': {**source, **change}}),
                            change)
        # Only what that user may read, and permissions they have.
        self.assertTrue(self.errors(data, user=self.user))
        self.assertTrue(self.errors({'name': 'y', 'entries': [],
                                     'perms': ['demoapp.view_product']},
                                    user=self.user))
        user = grant(self.user, 'demoapp.view_product')
        self.assertEqual(self.errors(data, user=user), [])

    def test_a_row(self):
        with self.assertRaises(ValidationError):
            clean_lov(ListOfValues(name='a/b'))
        clean_lov(ListOfValues(name='ab', entries=entries('x')))


class StoredLovTransferTests(LovBase):
    def test_there_and_back(self):
        self.lov('sl.one', self.site_a, label='One', owner='me', page_size=5)
        self.lov('sl.two', self.site_a, enabled=False, depends_on=['p'],
                 entries=entries('x', parents={'p': '1'}))
        store.save_lov('sl.one', {'one': {'en': 'First'}}, self.site_a)
        data = json.loads(json.dumps(export_lovs(self.site_a)))
        self.assertNotIn('site', data[0])
        summary, errors = import_lovs(data, self.site_b, self.user)
        self.assertEqual((summary['created'], errors), (2, []))
        self.assertEqual(export_lovs(self.site_b), data)
        summary, errors = import_lovs(data, self.site_b)
        self.assertEqual(summary, {'created': 0, 'updated': 2, 'deleted': 0})
        self.assertEqual(export_lovs(self.site_b), data)
        self.assertEqual(export_lovs(self.site_a), data)
        self.assertEqual(len(export_lovs(self.site_a, ['sl.one'])), 1)
        self.assertEqual(export_lovs(None), [])

    def test_all_or_none(self):
        data = [{'name': 'ok', 'entries': []}, {'name': 'a/b'}]
        _summary, errors = import_lovs(data, self.site_a)
        self.assertEqual([error.path for error in errors], ['$[1].name'])
        self.assertFalse(ListOfValues.objects.exists())

    def test_replace_touches_only_its_scope(self):
        for site in (None, self.site_a, self.site_b):
            self.lov('sl.old', site)
        store.save_lov('sl.old', {'one': {'en': 'x'}}, self.site_a)
        summary, _errors = import_lovs([{'name': 'new', 'entries': []}], self.site_a,
                                       replace=True)
        self.assertEqual(summary['deleted'], 1)
        self.assertEqual(ListOfValues.objects.filter(name='sl.old').count(), 2)
        self.assertFalse(LOVTranslation.objects.exists())

    def test_it_nests_in_a_transaction(self):
        with self.assertRaises(RuntimeError), transaction.atomic():
            import_lovs([{'name': 'new', 'entries': []}], self.site_a)
            raise RuntimeError
        self.assertFalse(ListOfValues.objects.exists())


class ProductForm(GTForm, forms.ModelForm):
    class Meta:
        model = Product
        fields = ['name']
        widgets = {'name': LOVSelect(lov='sl.x')}
        field_classes = {'name': LOVChoiceField}


class StoredLovFormTests(LovBase):
    def form(self, data, host='a.example', **kwargs):
        return ProductForm(data, request=self.request(host), **kwargs)

    def test_a_model_form_takes_the_lov_of_the_widget(self):
        self.lov(site=self.site_a)
        field = ProductForm.base_fields['name']
        self.assertEqual((field.lov_name, field.required), ('sl.x', True))
        self.assertTrue(field.label)
        self.assertTrue(self.form({'name': 'one'}).is_valid())
        self.assertFalse(self.form({'name': 'zzz'}).is_valid())

    def test_a_list_that_is_gone(self):
        form = self.form({'name': 'one'}, 'b.example')
        self.assertFalse(form.is_valid())
        self.assertIn('disabled', str(form['name']))

    def test_only_code_without_a_request(self):
        self.lov(site=self.site_a)
        with self.assertRaises(LookupError):
            ProductForm({'name': 'one'}).is_valid()

    def test_the_current_value_of_another_parent(self):
        self.lov(site=self.site_a)
        self.lov('sl.child', self.site_a, depends_on=['p'], entries=entries(
            'a', parents={'p': 'one'}))

        class Child(GTForm, forms.Form):
            dynamic_actions_server = True
            dynamic_actions = [When('lock').equals('1').disable('p')]
            p = LOVChoiceField('sl.x')
            lock = forms.CharField(required=False)
            c = LOVChoiceField('sl.child', keep_current=True)

        for data, valid in (({'p': 'two', 'c': 'a'}, False),
                            ({'p': 'one', 'c': 'a'}, True),
                            ({'p': 'two', 'c': 'a', 'lock': '1'}, True)):
            form = Child(data, initial={'p': 'one', 'c': 'a'}, request=self.request())
            self.assertEqual(form.is_valid(), valid, (data, form.errors))

    def test_an_integer_and_keeping_the_current(self):
        class Numbers(GTForm, forms.Form):
            size = LOVIntegerChoiceField('sl.n', required=False, keep_current=True)

        self.lov('sl.n', self.site_a, entries=entries('1', '2'))
        form = Numbers({'size': '2'}, request=self.request())
        self.assertTrue(form.is_valid())
        self.assertEqual(form.cleaned_data['size'], 2)
        form = Numbers({'size': ''}, request=self.request())
        self.assertTrue(form.is_valid())
        self.assertIsNone(form.cleaned_data['size'])
        for value, valid in (('9', True), ('8', False)):
            form = Numbers({'size': value}, initial={'size': 9},
                           request=self.request())
            self.assertEqual(form.is_valid(), valid)


class ProductSerializer(serializers.ModelSerializer):
    name = LOVSerializerField('sl.x')
    description = LOVSerializerField('sl.child', parents={'p': 'name'}, required=False)

    class Meta:
        model = Product
        fields = ['name', 'description', 'price']


class SerializerTests(LovBase):
    def setUp(self):
        super().setUp()
        self.lov(site=self.site_a)
        self.lov('sl.child', self.site_a, depends_on=['p'], entries=entries(
            'a', parents={'p': 'one'}) + entries('b', parents={'p': 'two'}))

    def serializer(self, data, instance=None, partial=False, host='a.example'):
        return ProductSerializer(instance, data=data, partial=partial,
                                 context={'request': self.request(host)})

    def test_what_is_written(self):
        for data, valid in (
                ({'name': 'one', 'price': 1}, True),
                ({'name': 'nope', 'price': 1}, False),
                ({'name': '', 'price': 1}, False), ({'name': None, 'price': 1}, False),
                ({'name': ['one'], 'price': 1}, False),
                ({'name': {'id': 'two'}, 'price': 1}, True),
                ({'name': 'one', 'description': 'a', 'price': 1}, True),
                ({'name': 'one', 'description': 'b', 'price': 1}, False)):
            self.assertEqual(self.serializer(data).is_valid(), valid, data)
        self.assertFalse(self.serializer({'name': 'one', 'price': 1},
                                         host='b.example').is_valid())

    def test_a_patch_reads_the_parents_of_the_instance(self):
        product = Product.objects.create(name='two', price=1)
        for value, valid in (('b', True), ('a', False)):
            found = self.serializer({'description': value}, product, partial=True)
            self.assertEqual(found.is_valid(), valid)

    def test_the_current_value_of_another_parent(self):
        product = Product.objects.create(name='one', description='a', price=1)
        for data, partial, valid in (
                ({'name': 'two', 'description': 'a', 'price': 1}, False, False),
                ({'name': 'two'}, True, False), ({'price': 2}, True, True),
                ({'name': 'one'}, True, True),
                ({'name': 'two', 'description': 'b'}, True, True)):
            found = self.serializer(data, product, partial=partial)
            self.assertEqual(found.is_valid(), valid, (data, found.errors))

    def test_a_parent_a_rule_does_not_take(self):
        class Ruled(DynamicActionsSerializerMixin, ProductSerializer):
            dynamic_actions = [When('price').equals('9').disable('name')]

        product = Product.objects.create(name='one', price=1)
        for value, valid in (('b', False), ('a', True)):
            found = Ruled(product, data={'name': 'two', 'description': value,
                                         'price': '9'},
                          context={'request': self.request()})
            self.assertEqual(found.is_valid(), valid, found.errors)

    def test_the_current_value_is_kept_and_no_other(self):
        product = Product.objects.create(name='gone', price=1)
        for value, valid in (('gone', True), ('gone2', False)):
            self.assertEqual(self.serializer(
                {'name': value}, product, partial=True).is_valid(), valid)

    def test_who_does_not_see_the_list_does_not_change_it(self):
        ListOfValues.objects.filter(name='sl.x').update(
            perms=['demoapp.view_product'])
        product = Product.objects.create(name='one', price=1)
        self.assertFalse(self.serializer({'name': 'two'}, product, True).is_valid())
        self.assertTrue(self.serializer({'name': 'one'}, product, True).is_valid())
        data = ProductSerializer(product, context={'request': self.request()}).data
        self.assertEqual(data['name'], {'id': 'one', 'text': 'one'})

    def test_the_labels_of_a_page_are_read_together(self):
        counts = []
        for total in (2, 12):
            rows = [Product.objects.create(name='one', price=1, description='a')
                    for _n in range(total)]
            context = {'request': self.request(), 'gt_page': rows}
            with CaptureQueriesContext(connection) as queries:
                data = ProductSerializer(rows, many=True, context=context).data
            counts.append(len(queries))
        self.assertEqual(data[0]['name'], {'id': 'one', 'text': 'One'})
        self.assertEqual(data[0]['description'], {'id': 'a', 'text': 'A'})
        self.assertEqual(counts[0], counts[1])


class DesignTests(DataDesignTestCase):
    def setUp(self):
        super().setUp()
        self.user = grant(self.user, *['demoapp.%s_product' % item for item in (
            'view', 'add', 'change', 'delete')])
        self.client.force_login(self.user)
        self.row = ListOfValues.objects.create(name='sl.names',
                                               entries=entries('one', 'two'))

    def document(self, key='LOVSelect', field='name', **options):
        found = design(node('object_management', 'list', {
            'model': 'demoapp.Product', 'form': 'main',
            'list_fields': ['name', 'price'], 'ordering': ['pk']}))
        found['forms'] = {'main': {
            'model': 'demoapp.Product', 'fields': ['name', 'price', 'category'],
            'widgets': {field: key},
            'widget_options': {field: {'lov': 'sl.names', **options}}}}
        return found

    def test_what_publishing_refuses(self):
        self.assertEqual(self.errors(self.document()), [])
        for document, where in (
                (self.document(lov='nope'), '.lov'),
                (self.document(parents={'x': 'price'}), '.parents'),
                (self.document(field='category'), 'widgets.category'),
                (self.document(extra=1), 'widget_options.name')):
            errors = self.errors(document)
            self.assertTrue(any(where in error for error in errors), errors)
        missing = self.document()
        del missing['forms']['main']['widget_options']
        self.assertTrue(self.errors(missing))
        ListOfValues.objects.filter(pk=self.row.pk).update(depends_on=['p'])
        self.assertTrue(self.errors(self.document()))
        self.assertTrue(self.errors(self.document(parents={'p': 'name'})))
        self.assertEqual(self.errors(self.document(parents={'p': 'price'})), [])

    def test_one_of_another_site_validates_and_is_not_published(self):
        site = Site.objects.create(domain='z.example', name='z')
        other = Site.objects.create(domain='y.example', name='y')
        ListOfValues.objects.update(site=site)
        self.assertEqual(publishing.validate(self.document(), site=other), [])
        page, errors = publishing.publish(self.document(), site=other, path='x')
        self.assertIsNone(page)
        self.assertIn('widget_options.name.lov', errors[0].path)

    def test_the_api(self):
        page = self.publish(self.document())
        url = self.api(page, 'list')
        html = self.client.get(reverse('gt-design-page', args=[page.path]))
        self.assertContains(html, 'data-lov="sl.names"')
        data = {'name': 'one', 'price': '1', 'category': self.food.pk}
        self.assertEqual(self.client.post(url, {**data, 'name': 'nope'},
                                          content_type='application/json')
                         .status_code, 400)
        response = self.client.post(url, data, content_type='application/json')
        self.assertEqual(response.status_code, 201, response.content)
        product = Product.objects.get(name='one')
        row = next(row for row in self.client.get(url, {'limit': 10}).json()['data']
                   if row['id'] == product.pk)
        self.assertEqual(row['name'], {'id': 'one', 'text': 'One'})
        detail = '%s%d/' % (url, product.pk)
        values = self.client.get(detail + 'get_values_for_update/').json()
        self.assertEqual((values['name'], values['name_display']),
                         ({'id': 'one', 'text': 'One'}, 'One'))
        self.assertEqual(self.client.patch(
            detail, {'name': 'zzz'}, content_type='application/json').status_code, 400)
        # A value the row has and the list has no more is kept.
        Product.objects.filter(pk=product.pk).update(name='gone')
        self.assertEqual(self.client.patch(
            detail, {'name': 'gone', 'price': '2'},
            content_type='application/json').status_code, 200)

    def test_not_in_a_grid(self):
        errors = self.errors(design(node('interactive_grid', 'grid', {
            'model': 'demoapp.Product', 'columns': ['name', 'price'],
            'editable': ['name', 'price'],
            'widgets': {'name': 'LOVSelect'},
            'widget_options': {'name': {'lov': 'sl.names'}}})))
        self.assertTrue(any('widgets' in error for error in errors), errors)


class PermissionTests(TestCase):
    def test_the_permission_of_the_global_ones(self):
        self.assertTrue(Permission.objects.filter(
            codename='change_global_lov').exists())


class StoredLovScreenTests(LovBase):
    def setUp(self):
        super().setUp()
        self.user = grant(self.user, *['djgentelella.%s_listofvalues' % name for name in
                                       ('view', 'add', 'change', 'delete')])
        self.client.force_login(self.user)

    def open(self, name, *args, host='a.example', data=None, **kwargs):
        method = self.client.get if data is None else self.client.post
        return method(reverse(name, args=args), data, HTTP_HOST=host, **kwargs)

    def data(self, *rows, **fields):
        found = {'name': 'sl.new', 'label': 'New', 'kind': 'static', 'enabled': 'on',
                 'login_required': 'on', 'page_size': '20', 'entries-TOTAL_FORMS':
                 str(len(rows)), 'entries-INITIAL_FORMS': '0', **fields}
        for index, row in enumerate(rows):
            found.update({'entries-%d-%s' % (index, key): value
                          for key, value in row.items()})
        return found

    def test_a_long_one_is_edited_as_json(self):
        row = self.lov(site=self.site_a, entries=entries(
            *['v%d' % index for index in range(400)]))
        self.assertContains(self.open('gt_lovs_edit', row.pk), 'name="long-entries"')
        data = {**self.data(name='sl.x'), 'long-entries': json.dumps(entries('k'))}
        self.assertEqual(self.open('gt_lovs_edit', row.pk, data=data).status_code, 302)
        row.refresh_from_db()
        self.assertEqual(row.entries, entries('k'))
        self.assertNotContains(self.open('gt_lovs_edit', row.pk), 'long-entries')

    def test_make_and_edit_one(self):
        response = self.open('gt_lovs_add', data=self.data(
            {'value': 'cr', 'label': 'Costa Rica', 'enabled': 'on'},
            {'value': 'pa', 'label': 'Panamá'}, {}))
        row = ListOfValues.objects.get()
        self.assertEqual(response.status_code, 302)
        self.assertEqual((row.site, row.updated_by), (self.site_a, self.user))
        self.assertEqual(row.entries, [
            {'value': 'cr', 'label': 'Costa Rica'},
            {'value': 'pa', 'label': 'Panamá', 'enabled': False}])
        self.assertContains(self.open('gt_lovs_edit', row.pk), 'Costa Rica')
        self.assertContains(self.open('gt_lovs'), 'sl.new')

    def test_what_it_refuses(self):
        self.lov('sl.new', self.site_a)
        for data in (self.data(), self.data(name='a/b'), self.data(name='sl.fixed'),
                     self.data(name='x', perms='nope'),
                     self.data(name='x', source='[]'),
                     self.data(name='x', perms='["demoapp.view_product"]'),
                     self.data({'value': 'x', 'label': ''}, name='x'),
                     self.data({'value': 'x', 'label': 'X'},
                               {'value': 'x', 'label': 'Y'}, name='x')):
            self.assertEqual(self.open('gt_lovs_add', data=data).status_code, 200, data)
        self.assertEqual(ListOfValues.objects.count(), 1)

    def test_only_those_of_the_site(self):
        other, shared = self.lov('sl.b', self.site_b), self.lov('sl.g')
        for row in (other, shared):
            self.assertEqual(self.open('gt_lovs_edit', row.pk).status_code, 404)
            self.assertEqual(self.open('gt_lovs_delete', row.pk, data={}).status_code,
                             404)
        page = self.open('gt_lovs')
        self.assertContains(page, 'sl.g')
        self.assertNotContains(page, 'sl.b')
        self.assertNotIn('sl.g', self.open('gt_lovs_export').content.decode())

    @override_settings(SITE_ID=None)
    def test_the_global_ones(self):
        shared = self.lov('sl.g')
        host = {'host': 'nowhere.example'}
        self.assertEqual(self.open('gt_lovs_edit', shared.pk, **host).status_code, 403)
        self.assertEqual(self.open('gt_lovs_add', data=self.data(), **host)
                         .status_code, 403)
        grant(self.user, 'djgentelella.change_global_lov')
        self.assertEqual(self.open('gt_lovs_edit', shared.pk, **host).status_code, 200)

    def test_the_permissions(self):
        row = self.lov(site=self.site_a)
        self.user.user_permissions.clear()
        for name, args, data in (('gt_lovs', (), None), ('gt_lovs_add', (), None),
                                 ('gt_lovs_edit', (row.pk,), None),
                                 ('gt_lovs_delete', (row.pk,), {}),
                                 ('gt_lovs_export', (), None),
                                 ('gt_lovs_import', (), {})):
            self.assertEqual(self.open(name, *args, data=data).status_code, 403, name)
        self.client.logout()
        self.assertEqual(self.open('gt_lovs').status_code, 302)

    def test_there_and_back(self):
        self.lov(site=self.site_a)
        body = self.open('gt_lovs_export').content
        upload = SimpleUploadedFile('l.json', body)
        self.open('gt_lovs_import', host='b.example', data={'file': upload,
                                                            'dry_run': '1'})
        self.assertFalse(ListOfValues.objects.filter(site=self.site_b).exists())
        upload = SimpleUploadedFile('l.json', body)
        self.open('gt_lovs_import', host='b.example', data={'file': upload})
        self.assertEqual(export_lovs(self.site_b), export_lovs(self.site_a))
        for bad in (b'{', b'[' * 100000, b'[{"name": "a/b"}]', b'{}', b'\xff'):
            self.assertEqual(self.open('gt_lovs_import', data={
                'file': SimpleUploadedFile('l.json', bad)}).status_code, 302)
        self.assertEqual(ListOfValues.objects.count(), 2)

    def test_the_commands(self):
        self.lov(site=self.site_a)
        out = StringIO()
        call_command('gtlovs_export', site=self.site_a.pk, stdout=out)
        with tempfile.NamedTemporaryFile('w', suffix='.json') as file:
            file.write(out.getvalue())
            file.flush()
            call_command('gtlovs_import', file.name, site=self.site_b.pk, dry_run=True,
                         stdout=StringIO())
            self.assertEqual(export_lovs(self.site_b), [])
            call_command('gtlovs_import', file.name, site=self.site_b.pk,
                         stdout=StringIO())
            with self.assertRaises(CommandError):
                call_command('gtlovs_import', file.name, site=99999)
        self.assertEqual(export_lovs(self.site_b), export_lovs(self.site_a))
        with self.assertRaises(CommandError):
            call_command('gtlovs_import', '/does/not/exist')

    def test_the_admin(self):
        self.client.force_login(User.objects.create_superuser('root'))
        self.assertEqual(self.client.get(reverse(
            'admin:djgentelella_listofvalues_changelist')).status_code, 200)
        data = {'name': 'a/b', 'kind': 'static', 'entries': '[]', 'source': '{}',
                'depends_on': '[]', 'perms': '[]', 'page_size': '20', 'enabled': 'on'}
        url = reverse('admin:djgentelella_listofvalues_add')
        self.assertEqual(self.client.post(url, data).status_code, 200)
        self.assertEqual(self.client.post(url, {**data, 'name': 'ab'}).status_code, 302)
        self.assertEqual(ListOfValues.objects.get().name, 'ab')
