"""Buttons on each row (djgentelella.designs.row_buttons): tables, cards and
Kanban boards; what publishing refuses, what a row shows and what running one
checks again."""

import threading
from unittest import mock, skipUnless

from django.contrib.auth.models import Permission, User
from django.contrib.sites.models import Site
from django.db import connection
from django.test import RequestFactory, TestCase, TransactionTestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from rest_framework.permissions import IsAuthenticated
from rest_framework.test import APIRequestFactory, force_authenticate

from demoapp.models import Product, ProductCategory
from djgentelella.authorization import authorization
from djgentelella.designs import publishing, row_buttons
from djgentelella.designs.builds import RowButton, RowLink
from djgentelella.designs.pipeline import register_process, unregister_process
from djgentelella.designs.regions import CardsBuild, CardsViewSet
from djgentelella.designs.row_buttons import RowButtonsMixin
from djgentelella.objectmanagement import (
    AuthAllPermBaseObjectManagement,
    BaseInlineObjectManagement,
)
from djgentelella.permission_management import AllPermissionByAction
from djgentelella.serializers import DataTableSerializer
from djgentelella.tests.Designs_Test import design, node
from djgentelella.tests.DesignsData_Test import DataDesignTestCase, grant, load
from djgentelella.tests.FlowKanban_Test import KanbanBase, kanban

ran = []


@authorization('tests.rb.draft')
def is_draft(request, obj=None):
    return obj is not None and obj.status == 'draft'


def activate(ctx, **params):
    ran.append((ctx.instance.pk, params))
    ctx.instance.status = 'active'
    ctx.instance.save()


def refuse(ctx, **params):
    ctx.add_error(None, 'Not today')


def explode(ctx, **params):
    ctx.instance.name = 'changed'
    ctx.instance.save()
    raise RuntimeError('boom')


BUTTON = {'key': 'activate', 'label': 'Activate', 'kind': 'process',
          'target': 'tests_rb.activate', 'params': {'note': 'x'},
          'condition': {'auth': 'tests.rb.draft'}, 'confirm': 'Sure?'}
EDIT = {'key': 'edit', 'label': 'Edit', 'kind': 'link',
        'target': 'admin:auth_user_change'}


class Steps:
    def setUp(self):
        super().setUp()
        ran.clear()
        for name, function in (('activate', activate), ('refuse', refuse),
                               ('explode', explode)):
            register_process('tests_rb.' + name, function, kind='process', schema={
                'type': 'object', 'properties': {'note': {'type': 'string'}}})
            self.addCleanup(unregister_process, 'tests_rb.' + name)
        register_process('tests_rb.check', lambda ctx: None, kind='validation')
        self.addCleanup(unregister_process, 'tests_rb.check')


class CardsButtonsTests(Steps, DataDesignTestCase):
    def setUp(self):
        super().setUp()
        self.user = grant(self.user, 'demoapp.view_product', 'demoapp.change_product')
        self.client.force_login(self.user)

    def cards(self, **props):
        return design(node('cards', 'list', {
            'model': 'demoapp.Product', 'title_field': 'name', 'ordering': ['pk'],
            **props}))

    def run_button(self, page, pk, key='activate'):
        return self.client.post(self.api(page, 'list', '%s/run/%s/' % (pk, key)))

    def test_what_publishing_refuses(self):
        for change, where in (
                ({'kind': 'crud'}, 'kind'),
                ({'key': 'Bad key'}, 'key'),
                ({'target': 'tests_rb.nope'}, 'target'),
                ({'target': 'tests_rb.check'}, 'target'),
                ({'params': {'note': 3}}, 'params'),
                ({'condition': {'bad': 1}}, 'condition'),
                ({'perms': ['demoapp.nope_product']}, 'perms'),
                ({'extra': 1}, 'row_buttons[0]')):
            errors = self.errors(self.cards(row_buttons=[{**BUTTON, **change}]))
            self.assertTrue(any(where in error for error in errors), (change, errors))
        errors = self.errors(self.cards(row_buttons=[BUTTON, BUTTON]))
        self.assertTrue(any('repeated' in error for error in errors), errors)
        self.assertEqual(self.errors(self.cards(row_buttons=[BUTTON, EDIT])), [])

    def test_a_choice_that_is_gone_is_not_published(self):
        register_process('tests_rb.activate', activate, kind='process',
                         schema={'type': 'object', 'properties': {'note': {}}},
                         choices={'note': lambda request, site=None: ['y']})
        _page, errors = publishing.publish(self.cards(row_buttons=[BUTTON]), path='x')
        self.assertIn('row_buttons[0]', errors[0].path)

    def test_each_card_says_its_buttons(self):
        page = self.publish(self.cards(row_buttons=[BUTTON, EDIT]))
        cards = self.client.get(self.api(page, 'list')).json()['data']
        keys = {card['title']: [item['key'] for item in card['buttons']]
                for card in cards}
        self.assertEqual(keys, {'Apple': ['edit'], 'Bread': ['activate', 'edit'],
                                'Hammer': ['edit']})
        bread = next(card for card in cards if card['title'] == 'Bread')
        self.assertTrue(bread['buttons'][0]['url'].endswith(
            '/%d/run/activate/' % self.bread.pk))
        self.assertEqual(bread['buttons'][0]['confirm'], 'Sure?')

    def test_no_query_per_card(self):
        page = self.publish(self.cards(row_buttons=[BUTTON], page_size=50))
        counts = []
        self.client.get(self.api(page, 'list'))  # the caches of the page
        for _round in range(2):
            with CaptureQueriesContext(connection) as queries:
                self.client.get(self.api(page, 'list'))
            counts.append(len(queries))
            Product.objects.bulk_create([
                Product(name='N%d' % n, price=1, status='draft', category=self.food)
                for n in range(10)])
        self.assertEqual(counts[0], counts[1])

    def test_running_it(self):
        page = self.publish(self.cards(row_buttons=[BUTTON]))
        response = self.run_button(page, self.bread.pk)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()['refresh'], True)
        self.assertEqual(ran, [(self.bread.pk, {'note': 'x'})])
        self.bread.refresh_from_db()
        self.assertEqual(self.bread.status, 'active')
        # The condition the first run made false refuses the second.
        self.assertEqual(self.run_button(page, self.bread.pk).status_code, 403)
        self.assertEqual(len(ran), 1)

    def test_the_client_sends_no_params(self):
        page = self.publish(self.cards(row_buttons=[BUTTON]))
        url = self.api(page, 'list', '%s/run/activate/' % self.bread.pk)
        self.client.post(url, {'params': {'note': 'mine'}, 'note': 'mine'},
                         content_type='application/json')
        self.assertEqual(ran, [(self.bread.pk, {'note': 'x'})])

    def test_what_running_refuses(self):
        page = self.publish(self.cards(row_buttons=[BUTTON, EDIT]))
        for pk, key, status in ((self.apple.pk, 'activate', 403),
                                (999999, 'activate', 404), ('x', 'activate', 404),
                                (self.bread.pk, 'nope', 404),
                                (self.bread.pk, 'edit', 404)):
            self.assertEqual(self.run_button(page, pk, key).status_code, status,
                             (pk, key))
        url = self.api(page, 'list', '%s/run/activate/' % self.bread.pk)
        self.assertEqual(self.client.get(url).status_code, 405)
        self.user.user_permissions.remove(
            Permission.objects.get(codename='change_product'))
        self.assertEqual(self.run_button(page, self.bread.pk).status_code, 403)
        self.client.logout()
        self.assertIn(self.run_button(page, self.bread.pk).status_code, (302, 403))
        self.assertEqual(ran, [])

    def test_changing_a_row_without_seeing_the_list_is_not_enough(self):
        page = self.publish(self.cards(row_buttons=[BUTTON],
                                       perms=['demoapp.view_productcategory']))
        self.assertEqual(self.run_button(page, self.bread.pk).status_code, 403)
        self.assertEqual(ran, [])

    def test_csrf(self):
        page = self.publish(self.cards(row_buttons=[BUTTON]))
        client = self.client_class(enforce_csrf_checks=True)
        client.force_login(self.user)
        url = self.api(page, 'list', '%s/run/activate/' % self.bread.pk)
        self.assertEqual(client.post(url).status_code, 403)
        self.assertEqual(ran, [])

    def test_an_error_of_the_step_is_a_400_and_saves_nothing(self):
        page = self.publish(self.cards(row_buttons=[
            {**BUTTON, 'target': 'tests_rb.refuse'},
            {**BUTTON, 'key': 'explode', 'target': 'tests_rb.explode'}]))
        response = self.run_button(page, self.bread.pk)
        self.assertEqual(response.status_code, 400)
        self.assertIn('Not today', response.json()['detail'])
        with self.assertLogs('djgentelella.designs.pipeline', 'ERROR'):
            response = self.run_button(page, self.bread.pk, 'explode')
        self.assertEqual(response.status_code, 400)
        self.assertNotIn('boom', response.content.decode())
        self.bread.refresh_from_db()
        self.assertEqual(self.bread.name, 'Bread')

    def test_the_step_is_the_one_the_design_resolved(self):
        """A step the context of the project refuses does not run because the
        registry has it."""
        page = self.publish(self.cards(row_buttons=[BUTTON]))
        unregister_process('tests_rb.activate')
        response = self.run_button(page, self.bread.pk)
        self.assertNotEqual(response.status_code, 200)
        self.assertEqual(ran, [])

    def test_a_row_of_another_site(self):
        site = Site.objects.create(domain='other.test', name='other')
        build = CardsBuild('list', 'cards', model=Product, title_field='name',
                           source_fields=['name', 'status'], kinds={}, labels={},
                           row_buttons=[RowButton('activate', 'A',
                                                  target='tests_rb.activate')],
                           perms=['demoapp.view_product'])
        self.assertIsNotNone(site)

        class Generated(CardsViewSet):
            region_build = build
            permission_classes = (IsAuthenticated, AllPermissionByAction)
            # No entry for the button: as code written before it.
            perms = {'list': ['demoapp.view_product']}

        view = Generated.as_view({'post': 'run_row_button'})

        def call(user, pk):
            request = APIRequestFactory().post('/')
            force_authenticate(request, user)
            return view(request, pk=pk, key='activate').status_code

        user = User.objects.get(pk=self.user.pk)
        with mock.patch.object(Generated, 'rows_queryset_of', lambda self, pk:
                               Product.objects.filter(status='draft', pk=pk)):
            self.assertEqual(call(user, self.apple.pk), 404)
            self.assertEqual(call(user, self.bread.pk), 200)
        nobody = User.objects.create_user('nobody')
        self.assertEqual(call(nobody, self.bread.pk), 403)
        build.row_buttons = []
        self.assertEqual(call(user, self.bread.pk), 404)

    def test_a_link_whose_condition_is_about_the_row(self):
        page = self.publish(self.cards(row_links=[
            {'url_name': 'admin:auth_user_change', 'title': 'Edit',
             'condition': {'auth': 'tests.rb.draft'}}]))
        cards = self.client.get(self.api(page, 'list')).json()['data']
        self.assertEqual({card['title']: len(card['links']) for card in cards},
                         {'Apple': 0, 'Bread': 1, 'Hammer': 0})

    def test_the_page_loads_the_script(self):
        for buttons, shown in (([BUTTON], True), ([], False)):
            page = self.publish(self.cards(row_buttons=buttons),
                                path='s%d' % len(buttons))
            html = self.client.get(reverse('gt-design-page', args=[page.path]))
            self.assertEqual(row_buttons.SCRIPT in html.content.decode(), shown)


class TableButtonsTests(Steps, DataDesignTestCase):
    def setUp(self):
        super().setUp()
        self.user = grant(self.user, *['demoapp.%s_product' % action for action in
                                       ('view', 'add', 'change', 'delete')])
        self.client.force_login(self.user)

    def table(self, **props):
        document = load('product_admin')
        self.node = next(item for item in self.walk(document['root'])
                         if item['type'] == 'object_management')
        self.node['props'].update(props)
        return document

    def walk(self, item):
        yield item
        for child in item.get('children', []):
            yield from self.walk(child)

    def test_the_rows_say_their_buttons_and_links(self):
        page = self.publish(self.table(row_buttons=[BUTTON], row_links=[
            {'url_name': 'admin:auth_user_change', 'title': 'Edit',
             'condition': {'auth': 'tests.rb.draft'}}]))
        rows = self.client.get(self.api(page, self.node['id']),
                               {'limit': 10}).json()['data']
        actions = {row['name']: row['actions'] for row in rows}
        self.assertTrue(actions['Bread']['button_activate'])
        self.assertFalse(actions['Apple']['button_activate'])
        self.assertTrue(actions['Bread']['link0'])
        self.assertFalse(actions['Apple']['link0'])
        self.assertTrue(actions['Apple']['update'])
        html = self.client.get(reverse('gt-design-page', args=[page.path]))
        self.assertContains(html, 'button_activate')
        response = self.client.post(self.api(
            page, self.node['id'], '%d/run/activate/' % self.bread.pk))
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(ran, [(self.bread.pk, {'note': 'x'})])

    def test_without_buttons_nothing_changes(self):
        page = self.publish(self.table())
        rows = self.client.get(self.api(page, self.node['id']),
                               {'limit': 10}).json()['data']
        self.assertEqual([key for key in rows[0]['actions'] if '_' in key], [])
        response = self.client.post(self.api(
            page, self.node['id'], '%d/run/activate/' % self.bread.pk))
        self.assertEqual(response.status_code, 404)


class Envelope(DataTableSerializer):
    pass


class MixinTests(Steps, TestCase):
    """Without a build: a viewset of the project, or generated code."""

    def setUp(self):
        super().setUp()
        category = ProductCategory.objects.create(name='C')
        self.draft = Product.objects.create(name='d', price=1, status='draft',
                                            category=category)
        self.active = Product.objects.create(name='a', price=1, status='active',
                                             category=category)
        self.user = grant(User.objects.create_user('ana'), 'demoapp.view_product',
                          'demoapp.change_product')

        class Products(RowButtonsMixin, AuthAllPermBaseObjectManagement):
            queryset = Product.objects.order_by('pk')
            ordering = ('pk',)
            perms = {'list': ['demoapp.view_product']}
            row_buttons = [RowButton('activate', 'Activate',
                                     target='tests_rb.activate',
                                     condition={'auth': 'tests.rb.draft'})]
            row_links = [RowLink('Open', url_name='x',
                                 condition={'auth': 'tests.rb.draft'})]

            def get_serializer_class(self):
                return Envelope

            def get_serializer(self, instance=None, **kwargs):
                instance = {**instance, 'data': [
                    {'id': item.pk, 'name': item.name} for item in instance['data']]}
                return Envelope(instance, **kwargs)

        self.viewset = Products

    def call(self, method, action, **kwargs):
        request = getattr(APIRequestFactory(), method)('/?limit=10')
        force_authenticate(request, self.user)
        return self.viewset.as_view({method: action})(request, **kwargs)

    def test_the_list(self):
        rows = {row['name']: row['actions'] for row in
                self.call('get', 'list').data['data']}
        self.assertEqual(rows, {
            'd': {'button_activate': True, 'link0': True},
            'a': {'button_activate': False, 'link0': False}})

    def test_running_it(self):
        for obj, status in ((self.draft, 200), (self.active, 403)):
            self.assertEqual(self.call('post', 'run_row_button', pk=obj.pk,
                                       key='activate').status_code, status)

    def test_running_takes_what_listing_takes(self):
        self.user = grant(User.objects.create_user('ben'), 'demoapp.change_product')
        self.assertEqual(self.call('post', 'run_row_button', pk=self.draft.pk,
                                   key='activate').status_code, 403)
        self.assertEqual(ran, [])

    def test_in_an_inline_table_the_condition_is_the_pages(self):
        self.viewset.parent_field = 'category'
        rows = self.call('get', 'list').data['data']
        self.assertNotIn('link0', rows[0]['actions'])
        self.viewset.row_links[0].on = 'row'
        rows = self.call('get', 'list').data['data']
        self.assertIn('link0', rows[0]['actions'])

    def test_the_perms_of_the_parent_by_action(self):
        class Inline(RowButtonsMixin, BaseInlineObjectManagement,
                     AuthAllPermBaseObjectManagement):
            queryset = Product.objects.order_by('pk')
            parent_model = ProductCategory
            parent_field = 'category'
            parent_perms = {'list': ['demoapp.view_productcategory']}
            perms = {'list': []}
            permission_classes = (IsAuthenticated,)
            row_buttons = self.viewset.row_buttons

        self.viewset = Inline
        kwargs = {'pk': self.draft.pk, 'key': 'activate',
                  'parent_pk': self.draft.category_id}
        self.assertEqual(self.call('post', 'run_row_button', **kwargs).status_code,
                         403)
        self.user = grant(User.objects.get(pk=self.user.pk),
                          'demoapp.view_productcategory')
        self.assertEqual(self.call('post', 'run_row_button', **kwargs).status_code,
                         200)

    def test_the_context(self):
        request = RequestFactory().get('/')
        request.user = self.user
        buttons = [self.viewset.row_buttons[0],
                   RowButton('gone', 'Gone', kind='link', url_name='not-a-url')]
        found = row_buttons.row_buttons_context(buttons, request, url='/p/',
                                                model=Product)
        self.assertEqual([item['name'] for item in found], ['button_activate'])
        self.assertEqual(found[0]['url'].replace(found[0]['placeholder'], '7'),
                         '/p/7/run/activate/')


class KanbanButtonsTests(Steps, KanbanBase):
    def test_a_board(self):
        page, errors = publishing.publish(
            kanban(title_field='name', row_buttons=[BUTTON]), path='board')
        self.assertEqual(errors, [])
        draft = self.product('draft', status='draft')
        active = self.product('active', status='active')
        html = self.client.get(reverse('gt-design-page', args=['board'])).content
        self.assertEqual(html.decode().count('gt-row-button"'), 1)

        def url(obj):
            return reverse('gt-design-endpoint', kwargs={
                'page_id': page.pk, 'node_id': 'board',
                'rest': '%s/run/activate/' % obj.pk})

        self.assertIn(url(draft), html.decode())
        self.assertEqual(self.client.post(url(active)).status_code, 403)
        self.assertEqual(self.client.post(url(draft)).status_code, 200)
        self.assertEqual(ran, [(draft.pk, {'note': 'x'})])

    def test_the_next_cards_have_the_same_urls(self):
        page, _errors = publishing.publish(
            kanban(title_field='name', row_buttons=[BUTTON]), path='board')
        draft = self.product('draft', status='draft')
        base = reverse('gt-design-endpoint', kwargs={
            'page_id': page.pk, 'node_id': 'board', 'rest': ''})
        html = self.client.get(base + 'cards/', {'state': 'todo'}).json()['html']
        self.assertIn('%s%d/run/activate/' % (base, draft.pk), html)


@skipUnless(connection.vendor == 'postgresql', 'needs row locks')
class RowButtonRaceTests(TransactionTestCase):
    def test_two_clicks_at_once_run_it_once(self):
        category = ProductCategory.objects.create(name='C')
        product = Product.objects.create(name='d', price=1, status='draft',
                                         category=category)
        user = User.objects.create_superuser('root')
        register_process('tests_rb.activate', activate, kind='process')
        self.addCleanup(unregister_process, 'tests_rb.activate')
        button = RowButton('activate', 'A', target='tests_rb.activate',
                           condition={'auth': 'tests.rb.draft'})
        ran.clear()
        barrier = threading.Barrier(2)
        results = []

        def click():
            request = RequestFactory().post('/')
            request.user = user
            first = [True]

            def read():
                found = Product.objects.get(pk=product.pk)
                if first[0]:
                    first[0] = False
                    barrier.wait()
                return found

            try:
                result = row_buttons.run_button(button, request, read)
                results.append('ok' if result.ok else 'error')
            except Exception as error:  # noqa: BLE001 -- it is the result
                results.append(type(error).__name__)
            finally:
                connection.close()

        threads = [threading.Thread(target=click) for _index in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(sorted(results), ['PermissionDenied', 'ok'])
        self.assertEqual(len(ran), 1)
