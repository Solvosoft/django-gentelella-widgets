"""What djodo and djgentelella-editor found validating 0.9.0: each of these
failed before its fix."""

import json
import shutil
import tempfile
from decimal import Decimal, InvalidOperation
from types import SimpleNamespace
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.sites.models import Site
from django.db import DataError, IntegrityError
from django.http import QueryDict
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import get_script_prefix, reverse, set_script_prefix
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.test import APIRequestFactory, force_authenticate
from rest_framework.views import APIView

from demoapp.models import Department, NewHire, Product, ProductCategory
from djgentelella.authorization import authorization, condition_perms
from djgentelella.datasources.export import _csv_value
from djgentelella.designs import factories, row_buttons
from djgentelella.designs.builds import RowButton, RowLink, StatBuild
from djgentelella.designs.data_components import stat_page_context
from djgentelella.export_jobs import jobs
from djgentelella.flows.actions import Notify
from djgentelella.forms.dynamic import When
from djgentelella.forms.dynamic_server import DynamicActionsSerializerMixin
from djgentelella.models import Notification
from djgentelella.objectmanagement import (
    BaseInlineObjectManagement,
    BaseObjectManagement,
)
from djgentelella.out_of_range import is_out_of_range
from djgentelella.parsers import SafeParsersMixin
from djgentelella.scoped import prefetch_scopes
from djgentelella.tests.Designs_Test import design, node
from djgentelella.tests.DesignsData_Test import DataDesignTestCase, grant
from djgentelella.tests.ExportJobs_Test import SETTINGS, SOURCE, ExportJobBase
from djgentelella.tests.FlowKanban_Test import KanbanBase, kanban
from djgentelella.tests.RowButtons_Test import BUTTON, Steps


class CompanySerializer(DynamicActionsSerializerMixin, serializers.Serializer):
    dynamic_actions = [When('kind').equals('company').require('tax_id')]
    kind = serializers.CharField(default='company')
    tax_id = serializers.CharField(required=False, allow_blank=True)


class FlagSerializer(DynamicActionsSerializerMixin, serializers.Serializer):
    dynamic_actions = [When('on').equals(False).require('why')]
    on = serializers.BooleanField(required=False)
    why = serializers.CharField(required=False, allow_blank=True)


class OmittedRuleTests(SimpleTestCase):
    def errors(self, cls, data, instance=None):
        found = cls(instance, data=data)
        found.is_valid()
        return list(found.errors)

    def test_the_default_of_the_field_that_was_not_sent(self):
        self.assertEqual(self.errors(CompanySerializer, {'tax_id': ''}), ['tax_id'])
        self.assertEqual(self.errors(CompanySerializer,
                                     {'kind': 'person', 'tax_id': ''}), [])

    def test_a_put_keeps_what_the_instance_has(self):
        row = SimpleNamespace(kind='company', tax_id='1')
        self.assertEqual(self.errors(CompanySerializer, {'tax_id': ''}, row),
                         ['tax_id'])
        row.kind = 'person'
        self.assertEqual(self.errors(CompanySerializer, {'tax_id': ''}, row), [])

    def test_an_unticked_box_of_a_form_is_false(self):
        self.assertEqual(self.errors(FlagSerializer, QueryDict('why=')), ['why'])
        self.assertEqual(self.errors(FlagSerializer, QueryDict('why=&on=true')), [])


class RowButtonKeyTests(SimpleTestCase):
    def test_the_key_is_quoted_in_the_url(self):
        button = RowButton('a', 'Go', kind='process', target='x')
        base = [{'key': 'a', 'url': '/x/PK/run/a/', 'placeholder': 'PK'}]
        with mock.patch.object(row_buttons, 'button_allowed', return_value=True):
            found, = row_buttons.row_buttons_of(
                [button], None, SimpleNamespace(pk='a/b?c#d%'), '/x/', base=base)
        self.assertEqual(found['url'], '/x/a%2Fb%3Fc%23d%25/run/a/')

    def test_a_row_whose_key_is_zero(self):
        class Base:
            def list(self, request):
                return Response({'data': [{'id': 0}]})

        class View(row_buttons.RowButtonsMixin, Base):
            def _row_flags(self):
                return [RowButton('a', 'Go', kind='process', target='x')], []

            def row_button_parent_denied(self, button, model):
                return False

            def row_button_site_field(self):
                return None

            def get_queryset(self):
                return SimpleNamespace(model=Product, in_bulk=lambda pks: {
                    pk: SimpleNamespace(pk=pk) for pk in pks})

        with mock.patch.object(row_buttons, 'button_allowed', return_value=True):
            data = View().list(SimpleNamespace(user=SimpleNamespace())).data
        self.assertEqual(data['data'][0]['actions'], {'button_a': True})


class ComputedDecimalTests(SimpleTestCase):
    def test_the_same_text_in_every_database(self):
        computed = SimpleNamespace(extra={'computed': True})
        for value, text in (('6.83333300000000', '6.833333'), ('6.833333', '6.833333'),
                            ('20.000000', '20'), ('20', '20'), ('0E-6', '0'),
                            ('1E+2', '100'), ('-0.500', '-0.5')):
            self.assertEqual(_csv_value(Decimal(value), computed), text)

    def test_a_column_of_the_model_keeps_its_places(self):
        self.assertEqual(_csv_value(Decimal('10.00'), SimpleNamespace(extra={})),
                         '10.00')


ROOT = tempfile.mkdtemp()


@override_settings(**{**SETTINGS, 'GT_EXPORT_JOB_ROOT': ROOT})
class ExportNoticeTests(ExportJobBase, TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(ROOT, ignore_errors=True)

    def test_the_notice_has_the_prefix_of_the_request(self):
        self.make()
        before = get_script_prefix()
        self.addCleanup(set_script_prefix, before)
        url = reverse('gtdatasource-export', args=[SOURCE])
        set_script_prefix('/a/pa/')
        response = self.client.get(
            url, {'fmt': 'csv', 'params': json.dumps({})},
            headers={'host': 'one.example', 'accept': 'application/json'})
        self.assertEqual(response.status_code, 202, response.content)
        # A worker: no prefix.
        set_script_prefix('/')
        self.assertTrue(jobs.run(response.json()['job']))
        link = Notification.objects.get(user=self.user).link
        self.assertTrue(link.startswith('/a/pa/'), link)


class NoticeTextTests(TestCase):
    def test_a_flow_keeps_text(self):
        user = get_user_model().objects.create_user('ana')
        context = SimpleNamespace(
            render_text=lambda text: 'A &amp; B', flow=None, obj=None, actor=user,
            user=user)
        Notify('x', to=lambda context: user).run(context)
        self.assertEqual(Notification.objects.get().description, 'A & B')


class HiresManagement(BaseInlineObjectManagement):
    """Only the Site of the parent is a rule."""

    queryset = NewHire.objects.all()
    parent_model = Department
    parent_field = 'department'
    parent_site_field = 'site'

    @action(detail=False)
    def plain(self, request, parent_pk=None):
        return Response('ok')


class ParentRuleTests(TestCase):
    """Every rule about the parent counts in the actions that do not read it."""

    def setUp(self):
        self.here = Site.objects.get_current()
        self.other = Site.objects.create(domain='other.example', name='other')
        self.user = get_user_model().objects.create_user('ana')

    def status(self, name, parent, viewset=HiresManagement):
        request = APIRequestFactory().get('/')
        request.site = self.here
        force_authenticate(request, self.user)
        return viewset.as_view({'get': name})(
            request, parent_pk=parent.pk).status_code

    def test_only_the_site_of_the_parent(self):
        ours = Department.objects.create(name='ours', site=self.here)
        theirs = Department.objects.create(name='theirs', site=self.other)
        for name in ('detail_template', 'plain'):
            with self.subTest(name):
                self.assertEqual(self.status(name, ours), 200)
                self.assertEqual(self.status(name, theirs), 404)

    def test_a_rule_of_the_project_and_no_action_at_all(self):
        class Refused(HiresManagement):
            parent_site_field = ''

            def has_parent_permission(self, parent):
                return False

        class NoAction(HiresManagement):
            parent_site_field = ''
            parent_perms = {}

        class Free(HiresManagement):
            parent_site_field = ''

        ours = Department.objects.create(name='ours', site=self.here)
        self.assertEqual(self.status('plain', ours, Refused), 403)
        self.assertEqual(self.status('plain', ours, NoAction), 403)
        # Without a rule nothing is read, as before.
        self.assertEqual(self.status('plain', ours, Free), 200)


ASKED_ONE, ASKED_MANY = [], []
CHANGE, DELETE = 'demoapp.change_product', 'demoapp.delete_product'


class RowsProvider:
    """Grants CHANGE but on the rows named 'no', and counts what is asked."""

    def answer(self, scope, perm):
        if not isinstance(scope, Product):
            return None
        return scope.name != 'no' if perm == CHANGE else None

    def __call__(self, user, perm, scope, *, obj=None, request=None):
        if isinstance(scope, Product):
            ASKED_ONE.append((scope.pk, perm))
        return self.answer(scope, perm)

    def prefetch(self, user, perms, scopes):
        ASKED_MANY.append((sorted(perms), len(scopes)))
        return {(scope, perm): self.answer(scope, perm)
                for scope in scopes for perm in perms}


rows_provider = RowsProvider()


asked_together = override_settings(
    AUTHENTICATION_BACKENDS=['djgentelella.scoped.ScopePermissionBackend',
                             'django.contrib.auth.backends.ModelBackend'],
    GT_PERMISSION_PROVIDERS=[__name__ + '.rows_provider'],
    GT_SCOPE_RESOLVER=__name__ + '.no_scope')


@asked_together
class PrefetchedRowsTests(TestCase):
    """The permissions of the rows of a page are asked for together."""

    def setUp(self):
        ASKED_ONE.clear()
        ASKED_MANY.clear()
        self.user = get_user_model().objects.create_user('ana')
        category = ProductCategory.objects.create(name='C')
        self.rows = [Product.objects.create(name=name, price=1, category=category)
                     for name in ('a', 'no', 'c', 'd')]

    def listed(self, *bases, **attrs):
        class RowSerializer(serializers.ModelSerializer):
            class Meta:
                model = Product
                fields = ['id', 'name']

        viewset = type('Rows', (*bases, BaseObjectManagement), {
            'queryset': Product.objects.order_by('pk'), 'permission_classes': (),
            'serializer_class': {'list': RowSerializer}, **attrs})
        request = APIRequestFactory().get('/', {'limit': 10})
        force_authenticate(request, self.user)
        data = viewset.as_view({'get': 'list'})(request).data['data']
        return {row['name']: row['actions'] for row in data}

    def check(self, found, name):
        self.assertEqual({key: value[name] for key, value in found.items()},
                         {'a': True, 'no': False, 'c': True, 'd': True})
        self.assertEqual(ASKED_ONE, [])
        self.assertEqual(len(ASKED_MANY), 1)

    def test_the_permissions_of_row_actions(self):
        self.check(self.listed(row_actions={'update': {'perms': [CHANGE]}}), 'update')

    def test_a_condition_of_row_actions(self):
        self.check(self.listed(row_actions={'update': {'perm': CHANGE}}), 'update')

    def test_the_buttons_and_the_links(self):
        found = self.listed(
            row_buttons.RowButtonsMixin,
            row_buttons=[RowButton('go', 'Go', kind='process', target='x')],
            row_links=[RowLink('admin:index', condition={'all': [
                {'auth': 'tests.v090.yes'}, {'perm': CHANGE}]})])
        self.check(found, 'button_go')
        self.assertEqual({key: value['link0'] for key, value in found.items()},
                         {'a': True, 'no': False, 'c': True, 'd': True})

    def test_nobody_asks_for_a_superuser(self):
        self.user.is_superuser = True
        with prefetch_scopes(self.user, [CHANGE], self.rows):
            self.assertTrue(self.user.has_perm(CHANGE))
        self.assertEqual(ASKED_MANY, [])

    def test_the_permissions_of_a_condition(self):
        self.assertEqual(condition_perms({'any': [
            {'not': {'perm': CHANGE}}, {'all': [{'perm': [DELETE, CHANGE]}]},
            {'auth': 'tests.v090.yes'}]}), {CHANGE, DELETE})
        for nothing in (None, True, {'bad': 1}, lambda request, obj: True):
            self.assertEqual(condition_perms(nothing), set())


@asked_together
class PrefetchedCardsTests(Steps, DataDesignTestCase):
    def test_the_buttons_of_the_cards(self):
        self.user = grant(self.user, 'demoapp.view_product', CHANGE)
        self.client.force_login(self.user)
        page = self.publish(design(node('cards', 'list', {
            'model': 'demoapp.Product', 'title_field': 'name',
            'row_buttons': [BUTTON]})))
        ASKED_ONE.clear()
        ASKED_MANY.clear()
        cards = self.client.get(self.api(page, 'list')).json()['data']
        self.assertEqual([card['title'] for card in cards if card['buttons']],
                         ['Bread'])
        self.assertEqual(ASKED_ONE, [])
        self.assertEqual(ASKED_MANY, [([CHANGE], len(cards))])


@asked_together
class PrefetchedBoardTests(Steps, KanbanBase):
    def test_the_buttons_of_a_board(self):
        page = self.publish(kanban(title_field='name', row_buttons=[BUTTON]))
        for name in 'abc':
            self.product(name, status='draft')
        ASKED_ONE.clear()
        ASKED_MANY.clear()
        self.assertEqual(self.board().count('gt-row-button"'), 3)
        self.assertEqual((ASKED_ONE, ASKED_MANY), ([], [([CHANGE], 3)]))
        data = self.client.get(self.url(page, 'cards/'), {'state': 'todo'}).json()
        self.assertEqual(data['html'].count('gt-row-button"'), 3)
        self.assertEqual((ASKED_ONE, ASKED_MANY), ([], [([CHANGE], 3)] * 2))


def no_scope(request):
    return None


@authorization('tests.v090.yes')
def yes(request, obj=None):
    return True


class OutOfRangeTests(SimpleTestCase):
    """MySQL answers 1690, which Django makes an IntegrityError."""

    def test_which_errors_are(self):
        for error in (DataError(), OverflowError(), InvalidOperation(),
                      IntegrityError(1690, 'DECIMAL value is out of range')):
            self.assertTrue(is_out_of_range(error), repr(error))
        for error in (IntegrityError(), IntegrityError(1062, 'Duplicate entry'),
                      IntegrityError('1690'), ValueError()):
            self.assertFalse(is_out_of_range(error), repr(error))

    def get(self, error):
        class View(SafeParsersMixin, APIView):
            permission_classes = authentication_classes = ()

            def get(self, request):
                raise error

        return View.as_view()(APIRequestFactory().get('/')).status_code

    def test_the_answer_of_a_view(self):
        self.assertEqual(self.get(IntegrityError(1690, 'x')), 400)
        with self.assertRaises(IntegrityError):
            self.get(IntegrityError(1062, 'x'))


class OutOfRangeStatTests(TestCase):
    def test_a_stat_says_it_and_hides_no_other_error(self):
        request = SimpleNamespace(
            user=get_user_model().objects.create_superuser('root'))
        build = StatBuild('n', 'stat', {}, model=Product,
                          perms=['demoapp.view_product'])
        with mock.patch.object(factories, 'stat_value', side_effect=IntegrityError(
                1690, 'x')):
            found = stat_page_context(build, request)
        self.assertIsNone(found['stat']['value'])
        with mock.patch.object(factories, 'stat_value', side_effect=IntegrityError(
                1062, 'x')), self.assertRaises(IntegrityError):
            stat_page_context(build, request)
