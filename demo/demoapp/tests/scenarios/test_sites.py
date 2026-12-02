"""Invariant: nothing of a Site shows in another one, through any endpoint of
any published page (scenarios B3, C6; organisations A and E)."""

import json
import logging

from django.apps import apps
from django.contrib.sites.models import Site
from django.db import models
from django.test import tag

from .base import HOST_A, SECRET, ScenarioCase, endpoint, nodes


def site_models():
    """``(model, field name)`` of the demo models that belong to a Site."""
    for model in apps.get_app_config('demoapp').get_models():
        for field in model._meta.concrete_fields:
            if isinstance(field, models.ForeignKey) and \
                    field.related_model is Site:
                yield model, field.name


@tag('scenarios')
class SiteIsolationTests(ScenarioCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.hidden = {}
        for model, site_field in site_models():
            row = model._default_manager.first()
            if row is None:
                continue
            row.pk = None
            row._state.adding = True
            setattr(row, site_field, cls.site_b)
            for field in model._meta.concrete_fields:
                if isinstance(field, models.CharField) and not field.choices \
                        and not field.unique and field.max_length >= 20 \
                        and type(field) in (models.CharField, models.TextField):
                    setattr(row, field.name, SECRET)
            row.save()
            cls.hidden[model] = row

    def setUp(self):
        super().setUp()
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)

    def get(self, url, **params):
        response = self.client.get(url, params, headers={'host': HOST_A})
        return response.status_code, (b''.join(response) if response.streaming
                                      else response.content).decode('utf-8', 'replace')

    def test_there_is_something_to_hide(self):
        self.assertGreaterEqual(len(self.hidden), 2)

    def test_no_endpoint_shows_a_row_of_another_site(self):
        leaks, asked = [], set()
        self.login(self.admin)
        for page, node_id, build in nodes():
            model = getattr(build, 'model', None)
            site_field = getattr(build, 'site_field', '')
            if model not in self.hidden or not (
                    site_field or getattr(build, 'datasource', '')):
                continue
            row = self.hidden[model]
            asked.add((page.path, node_id))
            for rest in ('', '%s/' % row.pk, '%s/get_values_for_update/' % row.pk,
                         '%s/update/' % row.pk, 'cards/', 'facets/'):
                for params in ({}, {'page_size': 500}, {'search': SECRET},
                               {'q': SECRET}, {'params': json.dumps(
                                   {'search': SECRET})},
                               {'start': '2000-01-01', 'end': '2000-03-01'}):
                    status, body = self.get(endpoint(page, node_id, rest), **params)
                    if SECRET in body and SECRET not in str(params) and status == 200:
                        leaks.append((page.path, node_id, rest, params))
        self.assertEqual(leaks, [])
        # It asked something, or it proves nothing.
        self.assertGreaterEqual(len(asked), 5)

    def test_no_page_shows_a_row_of_another_site(self):
        self.login(self.admin)
        for path in sorted({page.path for page, _node, build in nodes()
                            if getattr(build, 'model', None) in self.hidden}):
            status, body = self.get('/designs/%s' % path)
            self.assertNotIn(SECRET, body, path)
            for row in self.hidden.values():
                status, body = self.get('/designs/%s/%s' % (path, row.pk))
                self.assertFalse(status == 200 and SECRET in body, path)
