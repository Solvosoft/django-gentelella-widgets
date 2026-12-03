"""What the review of 0.9.0 found: each of these failed before its fix."""

import json
from types import SimpleNamespace
from unittest import mock

from django import forms
from django.apps.registry import Apps
from django.contrib.sites.models import Site
from django.db import connection, models
from django.test import (
    RequestFactory,
    TransactionTestCase,
    override_settings,
)
from rest_framework import serializers
from rest_framework.test import APIRequestFactory, force_authenticate

from demoapp.models import Department, NewHire, Product, ProductCategory
from djgentelella.designs.builds import StatBuild
from djgentelella.designs.exposure import expose
from djgentelella.designs.pipeline import register_process, unregister_process
from djgentelella.designs.refresh import region_html_view_for
from djgentelella.fields.lov import LOVChoiceField
from djgentelella.forms.dynamic import When
from djgentelella.forms.dynamic_server import DynamicActionsSerializerMixin
from djgentelella.forms.forms import GTForm
from djgentelella.history.api import HistoryViewSet
from djgentelella.serializers.lov import LOVSerializerField
from djgentelella.tests import Scoped_Test
from djgentelella.tests.Designs_Test import design, node
from djgentelella.tests.DesignsData_Test import DataDesignTestCase, grant
from djgentelella.views.select2autocomplete import BaseSelect2View, lookup_queryset

SCOPES = {**Scoped_Test.SETTINGS, 'GT_SCOPE_RESOLVER': None}
MIDDLEWARE = [
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'djgentelella.scoped.ScopeMiddleware']


class Cleared(models.Model):
    flag = models.CharField(max_length=5)
    number = models.IntegerField(default=3, blank=True)
    text = models.CharField(max_length=9, default='x', blank=True)
    on = models.BooleanField(default=True)

    class Meta:
        app_label = 'demoapp'
        # Not one of the project: others go through all of them.
        apps = Apps()


RULES = [When('flag').equals('no').hide('number', clear=True),
         When('flag').equals('no').hide('on', clear=True),
         When('flag').equals('no').hide('text', clear=True)]


class ClearedSerializer(DynamicActionsSerializerMixin, serializers.ModelSerializer):
    dynamic_actions = RULES

    class Meta:
        model = Cleared
        fields = ['flag', 'number', 'text', 'on']


class ClearedForm(GTForm, forms.ModelForm):
    dynamic_actions = RULES
    dynamic_actions_server = True

    class Meta:
        model = Cleared
        fields = ['flag', 'number', 'text', 'on']


class ClearedTests(TransactionTestCase):
    def setUp(self):
        with connection.schema_editor() as editor:
            editor.create_model(Cleared)

    def tearDown(self):
        with connection.schema_editor() as editor:
            editor.delete_model(Cleared)

    def assertCleared(self, row):
        row.refresh_from_db()
        self.assertEqual((row.number, row.text, row.on), (3, '', False))

    def test_a_serializer(self):
        found = ClearedSerializer(data={'flag': 'no', 'number': 5, 'text': 'q'})
        self.assertTrue(found.is_valid(), found.errors)
        self.assertCleared(found.save())

    def test_a_form_with_the_fields_sent(self):
        form = ClearedForm({'flag': 'no', 'number': '5', 'text': 'q', 'on': 'on'})
        self.assertTrue(form.is_valid(), form.errors)
        self.assertCleared(form.save())

    def test_a_form_without_them(self):
        row = Cleared.objects.create(flag='yes', number=7, text='old')
        form = ClearedForm({'flag': 'no'}, instance=row)
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        self.assertCleared(row)


class LookupInputTests(DataDesignTestCase):
    class Lookup(BaseSelect2View):
        model = Product
        fields = ['name']

    def view(self, query, **attrs):
        view = type('V', (self.Lookup,), attrs)
        return view.as_view({'get': 'list'})(APIRequestFactory().get('/', query))

    def test_numbers_no_column_holds(self):
        for value in ('+99999999999999999999', '9_999_999_999_999_999_999_999',
                      '-' + '9' * 30, 'abc'):
            response = self.view({'cat': value}, depends_fields={'cat': 'category_id'})
            self.assertEqual((response.status_code, response.data['results']),
                             (200, []), value)

    def test_what_is_selected(self):
        for value in ('abc', '9' * 30, '%d,abc' % Product.objects.first().pk):
            response = self.view({'selected': value}, exclude_selected=True)
            self.assertEqual(response.status_code, 200, value)

    def test_many_terms(self):
        self.assertEqual(self.view({'term': ','.join('a' * 1100)}).status_code, 200)

    def test_a_text_of_many_digits(self):
        Product.objects.filter(pk=self.apple.pk).update(name='1234567890123456789')
        view = type('V', (self.Lookup,), {'depends_fields': {'cat': 'name'}})
        request = RequestFactory().get('/')
        request.user = self.user
        found = lookup_queryset(view, request, {'cat': '1234567890123456789'})
        self.assertEqual(found.get(), self.apple)


class HistoryInputTests(DataDesignTestCase):
    def status(self, query):
        request = APIRequestFactory().get('/', query)
        force_authenticate(request, grant(self.user, 'admin.view_logentry'))
        return HistoryViewSet.as_view({'get': 'list'})(request).status_code

    def test_a_path_too_deep(self):
        self.assertEqual(self.status({'extra': json.dumps(
            {'__'.join(['a'] * 900): 1})}), 200)

    def test_an_id_that_is_not(self):
        with override_settings(GT_HISTORY_ALLOWED_MODELS=['demoapp.product']):
            for pk in ('x', 'x\0', '9' * 30, '-1'):
                self.assertEqual(self.status({
                    'related_contenttype': 'demoapp.product', 'related_id': pk}), 200)


class LovParentTests(DataDesignTestCase):
    def lov(self, seen):
        return SimpleNamespace(
            depends_on=['category'], has_permission=lambda request: True,
            contains=lambda value, parents, request: seen.append(parents) or True)

    def test_a_serializer_reads_the_parent_it_does_not_write(self):
        class Row(serializers.Serializer):
            status = LOVSerializerField('x')

        seen = []
        with mock.patch.object(LOVSerializerField, 'get_lov',
                               return_value=self.lov(seen)):
            Row(self.apple, data={'status': 'q', 'category': 999}).is_valid()
        self.assertEqual(seen, [{'category': self.apple.category_id}])

    def test_a_form_too(self):
        field = LOVChoiceField('x')
        form = SimpleNamespace(
            is_bound=True, fields={}, data={'category': 999}, instance=self.apple,
            add_prefix=lambda name: name)
        with mock.patch.object(LOVChoiceField, '_form', return_value=form), \
                mock.patch.object(LOVChoiceField, 'lov', self.lov([]), create=True):
            self.assertEqual(str(field.parent_values()['category']),
                             str(self.apple.category_id))


class RegionParentTests(DataDesignTestCase):
    def test_no_perms_declared_is_a_403(self):
        build = StatBuild('s', 'stat', title='P', model=Product,
                          perms=['demoapp.view_product'])
        build.parent_model, build.parent_perms = ProductCategory, []
        request = RequestFactory().get('/')
        request.user = grant(self.user, 'demoapp.view_product')
        view = region_html_view_for(build, perms=['demoapp.view_product'], parent='cat')
        self.assertEqual(view.as_view()(request, cat=self.food.pk).status_code, 403)


@override_settings(**SCOPES, ALLOWED_HOSTS=['*'], MIDDLEWARE=MIDDLEWARE)
class InlineButtonScopeTests(DataDesignTestCase):
    def test_a_button_on_the_rows_of_a_parent_of_every_site(self):
        Scoped_Test.ROLES.clear()
        self.addCleanup(Scoped_Test.ROLES.clear)
        expose(Department, site_field='site')
        expose(NewHire)
        self.addCleanup(expose, Department)
        site = Site.objects.create(domain='a.example', name='A')
        Site.objects.clear_cache()
        self.addCleanup(Site.objects.clear_cache)
        Scoped_Test.ROLES[self.user.username, 'A', '*'] = True
        self.client.force_login(self.user)
        ran = []
        register_process('review.x', lambda ctx: ran.append(ctx.instance.pk),
                         kind='process')
        self.addCleanup(unregister_process, 'review.x')
        page = self.publish(design(
            node('inline_object_management', 'hires', {
                'model': 'demoapp.NewHire', 'form': 'f', 'parent_field': 'department',
                'list_fields': ['name'],
                'row_buttons': [{'key': 'a', 'label': 'B', 'kind': 'process',
                                 'target': 'review.x'}]}),
            forms={'f': {'model': 'demoapp.NewHire', 'fields': ['name']}},
            parent={'model': 'demoapp.Department'}), path='inl')
        for owner, status in ((None, 403), (site, 200)):
            parent = Department.objects.create(name='D', site=owner)
            row = NewHire.objects.create(name='X', email='a@b.co', department=parent,
                                         start_date='2024-01-01')
            url = self.api(page, 'hires', '%d/' % parent.pk)
            headers = {'host': 'a.example'}
            listed = self.client.get(url, headers=headers).json()['data'][0]
            self.assertIs(listed['actions']['button_a'], owner is not None)
            self.assertEqual(self.client.post(
                '%s%d/run/a/' % (url, row.pk), headers=headers).status_code, status)
        self.assertEqual(ran, [row.pk])
