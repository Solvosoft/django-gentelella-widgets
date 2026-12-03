"""Invariants of the roles, through every endpoint of every published page and
every URL (scenarios B1, B7): without permissions nothing is seen, and who may
only look changes nothing, whatever the channel."""

import hashlib
import json
import logging

from django.apps import apps
from django.core import serializers
from django.db import models
from django.test import override_settings, tag

from djgentelella.datasources.base import get_datasource
from djgentelella.designs.models import Page
from djgentelella.menu import export_tree, import_tree

from .base import HOST_A, SECRET, ScenarioCase, endpoint, nodes, plain_urls

#: Tables a request may write without being the user's change.
NOISE = {'sessions.session', 'admin.logentry'}
#: A page of the demo whose purpose is to write on a GET.
WRITES_ON_GET = {'/create/notification'}
METHODS = ('post', 'put', 'patch', 'delete')


def fingerprint():
    """``{model label: hash of its rows}`` of the whole database."""
    found = {}
    for model in apps.get_models():
        label = model._meta.label_lower
        if label in NOISE or model._meta.proxy:
            continue
        text = serializers.serialize('json', model._base_manager.order_by('pk'))
        if label == 'auth.user':
            text = json.dumps([{key: value for key, value in row['fields'].items()
                                if key != 'last_login'} for row in json.loads(text)])
        found[label] = hashlib.sha256(text.encode()).hexdigest()
    return found


@tag('scenarios')
class RoleTests(ScenarioCase):
    def setUp(self):
        super().setUp()
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)

    def bodies(self, build):
        """A body for the form of the node: the values of a row that exists."""
        model = getattr(build, 'model', None)
        row = model._default_manager.first() if model is not None else None
        if row is None:
            return 1, {}
        data = json.loads(serializers.serialize('json', [row]))[0]['fields']
        data = {name: value for name, value in data.items() if value is not None}
        data.update(confirm='yes', transition='start', wizard_action='finish',
                    rows=[{'id': row.pk, **data}], deleted=[row.pk])
        return row.pk, data

    def test_who_may_only_look_changes_nothing(self):
        self.login(self.auditor)
        before, asked = fingerprint(), 0
        for page, node_id, build in nodes():
            pk, data = self.bodies(build)
            for rest in ('', '%s/' % pk, 'save/', 'create/', '%s/update/' % pk,
                         '%s/delete/' % pk, '%s/move/' % pk):
                for method in METHODS:
                    for kind in ('application/json', None):
                        options = {'content_type': kind} if kind else {}
                        body = json.dumps(data) if kind else (
                            data if method == 'post' else json.dumps(data))
                        if not kind:
                            body = {key: str(value) for key, value in data.items()} \
                                if method == 'post' else json.dumps(data)
                        getattr(self.client, method)(
                            endpoint(page, node_id, rest), body,
                            headers={'host': HOST_A}, **options)
                        asked += 1
        after = fingerprint()
        self.assertGreater(asked, 500)
        self.assertEqual([label for label in before if before[label] != after[label]],
                         [])

    def test_the_same_requests_do_change_things_for_an_administrator(self):
        """What the test above would not notice if its requests did nothing."""
        self.login(self.admin)
        before = fingerprint()
        for page, node_id, build in nodes():
            pk, _data = self.bodies(build)
            self.client.delete(endpoint(page, node_id, '%s/' % pk),
                               headers={'host': HOST_A})
        after = fingerprint()
        self.assertGreater(len([label for label in before
                                if before[label] != after[label]]), 0)

    @override_settings(GT_DESIGNS_LOGIN_REQUIRED=False)
    def test_without_permissions_nothing_is_seen(self):
        """The page's own permission is taken away first: each node defends
        itself, with the permissions of its build or of its data source."""
        for page in Page.objects.all():
            page.document['meta'].pop('permissions', None)
            page.save()
            page.permissions.clear()
        protected = {}
        for page, node_id, build in nodes():
            model = getattr(build, 'model', None)
            source = get_datasource(build.datasource) \
                if getattr(build, 'datasource', '') else None
            if model is None or model._meta.app_label != 'demoapp' or not (
                    getattr(build, 'perms', None) or getattr(source, 'perms', None)):
                continue
            names = [field.name for field in model._meta.concrete_fields
                     if type(field) in (models.CharField, models.TextField)
                     and not field.choices and not field.unique
                     and (field.max_length or 500) >= 20]
            if names:
                model._default_manager.update(**{name: SECRET for name in names})
                protected[page.path, node_id] = (page, build)
        self.assertGreaterEqual(len(protected), 6)
        seen = {}
        for user in (self.nobody, None, self.admin):
            self.login(user)
            for (path, node_id), (page, build) in protected.items():
                pk, _data = self.bodies(build)
                for rest in ('', '%s/' % pk, 'cards/', 'facets/',
                             '%s/get_values_for_update/' % pk):
                    response = self.client.get(
                        endpoint(page, node_id, rest), {'page_size': 500},
                        headers={'host': HOST_A})
                    body = b''.join(response) if response.streaming \
                        else response.content
                    if SECRET.encode() in body:
                        seen.setdefault(user, set()).add((path, node_id))
        self.assertEqual(seen.pop(self.nobody, set()), set())
        self.assertEqual(seen.pop(None, set()), set())
        # The administrator does see them, or nothing was proved.
        self.assertGreaterEqual(len(seen[self.admin]), 5)

    def test_a_get_changes_nothing(self):
        self.login(self.admin)
        urls = [url for url in plain_urls() if url not in WRITES_ON_GET]
        for url in urls:
            self.client.get(url, headers={'host': HOST_A})
        before = fingerprint()
        for url in urls:
            self.client.get(url, headers={'host': HOST_A})
        after = fingerprint()
        self.assertEqual([label for label in before if before[label] != after[label]],
                         [])

    def test_the_menu_of_the_demo_goes_out_and_in_twice(self):
        data = export_tree(None)
        for _time in range(2):
            self.assertEqual(import_tree(data, None)[1], [])
            self.assertEqual(export_tree(None), data)
