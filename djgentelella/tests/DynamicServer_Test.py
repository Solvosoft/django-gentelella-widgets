"""Dynamic actions checked on the server, in the documents, and regions drawn
again (E5)."""

import json
from types import SimpleNamespace

from django import forms
from django.contrib.auth.models import AnonymousUser, Permission, User
from django.contrib.sites.models import Site
from django.http import HttpResponse, QueryDict
from django.test import RequestFactory, SimpleTestCase, TestCase
from django.urls import reverse
from rest_framework import serializers

from demoapp.models import Product, ProductCategory
from djgentelella.designs import publishing
from djgentelella.designs.builds import StatBuild
from djgentelella.designs.jsonschema import validate
from djgentelella.designs.pipeline import register_process, unregister_process
from djgentelella.designs.refresh import region_html_view_for
from djgentelella.forms.dynamic import When
from djgentelella.forms.dynamic_server import (
    RULES_SCHEMA,
    DynamicActionsSerializerMixin,
    condition_holds,
    field_states,
    rule_errors,
)
from djgentelella.forms.forms import GTForm
from djgentelella.tests.Designs_Test import design, node
from djgentelella.tests.DesignsData_Test import DataDesignTestCase, grant


def rule(when, trigger, *actions, **extra):
    return {'when': when, 'trigger': trigger, 'actions': list(actions), **extra}


def act(action, *fields, **extra):
    return {'action': action, 'fields': list(fields), **extra}


COMPANY = rule(['kind'], 'equals', act('show', 'tax'), act('require', 'tax'),
               value='company')


class StatesTests(SimpleTestCase):
    def test_the_conditions(self):
        for trigger, expected, value, holds in (
                ('equals', 'a', 'a', True), ('equals', 1, '1', True),
                ('equals', True, 'true', True), ('equals', True, False, False),
                ('equals', 'a', ['a', 'b'], True), ('equals', None, '', True),
                ('not_equals', 'a', 'b', True), ('in', ['a', 'b'], 'b', True),
                ('in', [], 'b', False), ('gt', 3, '3,5', True), ('gt', 3, '', False),
                ('gt', 3, 'x', False), ('gt', 3, True, False), ('lt', 3, '2.9', True),
                ('gt', 3, 'nan', False), ('is_empty', None, [], True),
                ('is_empty', None, False, True), ('is_empty', None, 0, False),
                ('is_checked', None, True, True), ('is_checked', None, 'x', False),
                ('other', None, 1, False)):
            self.assertEqual(condition_holds(trigger, expected, value), holds,
                             (trigger, expected, value))

    def states(self, rules, values, kept=None, names=('kind', 'tax', 'x', 'y')):
        return field_states(rules, values, kept or {}, names)

    def test_a_condition_and_its_inverse(self):
        self.assertEqual(self.states([COMPANY], {'kind': 'company'})['tax'],
                         {'hidden': False, 'clear': False, 'required': True})
        self.assertEqual(self.states([COMPANY], {'kind': 'x'})['tax'],
                         {'hidden': True, 'clear': False, 'required': False})

    def test_the_last_rule_wins(self):
        rules = [COMPANY, rule(['x'], 'is_empty', act('hide', 'tax'))]
        self.assertTrue(self.states(rules, {'kind': 'company'})['tax']['hidden'])
        self.assertFalse(self.states(rules, {'kind': 'company', 'x': '1'})
                         ['tax']['hidden'])

    def test_a_hidden_field_counts_with_what_it_keeps(self):
        rules = [rule(['kind'], 'equals', act('show', 'x'), value='company'),
                 rule(['x'], 'equals', act('show', 'y'), value='yes')]
        values = {'kind': 'person', 'x': 'yes'}
        self.assertTrue(self.states(rules, values)['y']['hidden'])
        self.assertFalse(self.states(rules, values, {'x': 'yes'})['y']['hidden'])
        # In any order of the rules.
        self.assertTrue(self.states(rules[::-1], values)['y']['hidden'])

    def test_a_loop_ends(self):
        rules = [rule(['x'], 'is_empty', act('hide', 'y')),
                 rule(['y'], 'is_empty', act('show', 'x'))]
        self.states(rules, {'x': '1', 'y': '1'}, {'x': '', 'y': ''})

    def test_a_field_that_is_not_there_leaves_the_rule_out(self):
        self.assertEqual(self.states([COMPANY], {'kind': 'company'},
                                     names=('tax',)), {})
        self.assertEqual(self.states([COMPANY], {'kind': 'company'},
                                     names=('kind',)), {})

    def test_the_wildcard(self):
        states = self.states([rule(['kind'], 'equals', act('disable', '*'),
                                   value='x')], {'kind': 'x'})
        self.assertEqual(sorted(states), ['tax', 'x', 'y'])
        self.assertTrue(states['x']['disabled'])

    def test_rules_as_data(self):
        for data in (COMPANY, rule(['x'], 'in', act('hide', 'y', clear=True),
                                   value=['a']),
                     rule(['x'], 'changes', act('set_value', 'y', value=None),
                          act('refresh', 'tax')),
                     rule(['x'], 'changes', act('set_value', 'y', **{'from': 'tax'})),
                     rule([], 'on_load', act('enable', 'y'))):
            self.assertEqual(When.from_data(data).data(), data)
            self.assertEqual(validate([data], RULES_SCHEMA, '$'), [])
        for data in (rule(['x'], 'equals', act('show', 'y')),
                     rule(['x'], 'in', act('show', 'y'), value='a'),
                     rule(['x'], 'gt', act('show', 'y'), value='a'),
                     rule([], 'changes', act('show', 'y')),
                     rule(['x'], 'nope', act('show', 'y')),
                     rule(['x'], 'changes', act('call', 'y')),
                     rule(['x'], 'changes', act('set_value', 'y', 'tax', value=1)),
                     rule(['x'], 'changes', act('set_value', 'y')),
                     rule(['x'], 'changes', act('set_value', 'y', value=1,
                                                **{'from': 'tax'}))):
            with self.assertRaises((TypeError, ValueError), msg=data):
                When.from_data(data)

    def test_what_a_document_may_not_say(self):
        names = ['kind', 'tax', 'x', 'y']

        def wrong(*rules):
            return rule_errors(list(rules), names, lambda name: name == 'tax')

        self.assertEqual(wrong(COMPANY), [])
        for bad in (rule(['nope'], 'changes', act('refresh', 'x')),
                    rule(['x'], 'is_empty', act('hide', 'nope')),
                    rule(['x'], 'is_empty', act('hide', 'y'), act('require', 'y')),
                    rule(['x'], 'is_empty', act('hide', 'y', clear=True)),
                    rule(['x'], 'is_empty', act('show', 'tax', clear=True)),
                    rule(['x'], 'is_empty', act('hide', '*', clear=True)),
                    rule(['x'], 'changes', act('set_value', 'y', **{'from': 'z'}))):
            self.assertTrue(wrong(bad), bad)
        self.assertEqual(wrong(rule(['x'], 'is_empty',
                                    act('hide', 'tax', clear=True))), [])
        a = rule(['x'], 'changes', act('set_value', 'y', value=1))
        b = rule(['y'], 'changes', act('set_value', 'x', value=1))
        self.assertTrue(wrong(a, b))
        self.assertTrue(wrong(rule(['x'], 'changes', act('set_value', 'x', value=1))))
        for action in ('call', 'confirm', 'add_class'):
            self.assertTrue(validate([rule(['x'], 'changes', act(action, 'y'))],
                                     RULES_SCHEMA, '$'))


class CompanyForm(GTForm, forms.Form):
    kind = forms.CharField()
    tax = forms.CharField(required=False)
    note = forms.CharField()

    dynamic_actions = [COMPANY, rule(['kind'], 'equals', act('hide', 'note'),
                                     value='quiet')]
    dynamic_actions_server = True


class FormServerTests(SimpleTestCase):
    def form(self, initial=None, **data):
        return CompanyForm(data, initial=initial)

    def test_required(self):
        form = self.form(kind='company', note='n')
        self.assertEqual(list(form.errors), ['tax'])
        self.assertTrue(self.form(kind='company', note='n', tax='1').is_valid())
        self.assertFalse(form.fields['tax'].required)

    def test_what_is_hidden_is_dropped_and_not_asked_for(self):
        form = self.form(kind='quiet', tax='sent', note='sent',
                         initial={'tax': 'kept'})
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data['tax'], 'kept')
        self.assertEqual(form.cleaned_data['note'], '')
        self.assertFalse(form.fields['note'].disabled)
        self.assertNotIn('disabled', str(form['note']))

    def test_nothing_without_asking_for_it(self):
        class Plain(CompanyForm):
            dynamic_actions_server = False

        form = Plain({'kind': 'x', 'tax': 'sent', 'note': 'n'})
        self.assertTrue(form.is_valid())
        self.assertEqual(form.cleaned_data['tax'], 'sent')

    def test_rules_as_dicts_reach_the_page(self):
        self.assertIn('data-gt-dynamic', str(CompanyForm()))

    def test_clearing(self):
        class Clear(CompanyForm):
            dynamic_actions = [rule(['kind'], 'equals',
                                    act('hide', 'tax', clear=True), value='x')]

        form = Clear({'kind': 'x', 'tax': 'sent', 'note': 'n'},
                     initial={'tax': 'old'})
        self.assertTrue(form.is_valid())
        self.assertEqual(form.cleaned_data['tax'], '')


class ProductRulesForm(GTForm, forms.ModelForm):
    dynamic_actions_server = True
    dynamic_actions = [When('name').equals('free').hide('price', 'category')]

    class Meta:
        model = Product
        fields = ['name', 'price', 'category', 'description']


class ProductRulesSerializer(DynamicActionsSerializerMixin,
                             serializers.ModelSerializer):
    dynamic_actions = [
        rule(['name'], 'equals', act('hide', 'price'), value='free'),
        rule(['name'], 'equals', act('require', 'description'), value='told'),
        rule(['name'], 'equals', act('hide', 'description', clear=True), value='mute'),
    ]

    class Meta:
        model = Product
        fields = ['name', 'price', 'description']


class ModelServerTests(TestCase):
    def setUp(self):
        self.product = Product.objects.create(
            name='x', price=5, description='old',
            category=ProductCategory.objects.create(name='C'))

    def test_a_model_form(self):
        data = {'name': 'free', 'price': '99', 'category': ''}
        form = ProductRulesForm(data, instance=self.product)
        self.assertTrue(form.is_valid(), form.errors)
        product = form.save()
        product.refresh_from_db()
        self.assertEqual((product.name, product.price), ('free', 5))
        self.assertIsNotNone(product.category_id)
        form = ProductRulesForm(data)
        self.assertFalse(form.is_valid())
        self.assertEqual(list(form.errors), ['__all__'])

    def serializer(self, instance=None, **data):
        return ProductRulesSerializer(instance, data=data, partial=instance is not None)

    def test_a_serializer(self):
        found = self.serializer(self.product, name='free', price='99')
        self.assertTrue(found.is_valid(), found.errors)
        self.assertNotIn('price', found.validated_data)
        found = self.serializer(name='free', price='99')
        self.assertFalse(found.is_valid())
        self.assertEqual(list(found.errors), ['non_field_errors'])
        found = self.serializer(name='told', price='1')
        self.assertEqual(list(found.errors) if not found.is_valid() else [],
                         ['description'])
        self.assertTrue(self.serializer(name='told', price='1', description='d')
                        .is_valid())

    def test_a_value_as_its_field_reads_it(self):
        class Tax(DynamicActionsSerializerMixin, serializers.Serializer):
            dynamic_actions = [rule(['has'], 'is_checked', act('require', 'tax', 'ok')),
                               rule(['size'], 'equals', act('hide', 'tax'), value=1)]
            has = serializers.BooleanField(required=False)
            size = serializers.IntegerField(required=False)
            tax = serializers.CharField(required=False, allow_blank=True)
            ok = serializers.BooleanField(required=False)

        for has in (True, 'true', 1, 'on'):
            for rest, wrong in (({}, {'tax', 'ok'}), ({'tax': ' ', 'ok': False},
                                                      {'tax', 'ok'}),
                                ({'tax': 'x', 'ok': True}, set())):
                found = Tax(data={'has': has, **rest})
                found.is_valid()
                self.assertEqual(set(found.errors), wrong, (has, rest))
        for size in (1, '1', '01'):
            found = Tax(data={'size': size, 'tax': 'sent'})
            self.assertTrue(found.is_valid())
            self.assertNotIn('tax', found.validated_data)

    def test_what_drf_takes_for_one_not_sent(self):
        class Flags(DynamicActionsSerializerMixin, serializers.Serializer):
            dynamic_actions = [rule(['name'], 'equals', act('hide', 'on', 'many'),
                                    value='x')]
            name = serializers.CharField()
            on = serializers.BooleanField(default=True)
            many = serializers.ListField(child=serializers.CharField(), default=list)

        data = QueryDict('name=x&on=false&many=a&many=b')
        for instance in (SimpleNamespace(name='a', on=True, many=['z']), None):
            found = Flags(instance, data=data)
            self.assertTrue(found.is_valid(), found.errors)
            self.assertEqual(dict(found.validated_data), {'name': 'x'})

    def test_what_a_new_one_keeps_is_the_default_of_the_model(self):
        class Own(DynamicActionsSerializerMixin, serializers.ModelSerializer):
            dynamic_actions = [
                rule(['name'], 'equals', act('hide', 'status'), value='x'),
                rule(['status'], 'equals', act('require', 'description'),
                     value='draft')]

            class Meta:
                model = Product
                fields = ['name', 'status', 'description']

        found = Own(data={'name': 'x', 'status': 'active'})
        found.is_valid()
        self.assertEqual(list(found.errors), ['description'])

    def test_a_patch_reads_the_instance(self):
        self.product.name = 'told'
        self.product.save()
        self.assertTrue(self.serializer(self.product, price='3').is_valid())
        self.assertFalse(self.serializer(self.product, description='').is_valid())
        self.product.name = 'free'
        found = self.serializer(self.product, price='3')
        self.assertTrue(found.is_valid())
        self.assertEqual(found.validated_data, {})

    def test_clearing_and_no_dict(self):
        found = self.serializer(self.product, name='mute', description='sent')
        self.assertTrue(found.is_valid())
        self.assertEqual(found.validated_data['description'], '')
        self.assertFalse(ProductRulesSerializer(data=['x']).is_valid())

    def test_a_field_the_serializer_lost(self):
        found = self.serializer(self.product, price='3', name='free')
        found.fields.pop('name')
        self.assertTrue(found.is_valid())
        self.assertEqual(found.validated_data['price'], 3)


class DesignRulesTests(DataDesignTestCase):
    RULES = [rule(['status'], 'equals', act('hide', 'description'), value='draft'),
             rule(['status'], 'equals', act('require', 'description'), value='active')]

    def setUp(self):
        super().setUp()
        self.user = grant(self.user, *['demoapp.%s_product' % item for item in (
            'view', 'add', 'change', 'delete')])
        self.client.force_login(self.user)

    def document(self, rules=None, **props):
        found = design(node('object_management', 'list', {
            'model': 'demoapp.Product', 'form': 'main', 'list_fields': ['name'],
            'ordering': ['pk'], **props}))
        found['forms'] = {'main': {
            'model': 'demoapp.Product',
            'fields': ['name', 'price', 'status', 'description'],
            'dynamic_actions': self.RULES if rules is None else rules}}
        return found

    def test_what_publishing_refuses(self):
        self.assertEqual(self.errors(self.document()), [])
        for bad in ('x', [{}], [rule(['nope'], 'is_empty', act('hide', 'price'))],
                    [rule(['name'], 'is_empty', act('hide', 'price', clear=True))],
                    [rule(['name'], 'changes', act('call', 'price'))],
                    [rule(['name'], 'equals', act('hide', 'price'))]):
            errors = self.errors(self.document(bad))
            self.assertTrue(any('dynamic_actions' in error for error in errors),
                            (bad, errors))

    def test_the_page_and_the_api(self):
        page = self.publish(self.document())
        html = self.client.get(reverse('gt-design-page', args=[page.path]))
        self.assertContains(html, 'data-gt-dynamic-prefix="list_create"')
        self.assertContains(html, 'data-gt-dynamic-prefix="list_update"')
        url = self.api(page, 'list')
        data = {'name': 'new', 'price': '1', 'status': 'active'}
        response = self.client.post(url, data, content_type='application/json')
        self.assertEqual(response.status_code, 400)
        self.assertIn('description', response.json())
        response = self.client.post(
            url, {**data, 'status': 'draft', 'description': 'sent'},
            content_type='application/json')
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(Product.objects.get(name='new').description, '')

    def test_a_column_the_request_does_not_see_governs_nothing(self):
        page = self.publish(self.document(
            [rule(['status'], 'equals', act('hide', 'price'), value='draft')],
            list_fields=['name', 'status'],
            column_conditions={'status': {'perm': 'demoapp.delete_productcategory'}}))
        html = self.client.get(reverse('gt-design-page', args=[page.path])).content
        update = html.decode().split('list_update')
        self.assertTrue(update)
        self.client.patch('%s%d/' % (self.api(page, 'list'), self.bread.pk),
                          {'status': 'draft', 'price': '77'},
                          content_type='application/json')
        self.bread.refresh_from_db()
        self.assertEqual(self.bread.price, 77)

    def test_a_grid_takes_none(self):
        errors = self.errors(design(node('interactive_grid', 'g', {
            'model': 'demoapp.Product', 'columns': ['name'],
            'dynamic_actions': self.RULES})))
        self.assertTrue(any('dynamic_actions' in error for error in errors))


class RefreshTests(DataDesignTestCase):
    def setUp(self):
        super().setUp()
        self.user = grant(self.user, 'demoapp.view_product')
        self.client.force_login(self.user)

    def document(self, refresh=None, stat=None, **meta):
        stat = {**node('stat', 'total', {'model': 'demoapp.Product',
                                         'title': 'Secret'}), **(stat or {})}
        found = design(stat, node('cards', 'list', {
            'model': 'demoapp.Product', 'title_field': 'name'}),
            node('html', 'plain', {'html': 'x'}), **meta)
        if refresh is not None:
            found['root'].setdefault('props', {})['refresh'] = refresh
        return found

    def html(self, page, node_id='total', method='get', **params):
        url = reverse('gt-design-endpoint', kwargs={
            'page_id': page.pk, 'node_id': node_id, 'rest': '_html/'})
        return getattr(self.client, method)(url, params)

    def test_what_publishing_refuses(self):
        good = [{'on': 'saved', 'node': 'list', 'nodes': ['total']},
                {'on': 'event', 'name': 'shop:loaded', 'nodes': ['list']},
                {'every': 60, 'nodes': ['total']}]
        self.assertEqual(self.errors(self.document(good)), [])
        for bad in ({'nodes': ['total']}, {'every': 5, 'nodes': ['total']},
                    {'every': 60, 'on': 'saved', 'node': 'list', 'nodes': ['total']},
                    {'every': 60, 'nodes': ['nope']}, {'every': 60, 'nodes': ['plain']},
                    {'on': 'saved', 'node': 'nope', 'nodes': ['total']},
                    {'on': 'event', 'nodes': ['total']},
                    {'on': 'event', 'name': 'Bad name', 'nodes': ['total']},
                    {'on': 'click', 'nodes': ['total']}, {'every': 60, 'nodes': []},
                    {'every': 60, 'nodes': ['total'], 'js': 'x'}):
            self.assertTrue(self.errors(self.document([bad])), bad)

    def test_the_html_of_a_node(self):
        page = self.publish(self.document())
        response = self.html(page)
        self.assertEqual(response.status_code, 200)
        self.assertIn('data-gtdesign="total"', response.json()['html'])
        self.assertIn('>3<', response.json()['html'].replace(' ', ''))
        self.assertEqual(response['Cache-Control'], 'no-store')
        self.assertEqual(self.html(page, 'plain').status_code, 404)
        self.assertEqual(self.html(page, 'nope').status_code, 404)
        self.assertEqual(self.html(page, method='post').status_code, 403)

    def test_the_rules_of_the_page(self):
        page = self.publish(self.document())
        self.client.logout()
        response = self.html(page)
        self.assertEqual(response.status_code, 403)
        self.assertNotIn('Secret', response.content.decode())
        self.client.force_login(User.objects.create_user('none'))
        response = self.html(page)
        self.assertNotIn('>3<', response.content.decode().replace(' ', ''))
        page.is_published = False
        page.save()
        self.assertEqual(self.html(page).status_code, 404)

    def test_a_page_of_another_site(self):
        site = Site.objects.create(domain='far.example', name='far')
        page = self.publish(self.document(), site=site)
        self.assertEqual(self.html(page).status_code, 404)

    def test_the_condition_of_the_node(self):
        page = self.publish(self.document(stat={
            'meta': {'condition': {'perm': 'demoapp.delete_product'}}}))
        response = self.html(page)
        self.assertEqual(response.status_code, 403)
        self.assertNotIn('Secret', response.content.decode())

    def test_what_guards_the_page_guards_its_parts(self):
        ran = []

        def guard(ctx):
            ran.append(1)
            if ctx.user.username == 'ana':
                ctx.add_error(None, 'no')

        register_process('tests_refresh.guard', guard, kind='validation')
        self.addCleanup(unregister_process, 'tests_refresh.guard')
        document = self.document()
        document['root'].setdefault('props', {})['pipeline'] = {
            'before_render': {'steps': [{'name': 'tests_refresh.guard'}]}}
        page = self.publish(document)
        self.assertEqual(self.html(page).status_code, 403)
        self.client.force_login(grant(User.objects.create_user('eva'),
                                      'demoapp.view_product'))
        self.assertEqual(self.html(page).status_code, 200)
        self.assertEqual(len(ran), 2)

    def test_a_page_about_one_object(self):
        page = self.publish(self.document(
            parent={'model': 'demoapp.ProductCategory'}))
        self.assertEqual(self.html(page).status_code, 404)
        self.assertEqual(self.html(page, parent=self.food.pk).status_code, 403)
        self.user.user_permissions.add(Permission.objects.get(
            codename='view_productcategory'))
        self.assertEqual(self.html(page, parent=self.food.pk).status_code, 200)
        self.assertEqual(self.html(page, parent=99999).status_code, 404)
        self.assertEqual(self.html(page, parent='x').status_code, 404)

    def test_the_rules_in_the_page(self):
        page = self.publish(self.document([{'every': 60, 'nodes': ['total']}]))
        html = self.client.get(reverse('gt-design-page', args=[page.path]))
        self.assertContains(html, 'gt-refresh-rules')
        self.assertContains(html, 'designs/refresh.js')
        self.assertContains(html, 'data-gt-refresh=')
        plain = self.publish(self.document(), path='plain')
        html = self.client.get(reverse('gt-design-page', args=[plain.path]))
        self.assertNotContains(html, 'gt-refresh')

    def test_without_a_page(self):
        build = StatBuild('s', 'stat', title='Products', model=Product,
                          perms=['demoapp.view_product'])

        def call(user, view, method='get', **kwargs):
            request = getattr(RequestFactory(), method)('/')
            request.user = user
            return view.as_view()(request, **kwargs)

        view = region_html_view_for(build, perms=['demoapp.view_product'])
        response = call(self.user, view)
        self.assertEqual(response.status_code, 200)
        self.assertIn('Products', json.loads(response.content)['html'])
        self.assertIsInstance(response, HttpResponse)
        none = User.objects.create_user('none')
        for user, found, method in ((none, view, 'get'), (AnonymousUser(), view, 'get'),
                                    (self.user, view, 'post'),
                                    (self.user, region_html_view_for(build, perms=[]),
                                     'get')):
            self.assertEqual(call(user, found, method).status_code, 403)
        build.parent_model, build.parent_perms = ProductCategory, [
            'demoapp.view_productcategory']
        inline = region_html_view_for(build, perms=['demoapp.view_product'],
                                      parent='cat')
        self.assertEqual(call(self.user, inline, cat=self.food.pk).status_code, 403)
        user = grant(self.user, 'demoapp.view_productcategory')
        self.assertEqual(call(user, inline, cat=self.food.pk).status_code, 200)
        self.assertEqual(call(user, inline, cat=99999).status_code, 404)
        with self.assertRaises(ValueError):
            region_html_view_for(StatBuild('s', 'chart'), perms=[])

    def test_publishing_keeps_the_rules(self):
        rules = [{'every': 60, 'nodes': ['total']}]
        page = self.publish(self.document(rules))
        data = publishing.export_page(page)
        self.assertEqual(data['document']['root']['props']['refresh'], rules)
