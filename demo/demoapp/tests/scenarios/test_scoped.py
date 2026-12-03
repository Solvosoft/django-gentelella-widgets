"""Invariant: with roles by context (djgentelella.scoped), no endpoint pays
attention to what is global. Where the context denies, whoever has every global
permission gets what nobody gets; where it grants, nobody gets what they get."""

import logging

from django.conf import settings
from django.contrib.auth.models import Permission, User
from django.contrib.sites.models import Site
from django.core.cache import cache
from django.test import override_settings, tag

from djgentelella.designs import engine

from .base import HOST_A, HOST_B, ScenarioCase, endpoint, nodes, plain_urls

#: What the provider says in each Site, by name.
SAYS = {}


def provider(user, perm, scope, *, obj=None, request=None):
    return SAYS.get(scope.name) if isinstance(scope, Site) else None


#: They answer by themselves, not by permissions (the session, a counter...).
SKIP = ('accounts/', '/admin/logout', 'i18n', 'jsi18n', 'schema', 'redoc', 'swagger')


@tag('scenarios')
@override_settings(
    GT_PERMISSION_PROVIDERS=[__name__ + '.provider'],
    AUTHENTICATION_BACKENDS=['djgentelella.scoped.ScopePermissionBackend',
                             *settings.AUTHENTICATION_BACKENDS],
    MIDDLEWARE=[*settings.MIDDLEWARE, 'djgentelella.scoped.ScopeMiddleware'])
class ScopedPermissionTests(ScenarioCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.everything = User.objects.create_user('scoped_everything', is_staff=True)
        cls.everything.user_permissions.set(Permission.objects.all())
        cls.nothing = User.objects.create_user('scoped_nothing', is_staff=True)

    def setUp(self):
        super().setUp()
        SAYS.clear()
        engine.clear_cache()
        cache.clear()
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)

    def surfaces(self):
        urls = [url for url in plain_urls() if not any(part in url for part in SKIP)]
        for page, node_id, _build in nodes():
            urls += [endpoint(page, node_id), endpoint(page, node_id, '_html/'),
                     endpoint(page, node_id, '1/'),
                     endpoint(page, node_id, '1/run/activate/')]
        return list(dict.fromkeys(urls))

    def statuses(self, user, host):
        client = self.client_class(raise_request_exception=False)
        client.force_login(user)
        found = {}
        for url in self.surfaces():
            found[url, 'get'] = client.get(url, headers={'host': host}).status_code
            if '/gtapis/designs/' in url:
                found[url, 'post'] = client.post(
                    url, {}, content_type='application/json',
                    headers={'host': host}).status_code
                found[url, 'delete'] = client.delete(
                    url, headers={'host': host}).status_code
        return found

    def differences(self, one, other):
        return {key: (value, other[key]) for key, value in one.items()
                if value != other[key]}

    def test_denied_is_as_having_nothing(self):
        nothing = self.statuses(self.nothing, HOST_B)
        SAYS['Sur'] = False
        self.assertEqual(self.differences(self.statuses(self.everything, HOST_B),
                                          nothing), {})

    def test_there_is_something_to_deny(self):
        everything = self.statuses(self.everything, HOST_A)
        nothing = self.statuses(self.nothing, HOST_A)
        self.assertGreater(len(self.differences(everything, nothing)), 20)

    def test_granted_is_as_having_everything(self):
        with_all = self.statuses(self.everything, HOST_A)
        SAYS['Norte'] = True
        # Only what reads: the requests of the first may have deleted the rows.
        granted = self.statuses(self.nothing, HOST_A)
        found = self.differences(granted, with_all)
        wrong = {key: value for key, value in found.items()
                 if key[1] == 'get' and value[0] in (401, 403)}
        self.assertEqual(wrong, {})
