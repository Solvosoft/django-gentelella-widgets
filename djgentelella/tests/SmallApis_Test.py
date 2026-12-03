"""The small public APIs of 0.9.0: the parent of a view, the facets and stats
without a page, the choices of a step, the resolved data sources, the limits
of an export and the rest of the batch."""

from unittest import mock

from django.contrib.auth.models import Group, Permission, User
from django.contrib.sites.models import Site
from django.core.exceptions import (
    ImproperlyConfigured,
    PermissionDenied,
    ValidationError,
)
from django.http import Http404, HttpResponse
from django.template.loader import get_template
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from django.urls import path
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.test import APIRequestFactory, force_authenticate

from demoapp.models import Country, Product, ProductCategory
from djgentelella import checks as gt_checks
from djgentelella.datasources import api, export
from djgentelella.datasources.base import (
    ModelDataSource,
    get_datasource,
    register_datasource,
    register_datasource_resolver,
    unregister_datasource,
    unregister_datasource_resolver,
)
from djgentelella.designs import pipeline, publishing
from djgentelella.designs.builds import FacetsBuild, ObjectManagementBuild, StatBuild
from djgentelella.designs.data_components import facets_page_context, stat_page_context
from djgentelella.designs.factories import facets_viewset_for
from djgentelella.designs.pipeline import (
    ProcessChoicesError,
    catalogue,
    process_choices,
    register_process,
    unregister_process,
)
from djgentelella.flows.actions import ActionContext, Notify
from djgentelella.models import GentelellaSettings, Notification, SiteTheme
from djgentelella.objectexport import ExportMixin
from djgentelella.objectmanagement import (
    AuthAllPermBaseObjectManagement,
    BaseInlineObjectManagement,
)
from djgentelella.parents import ParentObjectMixin
from djgentelella.permission_management import AllPermissionByAction
from djgentelella.tests.Designs_Test import design, node
from djgentelella.theme.resolve import get_theme
from djgentelella.utils import delete_settings, get_settings, set_settings

VIEW_CATEGORY = 'demoapp.view_productcategory'


def user_with(name, *perms):
    user = User.objects.create_user(name)
    for perm in perms:
        app_label, codename = perm.split('.')
        user.user_permissions.add(Permission.objects.get(
            content_type__app_label=app_label, codename=codename))
    return user


class CategoryView(ParentObjectMixin):
    parent_model = ProductCategory
    parent_perms = (VIEW_CATEGORY,)

    def __init__(self, user, pk, **attrs):
        self.request = RequestFactory().get('/')
        self.request.user = user
        self.kwargs = {'parent_pk': pk}
        for name, value in attrs.items():
            setattr(self, name, value)


class ParentTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.category = ProductCategory.objects.create(name='Tools')
        # An ordinary user and ModelBackend, which says no to any object.
        cls.reader = user_with('reader', VIEW_CATEGORY)
        cls.nobody = user_with('nobody')

    def test_the_permission_of_the_model_is_enough(self):
        view = CategoryView(self.reader, self.category.pk)
        self.assertEqual(view.get_parent_object(), self.category)

    def test_without_it_an_existing_pk_and_another_look_the_same(self):
        for pk in (self.category.pk, 999999, 'x'):
            with self.assertRaises(PermissionDenied):
                CategoryView(self.nobody, pk).get_parent_object()
            with self.assertRaises(Http404):
                CategoryView(self.nobody, pk,
                             parent_denied_404=True).get_parent_object()

    def test_what_is_not_there_is_a_404(self):
        for pk in (999999, 'x', 10 ** 30, None):
            with self.assertRaises(Http404):
                CategoryView(self.reader, pk).get_parent_object()

    def test_narrowing_the_parents_does_not_skip_the_permissions(self):
        view = CategoryView(self.nobody, self.category.pk,
                            get_parent_queryset=ProductCategory.objects.all)
        with self.assertRaises(PermissionDenied):
            view.get_parent_object()

    def test_permissions_by_action(self):
        perms = {'list': [], 'create': [VIEW_CATEGORY]}
        for action_name, allowed in (('list', True), ('create', False),
                                     ('other', False)):
            view = CategoryView(self.nobody, self.category.pk, parent_perms=perms,
                                action=action_name)
            if allowed:
                self.assertEqual(view.get_parent_object(), self.category)
            else:
                with self.assertRaises(PermissionDenied):
                    view.get_parent_object()

    def test_a_rule_about_the_parent(self):
        view = CategoryView(self.reader, self.category.pk,
                            has_parent_permission=lambda parent: False)
        with self.assertRaises(PermissionDenied):
            view.get_parent_object()

    def test_the_inline_viewset_checks_it_in_every_action(self):
        class Products(BaseInlineObjectManagement):
            queryset = Product.objects.all()
            parent_model = ProductCategory
            parent_field = 'category'
            parent_perms = (VIEW_CATEGORY,)

            @action(detail=False)
            def plain(self, request, parent_pk=None):
                return Response('ok')

        view = Products.as_view({'get': 'plain'})
        for user, status in ((self.nobody, 403), (self.reader, 200)):
            request = APIRequestFactory().get('/')
            force_authenticate(request, user)
            self.assertEqual(view(request, parent_pk=self.category.pk).status_code,
                             status)

    def test_the_settings_are_required(self):
        with self.assertRaises(ImproperlyConfigured):
            CategoryView(self.reader, 1, parent_model=None).get_parent_object()


class FacetsAndStatTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.tools = ProductCategory.objects.create(name='Tools')
        cls.food = ProductCategory.objects.create(name='Food')
        for name, category, status in (('a', cls.tools, 'draft'),
                                       ('b', cls.tools, 'active'),
                                       ('c', cls.food, 'draft')):
            Product.objects.create(name=name, price=2, category=category, status=status)
        cls.reader = user_with('reader', VIEW_CATEGORY, 'demoapp.view_product')
        cls.halfway = user_with('halfway', 'demoapp.view_product')
        cls.table = ObjectManagementBuild(
            'rows', 'object_management', model=Product, parent_model=ProductCategory,
            parent_field='category', parent_perms=[VIEW_CATEGORY])
        cls.panel = FacetsBuild('facets', 'facets', model=Product, target='rows',
                                columns=['status'], perms=['demoapp.view_product'])

    def get(self, viewset, user, pk):
        request = APIRequestFactory().get('/', {'params': '{}', 'columns': 'status'})
        force_authenticate(request, user)
        return viewset.as_view({'get': 'facets'})(request, parent_pk=pk)

    def test_only_the_rows_of_the_parent(self):
        viewset = facets_viewset_for(self.panel, target=self.table, parent='parent_pk')
        response = self.get(viewset, self.reader, self.tools.pk)
        self.assertEqual(sorted(item['count'] for item in response.data['status']),
                         [1, 1])
        self.assertEqual(self.get(viewset, self.halfway, self.tools.pk).status_code,
                         403)
        self.assertEqual(self.get(viewset, self.reader, 99999).status_code, 404)

    def test_the_project_narrows_the_parents(self):
        base = facets_viewset_for(self.panel, target=self.table, parent='parent_pk')

        class Narrow(base):
            def get_parent_queryset(self):
                return ProductCategory.objects.filter(name='Food')

        self.assertEqual(self.get(Narrow, self.reader, self.tools.pk).status_code, 404)
        self.assertEqual(self.get(Narrow, self.reader, self.food.pk).status_code, 200)

    def test_the_target_needs_a_parent(self):
        flat = ObjectManagementBuild('flat', 'object_management', model=Product)
        with self.assertRaises(ValueError):
            facets_viewset_for(self.panel, target=flat, parent='parent_pk')

    def test_the_conditions_get_the_parent(self):
        seen = []

        def hidden(target, request, parent=None):
            seen.append(parent)
            return set()

        request = RequestFactory().get('/')
        request.user = self.reader
        self.table.column_conditions = {'status': {'auth': 'x'}}
        with mock.patch('djgentelella.designs.data_components.hidden_columns', hidden):
            facets_page_context(self.panel, request, url='/f/', target=self.table,
                                parent=self.tools)
        self.assertEqual(seen, [self.tools])

    def test_a_stat(self):
        build = StatBuild('s', 'stat', title='Products', model=Product,
                          perms=['demoapp.view_product'])
        request = RequestFactory().get('/')
        request.user = self.reader
        context = stat_page_context(build, request)
        self.assertEqual(context['stat']['value'], 3)
        self.assertIn('Products', get_template(context['template']).render(context))
        request.user = user_with('none')
        self.assertIsNone(stat_page_context(build, request))

    def test_a_stat_that_cannot_be_computed_does_not_take_the_page_down(self):
        build = StatBuild('s', 'stat', title='X', model=Product, aggregate='sum',
                          value_field='nope', perms=['demoapp.view_product'])
        request = RequestFactory().get('/')
        request.user = self.reader
        context = stat_page_context(build, request)
        self.assertTrue(context['stat']['error'])
        self.assertIsNone(context['stat']['value'])


SCHEMA = {'type': 'object', 'properties': {'size': {}}}


class ChoicesTests(TestCase):
    def setUp(self):
        self.values = [1, ('b', 'Bee')]
        self.asked = []

        def sizes(request, site=None):
            self.asked.append((request, site))
            if self.values is None:
                raise RuntimeError('down')
            return self.values

        register_process('tests_sa.size', lambda ctx, size=None: None,
                         kind='validation', schema=SCHEMA, owner='tests',
                         choices={'size': sizes})
        self.addCleanup(unregister_process, 'tests_sa.size')

    def document(self, size):
        found = design(node('html', 'x', {'html': 'x'}))
        steps = [{'name': 'tests_sa.size', 'params': {'size': size}}]
        found['root'].setdefault('props', {})['pipeline'] = {
            'before_render': {'steps': steps}}
        return found

    def test_the_catalogue_runs_nothing(self):
        entry = {item['name']: item for item in catalogue()}['tests_sa.size']
        self.assertTrue(entry['schema']['properties']['size']['x-choices'])
        self.assertEqual(entry['owner'], 'tests')
        self.assertEqual([i['name'] for i in catalogue(owner='tests')],
                         ['tests_sa.size'])
        self.assertEqual(self.asked, [])
        self.assertEqual(SCHEMA['properties']['size'], {})

    def test_the_list(self):
        self.assertEqual(process_choices('tests_sa.size', 'size'),
                         [(1, '1'), ('b', 'Bee')])
        with self.assertRaises(LookupError):
            process_choices('tests_sa.size', 'other')
        self.values = None
        with self.assertLogs('djgentelella.designs.pipeline', 'ERROR'), \
                self.assertRaises(ProcessChoicesError):
            process_choices('tests_sa.size', 'size')

    def test_publishing_checks_and_validating_does_not(self):
        bad = self.document('z')
        self.assertEqual(publishing.validate(bad), [])
        self.assertEqual(self.asked, [])
        page, errors = publishing.publish(bad, path='sa')
        self.assertIsNone(page)
        self.assertIn('steps[0].params', errors[0].path)
        page, errors = publishing.publish(self.document('b'), path='sa')
        self.assertEqual(errors, [])
        self.assertIsNone(self.asked[-1][0])

    def test_the_type_counts(self):
        found = pipeline.get_process('tests_sa.size')
        pipeline.check_choices(found, {'size': 1})
        pipeline.check_choices(found, {'size': None})
        pipeline.check_choices(found, {'size': [1, 'b']})
        for value in ('1', True, 1.0, [1, 'z']):
            with self.assertRaises(ProcessChoicesError):
                pipeline.check_choices(found, {'size': value})

    def test_a_value_that_is_gone_stops_the_step(self):
        ran = []
        register_process('tests_sa.size', lambda ctx, size=None: ran.append(size),
                         kind='validation', schema=SCHEMA,
                         choices={'size': lambda request, site=None: ['b']})
        build = pipeline.build_pipeline({'steps': [
            {'name': 'tests_sa.size', 'params': {'size': 'gone'}}]}, model=Product)
        ctx = pipeline.PipelineContext(model=Product)
        with self.assertRaises((ValidationError, pipeline.PipelineError)):
            pipeline._run_step(ctx, build.steps[0])
            if ctx.errors:
                raise ValidationError(ctx.errors)
        self.assertEqual(ran, [])

    def test_choices_of_a_param_the_schema_lacks(self):
        with self.assertRaises(ImproperlyConfigured):
            register_process('tests_sa.bad', lambda ctx: None, kind='validation',
                             choices={'x': lambda request, site=None: []})


class ResolverTests(TestCase):
    def setUp(self):
        self.request = RequestFactory().get('/')
        self.request.user = User.objects.create_superuser('root')
        self.calls = 0

        def resolver(request):
            self.calls += 1
            return {'sa.mine': ModelDataSource(Product, name='sa.mine', perms=[],
                                               fields=['name']),
                    'sa.code': ModelDataSource(Country, name='sa.code', perms=[]),
                    'sa.junk': object()}

        register_datasource_resolver(resolver)
        self.addCleanup(unregister_datasource_resolver, resolver)
        register_datasource(ModelDataSource(Product, name='sa.code', perms=[],
                                            fields=['name']))
        self.addCleanup(unregister_datasource, 'sa.code')

    def test_once_per_request_and_the_code_wins(self):
        self.assertEqual(get_datasource('sa.mine', self.request).name, 'sa.mine')
        get_datasource('sa.mine', self.request)
        self.assertEqual(self.calls, 1)
        self.assertIs(get_datasource('sa.code', self.request).model, Product)
        for name, request in (('sa.mine', None), ('sa.junk', self.request)):
            with self.assertRaises(KeyError):
                get_datasource(name, request)

    def test_one_that_raises_adds_nothing(self):
        def broken(request):
            raise RuntimeError('down')
        register_datasource_resolver(broken)
        self.addCleanup(unregister_datasource_resolver, broken)
        with self.assertLogs('djgentelella', 'ERROR'):
            self.assertTrue(get_datasource('sa.mine', self.request))

    def test_the_api_serves_it(self):
        Product.objects.create(
            name='P', price=1, category=ProductCategory.objects.create(name='C'))
        request = APIRequestFactory().get('/')
        force_authenticate(request, self.request.user)
        response = api.DataSourceRowsView.as_view()(request, name='sa.mine')
        self.assertEqual(response.data['data'][0]['name'], 'P')


class ExportLimitTests(TestCase):
    def setUp(self):
        category = ProductCategory.objects.create(name='C')
        for index in range(4):
            Product.objects.create(name='P%d' % index, price=1, category=category)
        self.source = ModelDataSource(Product, name='sa.export', perms=[],
                                      fields=['name'])
        self.request = RequestFactory().get('/')
        self.request.user = User.objects.create_superuser('root')

    def export(self, fmt='csv', **limits):
        return export.export(self.source, self.request, {}, fmt, **limits)

    def test_rows(self):
        self.export(max_rows=4)
        with self.assertRaises(export.ExportTooLarge):
            self.export(max_rows=3)

    def test_the_smallest_limit_counts(self):
        with mock.patch.object(export.export_csv, 'max_rows', 3, create=True):
            with self.assertRaises(export.ExportTooLarge):
                self.export(max_rows=100)
            with self.assertRaises(export.ExportTooLarge):
                export.handle_export(self.source, self.request, {}, 'csv')

    def test_bytes(self):
        with self.assertRaises(export.ExportTooLarge):
            self.export('json', max_bytes=10)
        self.export('json', max_bytes=100000)
        response = self.export('csv', max_bytes=20)
        with self.assertLogs('djgentelella', 'ERROR'), \
                self.assertRaises(export.ExportTooLarge):
            b''.join(response.streaming_content)

    def test_the_api_says_413(self):
        register_datasource(self.source)
        self.addCleanup(unregister_datasource, 'sa.export')
        request = APIRequestFactory().get('/', {'fmt': 'csv'})
        force_authenticate(request, self.request.user)
        with mock.patch.object(export.export_csv, 'max_rows', 1, create=True):
            response = api.DataSourceExportView.as_view()(request, name='sa.export')
        self.assertEqual(response.status_code, 413)

    def test_the_meta_of_a_format(self):
        def exporter(source, request, params):
            return HttpResponse()
        exporter.gt_meta = {'label': 'Receipt', 'group': 'Layouts'}
        self.assertEqual(export.exporter_meta('x', exporter),
                         {'label': 'Receipt', 'group': 'Layouts'})
        self.assertEqual(export.exporter_meta('csv', export.export_csv),
                         {'label': 'CSV', 'group': ''})


class BatchTests(TestCase):
    def test_the_texts_of_the_actions(self):
        user = User.objects.create_user('ana')
        context = ActionContext(user=user, render_text=lambda ctx, text: text.upper())
        Notify('hi {{ object }}').run(context)
        self.assertEqual(Notification.objects.get().description, 'HI {{ OBJECT }}')
        self.assertEqual(ActionContext(user=user).render_text('{{ user }}'), 'ana')

    def test_delete_settings(self):
        site = Site.objects.create(domain='x.test', name='x')
        set_settings('sa_key', 'global')
        set_settings('sa_key', 'own', site=site)
        self.assertEqual(get_settings('sa_key', site=site), 'own')
        self.assertTrue(delete_settings('sa_key', site=site))
        self.assertEqual(get_settings('sa_key', site=site), 'global')
        self.assertTrue(delete_settings('sa_key'))
        self.assertFalse(delete_settings('sa_key'))
        self.assertEqual(get_settings('sa_key', site=site), '')
        self.assertFalse(GentelellaSettings.objects.filter(key='sa_key').exists())

    def test_the_own_theme(self):
        site = Site.objects.create(domain='x.test', name='x')
        theme = SiteTheme.objects.create(site=None)
        self.assertEqual(get_theme(site), theme)
        self.assertIsNone(get_theme(site, own=True))

    def test_the_lookups_of_the_permissions_modal(self):
        """They listed every username to anyone, signed in or not."""
        User.objects.create_user('someone')
        Group.objects.create(name='Staff')
        manager = user_with('manager', 'djgentelella.can_manage_permissions')
        for url in ('/gtapis/userbase/', '/gtapis/groupbase/'):
            self.client.logout()
            self.assertEqual(self.client.get(url).status_code, 403)
            self.client.force_login(user_with('plain' + url[8]))
            self.assertEqual(self.client.get(url).status_code, 403)
            self.client.force_login(manager)
            self.assertEqual(self.client.get(url).status_code, 200)

    def test_the_blocks_of_the_templates(self):
        for name, blocks in (
                ('gentelella/app/sidebar.html', (
                    'sidebar_brand', 'sidebar_profile', 'sidebar_menu',
                    'sidebar_footer')),
                ('gentelella/app/top_navigation.html', (
                    'top_navigation_left', 'top_navigation_right')),
                ('gentelella/blocks/permissions_management.html', (
                    'permissions_filters', 'permissions_body'))):
            found = {item.name for item in get_template(name).template.nodelist
                     .get_nodes_by_type(object) if hasattr(item, 'nodelist')
                     and hasattr(item, 'name')}
            self.assertEqual(found & set(blocks), set(blocks), name)


class Unread(viewsets.ViewSet):
    permission_classes = (IsAuthenticated,)
    perms = {'list': ['auth.view_user']}

    def list(self, request):
        return Response()


class Reading(Unread):
    permission_classes = (IsAuthenticated & AllPermissionByAction,)

    @action(detail=False)
    def lost(self, request):
        return Response()


class Nothing(Unread):
    perms = {'list': []}


class Exported(ExportMixin, AuthAllPermBaseObjectManagement):
    perms = {'list': ['demoapp.view_country']}
    export_formats = ('csv',)

    def list(self, request, *args, **kwargs):
        return Response([])


class SafeExported(Exported):
    def list(self, request, *args, **kwargs):
        return Response([])

    def get_export_queryset(self):
        return Country.objects.none()


urlpatterns = [
    path('unread/', Unread.as_view({'get': 'list'})),
    path('reading/', Reading.as_view({'get': 'list'})),
    path('lost/', Reading.as_view({'get': 'lost'})),
    path('nothing/', Nothing.as_view({'get': 'list'})),
    path('exported/', Exported.as_view({'get': 'export_filtered'})),
    path('safe/', SafeExported.as_view({'get': 'export_filtered'})),
]


class PermsCheckTests(SimpleTestCase):
    def test_the_warnings(self):
        with override_settings(ROOT_URLCONF=__name__):
            # The views of this module stand for a project's.
            with mock.patch.object(Reading, '__module__', 'project.views'), \
                    mock.patch.object(Reading.lost, '__module__', 'project.views'), \
                    mock.patch.object(Exported.list, '__module__', 'project.views'), \
                    mock.patch.object(SafeExported.list, '__module__', 'project.v'):
                found = gt_checks.check_view_perms()
        self.assertEqual([item.id for item in found],
                         ['djgentelella.W005', 'djgentelella.W001',
                          'djgentelella.W002'])
        self.assertIn('Exported', found[0].msg)
        self.assertNotIn('SafeExported', found[0].msg)
        found = found[1:]
        self.assertIn('Unread', found[0].msg)
        self.assertIn('lost', found[1].msg)

    def test_the_demo_and_the_package_have_none(self):
        self.assertEqual(gt_checks.check_view_perms(), [])

    def test_the_base_viewsets_read_their_perms(self):
        self.assertTrue(any(
            getattr(item, 'reads_perms', False)
            for item in AuthAllPermBaseObjectManagement.permission_classes))
