"""``scope_field`` of the data sources, and their URLs under a prefix (E7)."""

import json

from django.contrib.auth.models import User
from django.http import HttpResponse
from django.template import Context, Template
from django.test import RequestFactory, TestCase, override_settings
from django.urls import include, path, resolve

from demoapp.models import Product, ProductCategory
from djgentelella.datasources.base import (
    ModelDataSource,
    datasource_url,
    register_datasource,
    scope_rows,
    unregister_datasource,
)
from djgentelella.datasources.computed import with_computed
from djgentelella.scoped import request_scope, scope_of, using_scope
from djgentelella.tests.Computed_Test import DOUBLE

NAME = 'tests.scope_field'
HERE = __name__ + '.'


def resolver(request):
    match = request.resolver_match
    pk = match.kwargs.get('cat') if match is not None else None
    return ProductCategory.objects.filter(pk=pk).first() if pk else None


def provider(user, perm, scope, *, obj=None, request=None):
    """Who reads the rows of a category: whoever is named as it."""
    if isinstance(scope, ProductCategory):
        return user.username == scope.name
    return None


def page(request, cat):
    return HttpResponse('ok')


urlpatterns = [
    path('cat/<int:cat>/page/', page),
    path('cat/<int:cat>/', include('djgentelella.datasources.urls')),
    path('', include('djgentelella.urls')),
]


@override_settings(ROOT_URLCONF=__name__, GT_SCOPE_RESOLVER=HERE + 'resolver',
                   GT_DATASOURCE_URL_KWARGS=['cat'])
class ScopeFieldTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser('root')
        self.client.force_login(self.user)
        self.food = ProductCategory.objects.create(name='food')
        self.tools = ProductCategory.objects.create(name='tools')
        for name, category in (('ZFOOD1', self.food), ('ZFOOD2', self.food),
                               ('ZTOOL', self.tools), ('ZNONE', None)):
            Product.objects.create(name=name, price=2, category=category)
        self.register()
        self.addCleanup(unregister_datasource, NAME)

    def register(self, **kwargs):
        kwargs.setdefault('scope_field', 'category')
        self.source = ModelDataSource(Product, name=NAME,
                                      fields=['id', 'name', 'price', 'category'],
                                      **kwargs)
        register_datasource(self.source)

    def get(self, endpoint, scope=None, **params):
        url = '/gtapis/datasources/%s/%s' % (NAME, endpoint)
        if scope is not None:
            url = '/cat/%d%s' % (scope.pk, url)
        response = self.client.get(url, params)
        body = b''.join(response) if response.streaming else response.content
        self.assertEqual(response.status_code, 200, body[:300])
        return body.decode()

    def names(self, scope=None, **params):
        return sorted(row['name'] for row in
                      json.loads(self.get('rows', scope, **params))['data'])

    def test_the_rows_of_the_scope(self):
        self.assertEqual(self.names(self.food), ['ZFOOD1', 'ZFOOD2'])
        self.assertEqual(self.names(self.tools), ['ZTOOL'])
        self.assertEqual(self.names(), [])

    def test_nothing_crosses_in_any_endpoint(self):
        wanted = json.dumps({'group_by': ['name'], 'search': '', 'pivot': {
            'rows': 'name', 'columns': 'category'}, 'computed': [DOUBLE],
            'break': [{'column': 'name'}]})
        for endpoint, params in (
                ('rows', {'params': wanted}), ('aggregate', {'params': wanted}),
                ('pivot', {'params': wanted}),
                ('facets', {'columns': 'name,category', 'params': '{}'}),
                ('export', {'fmt': 'csv'}), ('export', {'fmt': 'json'}),
                ('rows', {'params': json.dumps({'search': 'ZTOOL'})}),
                ('rows', {'params': json.dumps({'filters': [
                    {'column': 'category', 'value': self.tools.pk}]})})):
            body = self.get(endpoint, self.food, **params)
            self.assertNotIn('ZTOOL', body.replace('"search": "ZTOOL"', ''),
                             (endpoint, params))
            self.assertNotIn('ZNONE', body)
        count = json.loads(self.get('aggregate', self.food, params='{}'))
        self.assertEqual(count, [{'count': 2}])

    def test_the_global_rows(self):
        self.register(scope_global=True)
        self.assertEqual(self.names(self.tools), ['ZNONE', 'ZTOOL'])
        self.assertEqual(self.names(), [])

    def test_by_the_model_of_the_scope(self):
        self.register(scope_field={'demoapp.productcategory': 'category',
                                   'demoapp.product': 'pk'})
        self.assertEqual(self.names(self.tools), ['ZTOOL'])
        product = Product.objects.get(name='ZNONE')
        request = RequestFactory().get('/')
        request.user = self.user
        with using_scope(request), using_scope(product):
            self.assertEqual([row.name for row in
                              self.source.get_queryset(request)], ['ZNONE'])
        with using_scope(request), using_scope(self.user):
            self.assertFalse(self.source.get_queryset(request).exists())

    def test_what_is_not_a_scope_has_no_rows(self):
        rows = Product.objects.all()
        for field, scope in (('category', None), ('category', self.user),
                             ('category', object()), ('nope', self.food),
                             ('name', self.food), ({}, self.food),
                             ('category', ProductCategory(name='new'))):
            self.assertFalse(scope_rows(rows, field, scope).exists(), (field, scope))
        self.assertEqual(scope_rows(rows, 'category', self.food).count(), 2)

    def test_computed_columns_stay_in_it(self):
        request = RequestFactory().get('/')
        request.user = self.user
        source = with_computed(self.source, {'computed': [DOUBLE]})
        with using_scope(request), using_scope(self.food):
            self.assertEqual(source.get_queryset(request).count(), 2)

    @override_settings(
        GT_PERMISSION_PROVIDERS=[HERE + 'provider'],
        AUTHENTICATION_BACKENDS=['djgentelella.scoped.ScopePermissionBackend',
                                 'django.contrib.auth.backends.ModelBackend'],
        MIDDLEWARE=['django.contrib.sessions.middleware.SessionMiddleware',
                    'django.contrib.auth.middleware.AuthenticationMiddleware',
                    'djgentelella.scoped.ScopeMiddleware'])
    def test_naming_another_scope_is_said_by_the_permissions(self):
        self.client.force_login(User.objects.create_user('food'))
        self.assertEqual(self.names(self.food), ['ZFOOD1', 'ZFOOD2'])
        url = '/cat/%d/gtapis/datasources/%s/rows' % (self.tools.pk, NAME)
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_the_urls_keep_the_prefix(self):
        request = RequestFactory().get('/cat/%d/page/' % self.food.pk)
        plain = datasource_url(NAME, request=request)
        self.assertFalse(plain.startswith('/cat/'))
        request.resolver_match = resolve(request.path)
        prefix = '/cat/%d/' % self.food.pk
        self.assertTrue(datasource_url(NAME, request=request).startswith(prefix))
        self.assertTrue(datasource_url(NAME, 'rows', request).endswith('/rows'))
        template = Template('{% load gtdatasources %}{% gt_datasource_url name %} '
                            "{% gt_facets name 'category' %}")
        html = template.render(Context({'request': request, 'name': NAME}))
        self.assertEqual(html.count(prefix), 2)
        html = template.render(Context({'name': NAME}))
        self.assertNotIn('/cat/', html)
        with override_settings(GT_DATASOURCE_URL_KWARGS=None):
            self.assertEqual(datasource_url(NAME, request=request), plain)

    def test_a_scope_of_the_url_asked_too_early(self):
        request = RequestFactory().get('/cat/%d/page/' % self.food.pk)
        request.resolver_match = None
        self.assertIsNone(request_scope(request))
        request.resolver_match = resolve(request.path)
        self.assertEqual(scope_of(request), self.food)
