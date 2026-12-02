"""What the scenarios share: the demo loaded, two Sites, the actors, and the
surfaces -- every URL and every endpoint of every published design page --
read from the registries, so a new one is covered without touching a test."""

import io
from contextlib import redirect_stderr, redirect_stdout

from django.contrib.auth.models import Group, Permission, User
from django.contrib.sites.models import Site
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import get_resolver, reverse

from djgentelella.designs import engine
from djgentelella.designs.models import Page
from djgentelella.models import Notification

HOST_A, HOST_B = 'norte.example', 'sur.example'
#: In a row of the other Site: must never be in an answer.
SECRET = 'ZQXSECRET'


def walk(patterns, prefix=''):
    for pattern in patterns:
        text = prefix + str(pattern.pattern)
        if hasattr(pattern, 'url_patterns'):
            yield from walk(pattern.url_patterns, text)
        else:
            yield text


def plain_urls():
    """The URLs of the project that take no parameter."""
    found = set()
    for text in walk(get_resolver().url_patterns):
        text = text.replace('^', '').replace('$', '').replace('\\Z', '')
        text = text.replace('\\.', '.').replace('/?', '/')
        if not any(char in text for char in '<(?[*+') and 'logout' not in text:
            found.add('/' + text)
    return sorted(found)


def nodes():
    """``(page, node id, build)`` of every node with an endpoint, of every
    published page that resolves."""
    for page in Page.objects.filter(is_published=True).order_by('path'):
        resolved, errors = engine.resolve_page(page)
        if errors:
            continue
        for node_id, node in resolved.nodes.items():
            if node.build is not None and getattr(node, 'component', None) and \
                    node.component.endpoints(node.build):
                yield page, node_id, node.build


def endpoint(page, node_id, rest=''):
    return reverse('gt-design-endpoint', kwargs={
        'page_id': page.pk, 'node_id': node_id, 'rest': rest})


@override_settings(ALLOWED_HOSTS=['*'], LANGUAGE_CODE='en', PASSWORD_HASHERS=[
    'django.contrib.auth.hashers.MD5PasswordHasher'])
class ScenarioCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            call_command('createdemo')
        Site.objects.clear_cache()
        cls.site_a = Site.objects.create(domain=HOST_A, name='Norte')
        cls.site_b = Site.objects.create(domain=HOST_B, name='Sur')
        # A table without rows hides what its pagination does with them.
        cls.admin = User.objects.create_superuser('scenario_admin', '', 'x')
        Notification.objects.create(user=cls.admin, description='x', link='/',
                                    message_type='info')
        cls.nobody = User.objects.create_user('scenario_nobody', '', 'x')
        cls.auditor = User.objects.create_user('scenario_auditor', '', 'x')
        group, _created = Group.objects.get_or_create(name='Scenario auditors')
        group.permissions.set(Permission.objects.filter(
            codename__startswith='view_'))
        cls.auditor.groups.add(group)

    def setUp(self):
        Site.objects.clear_cache()
        self.client.raise_request_exception = False

    def login(self, user):
        if user is None:
            self.client.logout()
        else:
            self.client.force_login(user)
