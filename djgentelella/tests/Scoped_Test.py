"""Permissions on a context object (djgentelella.scoped): the rules, and the cases
agreed with the projects that need them."""

import asyncio
import subprocess
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

from asgiref.sync import async_to_sync
from django.contrib.auth.models import AnonymousUser, Group, User
from django.contrib.sites.models import Site
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse, StreamingHttpResponse
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from rest_framework.permissions import BasePermission
from rest_framework.test import APIRequestFactory, force_authenticate

from demoapp.models import Product, ProductCategory
from djgentelella import checks as gt_checks
from djgentelella.async_notification.attachments import _has_model_perm
from djgentelella.authorization import (
    ConditionRequest,
    authorization,
    evaluate_condition,
)
from djgentelella.datasources.base import ModelDataSource
from djgentelella.designs import engine
from djgentelella.designs.models import Page
from djgentelella.firmador_digital.access import SIGN, default_document_access
from djgentelella.flows import base as flows_base
from djgentelella.flows.models import FlowInstance, Task
from djgentelella.flows.tasks import create_task
from djgentelella.objectmanagement import AuthAllPermBaseObjectManagement
from djgentelella.parents import find_parent
from djgentelella.permission_management import AllPermissionByAction
from djgentelella.scoped import (
    ScopeMiddleware,
    current_scope,
    has_object_perm,
    has_object_perms,
    object_scope,
    prefetch_scopes,
    request_scope,
    scope_groups,
    using_scope,
)
from djgentelella.sites import site_request
from djgentelella.tests.Designs_Test import design
from djgentelella.tests.DesignsData_Test import grant

CHANGE, VIEW = 'demoapp.change_product', 'demoapp.view_product'

#: What the provider says: {(username, scope name, perm): answer}; perm '*'.
ROLES = {}
#: The containers: {name: [scope, ...] or None}.
PARENTS = {}
#: What was asked: (perm, scope, obj).
ASKED = []
#: What depends on the path: {(name, within name): containers}.
PATHS = {}


class Place:
    """Any object of a project."""

    def __init__(self, name):
        self.name = name

    def __repr__(self):
        return self.name


def name_of(scope):
    return getattr(scope, 'name', None)


def provider(user, perm, scope, *, obj=None, request=None):
    ASKED.append((perm, name_of(scope), name_of(obj)))
    if ROLES.get('boom') == name_of(scope) and scope is not None:
        raise RuntimeError('boom')
    for key in ((user.username, name_of(scope), perm),
                (user.username, name_of(scope), '*')):
        if key in ROLES:
            return ROLES[key]
    return None


def second(user, perm, scope, *, obj=None, request=None):
    return ROLES.get(('second', name_of(scope)))


def about(user, perm, scope, *, obj=None, request=None):
    """Grants on the object itself, not to enter its screen."""
    return ROLES.get((user.username, name_of(scope), perm)) \
        if obj is not None else None


def everywhere(user, perm, scope, *, obj=None, request=None):
    return ROLES.get((user.username, None, perm)) if scope is None else None


everywhere.global_scope = True


def strict(user, perm, scope, *, obj=None, request=None):
    """In a Site only what its roles say: never what is global."""
    if not isinstance(scope, Site):
        return None
    return ROLES.get((user.username, scope.name, perm), False)


def parents(scope, *, request=None, within=None):
    if (name_of(scope), name_of(within)) in PATHS:
        return PATHS[name_of(scope), name_of(within)]
    if PARENTS.get('boom') == name_of(scope):
        raise RuntimeError('boom')
    if PARENTS.get('endless'):
        return [Place('deeper')]
    return PARENTS.get(name_of(scope))


def resolver(request):
    if getattr(request, 'broken', False):
        raise RuntimeError('broken')
    return getattr(request, 'place', None)


class Batch:
    """A provider and its containers that answer many at once."""

    calls = 0
    single = 0

    def __call__(self, user, perm, scope, *, obj=None, request=None):
        Batch.single += 1
        return ROLES.get((user.username, name_of(scope), perm))

    def prefetch(self, user, perms, scopes):
        Batch.calls += 1
        return {(scope, perm): ROLES.get((user.username, name_of(scope), perm))
                for scope in scopes for perm in perms}


batch = Batch()


class BatchParents:
    calls = 0
    single = 0

    def __call__(self, scope, *, request=None, within=None):
        BatchParents.single += 1
        return PARENTS.get(name_of(scope))

    def prefetch(self, objects, request=None, within=None):
        BatchParents.calls += 1
        return {obj: PARENTS.get(name_of(obj)) for obj in objects}


batch_parents = BatchParents()

HERE = __name__ + '.'
BACKENDS = ['djgentelella.scoped.ScopePermissionBackend',
            'django.contrib.auth.backends.ModelBackend']
SETTINGS = {
    'AUTHENTICATION_BACKENDS': BACKENDS,
    'GT_PERMISSION_PROVIDERS': [HERE + 'provider'],
    'GT_SCOPE_PARENTS': HERE + 'parents',
    'GT_SCOPE_RESOLVER': HERE + 'resolver',
}


@override_settings(**SETTINGS)
class ScopedBase(TestCase):
    def setUp(self):
        for found in (ROLES, PARENTS, PATHS):
            found.clear()
        ASKED.clear()
        self.user = User.objects.create_user('ana')
        self.a, self.b, self.lab = Place('a'), Place('b'), Place('lab')

    def again(self, *perms):
        """The user read again, with ``perms`` global."""
        return grant(User.objects.get(pk=self.user.pk), *perms)

    def request(self, place=None, user=None):
        request = RequestFactory().get('/')
        request.user = user or self.user
        request.place = place
        return request


class RuleTests(ScopedBase):
    def test_it_grants_and_denies_in_its_scope(self):
        ROLES['ana', 'a', CHANGE] = True
        ROLES['ana', 'b', CHANGE] = False
        user = self.again()
        with using_scope(self.a):
            self.assertTrue(user.has_perm(CHANGE))
            self.assertFalse(user.has_perm(VIEW))
        with using_scope(self.b):
            self.assertFalse(user.has_perm(CHANGE))
        self.assertFalse(user.has_perm(CHANGE))

    def test_denying_takes_a_global_permission_away(self):
        ROLES['ana', 'b', CHANGE] = False
        PARENTS['a'] = []
        user = self.again(CHANGE)
        self.assertTrue(user.has_perm(CHANGE))
        with using_scope(self.a):
            self.assertTrue(user.has_perm(CHANGE))
        with using_scope(self.b):
            self.assertFalse(user.has_perm(CHANGE))
            self.assertTrue(has_object_perm(user, CHANGE, self.a))

    def test_a_superuser_and_an_inactive_user(self):
        ROLES['root', 'a', '*'] = False
        ROLES['ana', 'a', '*'] = True
        root = User.objects.create_superuser('root')
        with using_scope(self.a):
            self.assertTrue(root.has_perm(CHANGE))
            self.user.is_active = False
            self.assertFalse(self.user.has_perm(CHANGE))
            self.assertFalse(AnonymousUser().has_perm(CHANGE))
        self.assertEqual(ASKED, [])

    @override_settings(GT_PERMISSION_PROVIDERS=[HERE + 'provider', HERE + 'second'])
    def test_in_one_scope_denying_wins(self):
        for mine, other, expected in ((True, False, False), (False, True, False),
                                      (True, None, True), (None, True, True),
                                      (None, None, False)):
            ROLES['ana', 'a', CHANGE], ROLES['second', 'a'] = mine, other
            with using_scope(self.a):
                self.assertEqual(self.again().has_perm(CHANGE), expected,
                                 (mine, other))

    def test_among_siblings_granting_wins(self):
        PARENTS['lab'] = [self.a, self.b]
        ROLES['ana', 'a', CHANGE], ROLES['ana', 'b', CHANGE] = False, True
        self.assertTrue(has_object_perm(self.again(), CHANGE, self.lab))
        ROLES['ana', 'b', CHANGE] = None
        self.assertFalse(has_object_perm(self.again(CHANGE), CHANGE, self.lab))

    def test_the_nearest_level_decides(self):
        PARENTS['lab'], PARENTS['a'] = [self.a], [self.b]
        ROLES['ana', 'b', CHANGE] = True
        user = self.again()
        self.assertTrue(has_object_perm(user, CHANGE, self.lab))
        ROLES['ana', 'a', CHANGE] = False
        self.assertFalse(has_object_perm(user, CHANGE, self.lab))
        ROLES['ana', 'lab', CHANGE] = True
        self.assertTrue(has_object_perm(user, CHANGE, self.lab))

    def test_a_diamond_and_its_own_container_are_no_error(self):
        root = Place('root')
        PARENTS.update(lab=[self.a, self.b, self.lab], a=[root], b=[root],
                       root=[root])
        ROLES['ana', 'root', CHANGE] = True
        self.assertTrue(has_object_perm(self.again(), CHANGE, self.lab))
        self.assertEqual([scope for _p, scope, _o in ASKED].count('root'), 1)

    @override_settings(GT_SCOPE_MAX_DEPTH=5)
    def test_an_endless_chain_denies(self):
        PARENTS['endless'] = True
        with self.assertLogs('djgentelella.scoped', 'ERROR'):
            self.assertFalse(has_object_perm(self.again(CHANGE), CHANGE, self.lab))

    def test_what_fails_denies(self):
        user = self.again(CHANGE)
        ROLES['boom'] = 'a'
        with self.assertLogs('djgentelella.scoped', 'ERROR'), using_scope(self.a):
            self.assertFalse(user.has_perm(CHANGE))
        ROLES.clear()
        for answer in ('yes', 1, 0, [], object()):
            ROLES['ana', 'a', CHANGE] = answer
            with self.assertLogs('djgentelella.scoped', 'ERROR'), using_scope(self.a):
                self.assertFalse(user.has_perm(CHANGE), answer)
        ROLES.clear()
        PARENTS['boom'] = 'lab'
        with self.assertLogs('djgentelella.scoped', 'ERROR'):
            self.assertFalse(has_object_perm(user, CHANGE, self.lab))
        PARENTS.clear()
        PARENTS['lab'] = 'not a list'
        with self.assertLogs('djgentelella.scoped', 'ERROR'):
            self.assertFalse(has_object_perm(user, CHANGE, self.lab))
        request = self.request(self.a)
        request.broken = True
        with self.assertLogs('djgentelella.scoped', 'ERROR'), using_scope(request):
            self.assertFalse(user.has_perm(CHANGE))
            self.assertFalse(has_object_perm(user, CHANGE, self.lab))

    def test_an_object_that_does_not_know_where_it_is(self):
        ROLES['ana', 'a', CHANGE] = False
        user = self.again(CHANGE)
        with using_scope(self.request(self.a)):
            # It does not escape the restriction of the context...
            self.assertFalse(has_object_perm(user, CHANGE, self.lab))
            # ... one that knows has nothing to do with it.
            PARENTS['lab'] = []
            self.assertTrue(has_object_perm(user, CHANGE, self.lab))
            self.assertFalse(user.has_perm(CHANGE))

    def test_the_object_of_another_context(self):
        ROLES['ana', 'a', CHANGE] = True
        PARENTS['lab'] = [self.b]
        user = self.again()
        with using_scope(self.request(self.a)):
            self.assertTrue(user.has_perm(CHANGE))
            self.assertFalse(has_object_perm(user, CHANGE, self.lab))
            self.assertFalse(user.has_perm(CHANGE, self.lab))
            self.assertFalse(has_object_perms(user, [CHANGE, VIEW], self.lab))

    @override_settings(GT_PERMISSION_PROVIDERS=[HERE + 'about'])
    def test_entering_a_screen_is_not_the_object(self):
        ROLES['ana', 'a', CHANGE] = True
        user = self.again()
        with using_scope(self.request(self.a)):
            self.assertFalse(user.has_perm(CHANGE))
        self.assertTrue(has_object_perm(user, CHANGE, self.a))

    def test_the_provider_gets_the_object_in_both_questions(self):
        PARENTS['lab'] = [self.a]
        has_object_perm(self.again(), CHANGE, self.lab)
        self.assertEqual({obj for _perm, _scope, obj in ASKED}, {'lab'})

    @override_settings(GT_SCOPE_FALLBACK=False)
    def test_without_the_other_backends(self):
        user = self.again(CHANGE)
        with using_scope(self.request(self.a)):
            # A screen goes on to them...
            self.assertTrue(user.has_perm(CHANGE))
            PARENTS['lab'] = [self.b]
            # ... an object that knows where it is does not.
            self.assertFalse(has_object_perm(user, CHANGE, self.lab))
            PARENTS['lab'] = None
            self.assertTrue(has_object_perm(user, CHANGE, self.lab))

    def test_the_path_of_the_request(self):
        """A laboratory of A shared with B: the role in B counts through B."""
        ROLES['ana', 'b', CHANGE] = True
        PATHS['lab', 'a'], PATHS['lab', 'b'] = [self.a], [self.b]
        user = self.again()
        for place, expected in ((self.a, False), (self.b, True)):
            with using_scope(self.request(place)):
                self.assertEqual(has_object_perm(user, CHANGE, self.lab), expected)

    def test_a_reader_below_is_not_an_administrator_above(self):
        PARENTS['a'] = [self.b]
        ROLES['ana', 'b', CHANGE], ROLES['ana', 'a', CHANGE] = True, False
        self.assertFalse(has_object_perm(self.again(), CHANGE, self.a))
        self.assertTrue(has_object_perm(self.again(), CHANGE, self.b))

    def test_a_role_below_gives_nothing_above(self):
        PARENTS['lab'] = [self.a]
        ROLES['ana', 'lab', CHANGE] = True
        self.assertTrue(has_object_perm(self.again(), CHANGE, self.lab))
        self.assertFalse(has_object_perm(self.again(), CHANGE, self.a))

    @override_settings(GT_PERMISSION_PROVIDERS=[HERE + 'everywhere'])
    def test_a_provider_that_also_answers_without_a_context(self):
        ROLES['ana', None, CHANGE] = True
        self.assertTrue(self.again().has_perm(CHANGE))
        # The last level where there is a context, too.
        with using_scope(self.a):
            self.assertTrue(self.again().has_perm(CHANGE))
        # Denying there stops the other backends, in a command or a worker.
        ROLES['ana', None, CHANGE] = False
        user = self.again(CHANGE)
        self.assertFalse(user.has_perm(CHANGE))
        self.assertFalse(async_to_sync(user.ahas_perm)(CHANGE))
        PARENTS['lab'] = []
        self.assertFalse(has_object_perm(user, CHANGE, self.lab))

    def test_without_a_context_the_global_ones_count(self):
        ROLES['ana', 'a', CHANGE] = False
        self.assertTrue(self.again(CHANGE).has_perm(CHANGE))
        self.assertEqual(ASKED, [])
        with override_settings(DEBUG=True), self.assertLogs(
                'djgentelella.scoped', 'WARNING'):
            self.again(CHANGE).has_perm(CHANGE)

    def test_the_modules(self):
        ROLES['ana', 'a', CHANGE] = True
        ROLES['ana', 'b', '*'] = False
        user = self.again(VIEW)
        with using_scope(self.a):
            self.assertTrue(user.has_module_perms('demoapp'))
        with using_scope(self.b):
            self.assertFalse(user.has_module_perms('demoapp'))
        self.assertTrue(user.has_module_perms('demoapp'))
        self.assertFalse(user.has_module_perms('auth'))

    def test_a_session_may_name_the_backend(self):
        user = self.again(CHANGE)
        self.client.force_login(user)
        self.assertEqual(self.client.session['_auth_user_id'], str(user.pk))
        request = self.client.get('/').wsgi_request
        self.assertEqual(request.user, user)

    def test_asynchronously(self):
        ROLES['ana', 'a', CHANGE] = False
        user = self.again(CHANGE)
        with using_scope(self.a):
            self.assertFalse(async_to_sync(user.ahas_perm)(CHANGE))
        self.assertTrue(async_to_sync(user.ahas_perm)(CHANGE))

    def test_contexts_nest_and_close(self):
        with using_scope(self.a):
            with using_scope(self.b):
                self.assertIs(current_scope(), self.b)
                with object_scope(self.lab):
                    self.assertIs(current_scope(), self.lab)
            self.assertIs(current_scope(), self.a)
            with self.assertRaises(RuntimeError), using_scope(self.b):
                raise RuntimeError
            self.assertIs(current_scope(), self.a)
        self.assertIsNone(current_scope())

    @override_settings(GT_PERMISSION_PROVIDERS=[])
    def test_without_providers_nothing_changes(self):
        ROLES['ana', 'a', CHANGE] = False
        with using_scope(self.a):
            self.assertTrue(self.again(CHANGE).has_perm(CHANGE))
            self.assertTrue(has_object_perm(self.again(CHANGE), CHANGE, self.lab))
            self.assertFalse(self.again().has_module_perms('auth'))
        self.assertEqual(ASKED, [])


@override_settings(GT_PERMISSION_PROVIDERS=[HERE + 'batch'],
                   GT_SCOPE_PARENTS=HERE + 'batch_parents')
class PrefetchTests(ScopedBase):
    def test_many_objects_at_once(self):
        labs = [Place('lab%d' % index) for index in range(50)]
        PARENTS.update({lab.name: [self.a] for lab in labs})
        PARENTS['a'] = [self.b]
        ROLES['ana', 'b', CHANGE] = True
        ROLES['ana', 'lab7', CHANGE] = False
        Batch.calls = Batch.single = BatchParents.calls = BatchParents.single = 0
        user = self.again()
        with prefetch_scopes(user, [CHANGE], labs):
            found = [has_object_perm(user, CHANGE, lab) for lab in labs]
        self.assertEqual(found.count(False), 1)
        self.assertFalse(found[7])
        self.assertEqual((Batch.calls, Batch.single, BatchParents.single), (1, 0, 0))
        self.assertLessEqual(BatchParents.calls, 4)

    def test_it_lives_the_with_and_is_not_for_screens(self):
        ROLES['ana', 'a', CHANGE] = True
        user = self.again()
        with prefetch_scopes(user, [CHANGE], [self.a]):
            ROLES['ana', 'a', CHANGE] = False
            self.assertTrue(has_object_perm(user, CHANGE, self.a))
            with using_scope(self.a):
                self.assertFalse(user.has_perm(CHANGE))
        self.assertFalse(has_object_perm(user, CHANGE, self.a))

    def test_one_that_fails_is_asked_one_by_one(self):
        ROLES['ana', 'a', CHANGE] = True
        user = self.again()
        batch.prefetch = lambda *args: 1 / 0
        self.addCleanup(batch.__dict__.pop, 'prefetch')
        with self.assertLogs('djgentelella.scoped', 'ERROR'), \
                prefetch_scopes(user, [CHANGE], [self.a]):
            self.assertTrue(has_object_perm(user, CHANGE, self.a))


class MiddlewareTests(ScopedBase):
    def test_the_scope_of_the_request(self):
        ROLES['ana', 'a', CHANGE] = True
        user = self.again()

        def view(request):
            return HttpResponse(str(user.has_perm(CHANGE)))

        middleware = ScopeMiddleware(view)
        self.assertEqual(middleware(self.request(self.a)).content, b'True')
        self.assertEqual(middleware(self.request(self.b)).content, b'False')
        self.assertIsNone(current_scope())

    def test_a_streamed_response_is_read_in_it(self):
        ROLES['ana', 'a', CHANGE] = False
        user = self.again(CHANGE)

        def rows():
            for _index in range(3):
                yield str(user.has_perm(CHANGE))

        response = ScopeMiddleware(lambda request: StreamingHttpResponse(rows()))(
            self.request(self.a))
        self.assertIsNone(current_scope())
        chunks = []
        for chunk in response.streaming_content:
            self.assertIsNone(current_scope())
            chunks.append(chunk)
        self.assertEqual(chunks, [b'False'] * 3)

    def test_asynchronous(self):
        seen = []

        async def view(request):
            await asyncio.sleep(0)
            seen.append(current_scope())

            async def rows():
                for _index in range(2):
                    seen.append(current_scope())
                    yield 'x'
            return StreamingHttpResponse(rows())

        async def run(place):
            response = await ScopeMiddleware(view)(self.request(place))
            return [chunk async for chunk in response.streaming_content]

        async def both():
            return await asyncio.gather(run(self.a), run(self.b))

        async_to_sync(both)()
        self.assertEqual(seen.count(self.a), 3)
        self.assertEqual(seen.count(self.b), 3)

    def test_two_threads_do_not_share_it(self):
        found = []
        with using_scope(self.a):
            thread = threading.Thread(target=lambda: found.append(current_scope()))
            thread.start()
            thread.join()
        self.assertEqual(found, [None])

    @override_settings(GT_SCOPE_RESOLVER=None, ALLOWED_HOSTS=['*'])
    def test_the_site_and_one_set_later(self):
        Site.objects.clear_cache()
        one = Site.objects.create(domain='one.example', name='one')
        two = Site.objects.create(domain='two.example', name='two')
        request = RequestFactory().get('/', HTTP_HOST='one.example')
        self.assertEqual(request_scope(request), one)
        request.site = two
        self.assertEqual(request_scope(request), two)
        request.site = object()
        self.assertIsNone(request_scope(request))

    def test_read_once(self):
        calls = []
        with override_settings(GT_SCOPE_RESOLVER=lambda request: calls.append(1)):
            request = self.request()
            with using_scope(request):
                for _index in range(3):
                    self.user.has_perm(CHANGE)
        self.assertEqual(len(calls), 1)


@override_settings(GT_PERMISSION_PROVIDERS=[HERE + 'strict'], GT_SCOPE_RESOLVER=None,
                   GT_SCOPE_PARENTS=None, ALLOWED_HOSTS=['*'])
class StrictSiteTests(ScopedBase):
    """In a Site only the roles of that Site count."""

    def setUp(self):
        super().setUp()
        Site.objects.clear_cache()
        self.one = Site.objects.create(domain='one.example', name='one')
        self.two = Site.objects.create(domain='two.example', name='two')
        ROLES['ana', 'one', CHANGE] = True

    def test_a_role_of_one_gives_nothing_in_the_other(self):
        user = self.again(CHANGE, VIEW)
        with using_scope(site_request(self.one, user)):
            self.assertTrue(user.has_perm(CHANGE))
            self.assertFalse(user.has_perm(VIEW))
        with using_scope(site_request(self.two, user)):
            self.assertFalse(user.has_perm(CHANGE))

    def test_a_row_without_a_site(self):
        user = self.again()
        category = ProductCategory.objects.create(name='c')
        product = Product.objects.create(name='p', price=1, category=category)
        for site, expected in ((self.one, True), (self.two, False)):
            with using_scope(site_request(site, user)):
                self.assertEqual(has_object_perm(user, CHANGE, product), expected)

    def test_conditions_on_behalf_of_someone(self):
        user = self.again()
        condition = {'perm': CHANGE}
        for site, expected in ((self.one, True), (self.two, False)):
            self.assertEqual(evaluate_condition(
                condition, ConditionRequest(user=user, site=site)), expected)
            self.assertEqual(evaluate_condition(
                condition, site_request(site, user)), expected)
        # Also from the request of another Site.
        with using_scope(site_request(self.two, user)):
            self.assertTrue(evaluate_condition(condition, site_request(self.one, user)))
        # And an explicit context of code stays.
        request = site_request(self.two, user)
        with using_scope(request), using_scope(self.one):
            self.assertTrue(evaluate_condition(condition, request))

    def test_a_data_source(self):
        user = self.again()
        source = ModelDataSource(Product, name='s', perms=[CHANGE])
        with using_scope(site_request(self.one, user)):
            self.assertTrue(source.has_permission(site_request(self.one, user)))
            self.assertFalse(source.has_permission(site_request(self.two, user)))

    @override_settings(GT_DESIGNS_ALLOW_TEMPLATES=True)
    def test_the_trust_of_a_publisher_is_of_the_site_of_the_page(self):
        ROLES['ana', 'one', 'gtdesigns.publish_template'] = True
        user = self.again()
        for site, trusted in ((self.one, True), (self.two, False)):
            page = Page.objects.create(path='x', site=site, document=design(),
                                       updated_by=user)
            # Whoever asks, and from wherever.
            with using_scope(self.one):
                self.assertEqual(engine.page_trust(page)[0], trusted)
                self.assertEqual(engine.cached_page_trust(page)[0], trusted)
        # Moved without saving it: not the trust of the other Site.
        one = Page.objects.get(site=self.one)
        self.assertTrue(engine.cached_page_trust(one)[0])
        Page.objects.filter(pk=one.pk).update(site=self.two, path='y')
        self.assertFalse(engine.cached_page_trust(Page.objects.get(pk=one.pk))[0])
        page.site = None
        page.save()
        with using_scope(self.one):
            self.assertFalse(engine.page_trust(page)[0])

    def test_the_cache_of_an_authorization_is_of_its_scope(self):
        @authorization('tests.scoped.can')
        def can(request, obj=None):
            return request.user.has_perm(CHANGE)

        request = site_request(self.one, self.again())
        condition = {'auth': 'tests.scoped.can'}
        with using_scope(self.one):
            self.assertTrue(evaluate_condition(condition, request))
        with using_scope(request), using_scope(self.two):
            self.assertFalse(evaluate_condition(condition, request))


class PlacesTests(ScopedBase):
    """The places of djgentelella that ask about an object."""

    def setUp(self):
        super().setUp()
        self.category = ProductCategory.objects.create(name='cat')
        self.product = Product.objects.create(name='p', price=1,
                                              category=self.category)
        PARENTS['p'] = [self.a]
        PARENTS['cat'] = [self.a]

    def test_conditions(self):
        ROLES['ana', 'a', CHANGE] = False
        user = self.again(CHANGE)
        request = self.request(self.b, user)
        self.assertTrue(evaluate_condition({'perm': CHANGE}, request))
        self.assertFalse(evaluate_condition({'perm': CHANGE}, request, self.product))

    def test_a_parent(self):
        ROLES['ana', 'a', 'demoapp.view_productcategory'] = True
        user = self.again()
        rows = ProductCategory.objects.all()
        perms = ['demoapp.view_productcategory']
        self.assertEqual(find_parent(user, rows, self.category.pk, perms),
                         self.category)
        ROLES.clear()
        with self.assertRaises(PermissionDenied):
            find_parent(user, rows, self.category.pk, perms)

    def test_the_old_pattern_is_gone(self):
        """``has_perm(p) or has_perm(p, obj)`` would grant with the first."""
        ROLES['ana', 'a', CHANGE] = False
        user = self.again(CHANGE)
        with using_scope(self.request(self.b, user)):
            self.assertTrue(user.has_perm(CHANGE))
            self.assertFalse(_has_model_perm(user, self.product, 'change'))
            self.assertFalse(default_document_access(user, self.product, 'x', SIGN))

    def test_the_permission_classes_are_cooperative(self):
        class Refuse(BasePermission):
            def has_permission(self, request, view):
                return False

        class Both(AllPermissionByAction, Refuse):
            pass

        class Products(AuthAllPermBaseObjectManagement):
            queryset = Product.objects.all()
            permission_classes = (Both,)
            perms = {'detail_template': [VIEW]}

        request = APIRequestFactory().get('/')
        force_authenticate(request, self.again(VIEW))
        view = Products.as_view({'get': 'detail_template'})
        self.assertEqual(view(request).status_code, 403)
        Products.permission_classes = (AllPermissionByAction,)
        self.assertEqual(view(request).status_code, 200)

    def test_row_actions_ask_in_the_context(self):
        class Products(AuthAllPermBaseObjectManagement):
            queryset = Product.objects.all()
            perms = {}
            row_actions = {'update': {'perms': [CHANGE]}}

        ROLES['ana', 'a', CHANGE] = False
        viewset = Products()
        viewset.request = SimpleNamespace(user=self.again(CHANGE))
        self.assertFalse(viewset.row_action_allowed('update', self.product))
        other = Product.objects.create(name='q', price=1, category=self.category)
        self.assertTrue(viewset.row_action_allowed('update', other))


def groups_by_site(user, site):
    """The groups named as the Site."""
    return user.groups.filter(name=site.name) if site is not None \
        else user.groups.none()


def groups_by_scope(user, scope):
    return user.groups.filter(name=name_of(scope))


class FlowTests(ScopedBase):
    def setUp(self):
        super().setUp()
        Site.objects.clear_cache()
        self.one = Site.objects.create(domain='one.example', name='one')
        self.two = Site.objects.create(domain='two.example', name='two')
        self.group = Group.objects.create(name='one')
        self.user.groups.add(self.group)

    def task(self, site):
        instance = FlowInstance.objects.create(
            flow='tests.scoped', site=site, content_type_id=1, object_id=str(
                site.pk if site else 0), state='x')
        return create_task(obj=None, instance=instance, title='t',
                           groups=[self.group])

    def test_the_inbox_by_site(self):
        mine, other = self.task(self.one), self.task(self.two)
        self.assertEqual(set(Task.objects.for_user(self.user)), {mine, other})
        self.assertTrue(other.is_potential_owner(self.user))
        with override_settings(GT_SITE_GROUPS_RESOLVER=HERE + 'groups_by_site'):
            self.assertEqual(set(Task.objects.for_user(self.user)), {mine})
            self.assertTrue(mine.is_potential_owner(self.user))
            self.assertFalse(other.is_potential_owner(self.user))
            self.assertFalse(other.can_view(self.user))

    @override_settings(GT_SCOPE_GROUPS_RESOLVER=HERE + 'groups_by_scope')
    def test_the_groups_of_an_object(self):
        self.assertEqual(list(scope_groups(self.user, Place('one'))), [self.group])
        self.assertEqual(list(scope_groups(self.user, Place('x'))), [])
        self.assertEqual(list(scope_groups(self.user, site=self.one)), [self.group])
        self.assertFalse(self.task(self.two).is_potential_owner(self.user))

    def test_a_transition_is_asked_about_its_object(self):
        flow = flows_base.get_flow('tests.kanban')
        product = Product.objects.create(name='p', price=1)
        step = flow.get_transition('start')
        user = self.again(CHANGE)
        self.assertTrue(flow.check(step, product, user)[0])
        ROLES['ana', 'a', CHANGE] = False
        PARENTS['p'] = [self.a]
        self.assertFalse(flow.check(step, product, user)[0])
        # Whoever lost the role between seeing it and running it.
        with self.assertRaises(PermissionDenied):
            flow.run(product, 'start', user)

    @override_settings(GT_PERMISSION_PROVIDERS=[HERE + 'strict'],
                       GT_SCOPE_RESOLVER=None, GT_SCOPE_PARENTS=None)
    def test_without_a_request_the_site_of_the_instance(self):
        flow = flows_base.get_flow('tests.kanban')
        product = Product.objects.create(name='p', price=1)
        flow.start(product)
        FlowInstance.objects.filter(object_id=str(product.pk)).update(site=self.two)
        step = flow.get_transition('start')
        user = self.again(CHANGE)
        self.assertFalse(flow.check(step, product, user)[0])
        ROLES['ana', 'two', CHANGE] = True
        self.assertTrue(flow.check(step, product, user)[0])


class EarlyImportTests(SimpleTestCase):
    def test_imported_before_the_registry_is_ready(self):
        """As an AppConfig that registers sources, lists or authorizations."""
        code = ('import django.conf; django.conf.settings.configure();'
                'import djgentelella.scoped, djgentelella.lov;'
                'import djgentelella.authorization, djgentelella.datasources.base;'
                'import djgentelella.datasources.export;'
                'import djgentelella.datasources.breaks')
        result = subprocess.run([sys.executable, '-c', code], capture_output=True,
                                text=True, cwd=Path(__file__).parents[2])
        self.assertEqual(result.returncode, 0, result.stderr[-2000:])


class ScopedCheckTests(SimpleTestCase):
    def ids(self, **settings):
        with override_settings(**{**SETTINGS, **settings}):
            return [item.id for item in gt_checks.check_scoped_permissions()]

    def test_the_checks(self):
        auth = 'django.contrib.auth.middleware.AuthenticationMiddleware'
        scope = 'djgentelella.scoped.ScopeMiddleware'
        site = 'django.contrib.sites.middleware.CurrentSiteMiddleware'
        self.assertEqual(self.ids(GT_PERMISSION_PROVIDERS=[]), [])
        self.assertEqual(self.ids(MIDDLEWARE=[auth, site, scope]), [])
        self.assertEqual(self.ids(MIDDLEWARE=[auth]), ['djgentelella.W003'])
        self.assertEqual(self.ids(MIDDLEWARE=[scope, auth]), ['djgentelella.W004'])
        self.assertEqual(self.ids(MIDDLEWARE=[auth, scope, site]),
                         ['djgentelella.W004'])
        for backends in (BACKENDS[::-1], BACKENDS[1:]):
            self.assertIn('djgentelella.E002', self.ids(
                MIDDLEWARE=[auth, scope], AUTHENTICATION_BACKENDS=backends))
        self.assertEqual(self.ids(MIDDLEWARE=[auth, scope],
                                  GT_PERMISSION_PROVIDERS=['no.such.provider']),
                         ['djgentelella.E003'])
