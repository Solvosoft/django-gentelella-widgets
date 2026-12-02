"""Invariant: an absurd request is a 4xx, never a 500 (scenarios B1, G1)."""

import json
import logging
import traceback

from django.test import tag
from django.urls import reverse

from djgentelella.datasources.base import get_datasources

from .base import HOST_A, ScenarioCase, endpoint, nodes, plain_urls

# What each query and body is: numbers no database takes, NULs, deep JSON,
# wrong types, columns that do not exist.
BIG = '9' * 40
DEEP = '[' * 2000 + ']' * 2000
#: Query parameters the package reads, with values nobody types.
QUERIES = [
    {'limit': BIG}, {'offset': BIG, 'limit': '10'}, {'length': BIG, 'start': BIG},
    {'page': BIG, 'page_size': BIG, 'offset': BIG, 'limit': BIG},
    {'page': '-1', 'page_size': '-1', 'offset': '-1', 'limit': '-1'},
    {'page': 'x', 'page_size': '²', 'offset': '²', 'limit': 'NaN'},
    {'q': 'a\0b', 'search': 'a\0b', 'term': 'a\0b', 'draw': 'x'},
    {'params': DEEP, 'gtfilters': DEEP},
    {'params': '[]', 'gtfilters': '{}'},
    {'params': json.dumps({'filters': [{'column': 'id', 'op': 'eq',
                                        'value': '1e999999'}]})},
    {'params': json.dumps({'filters': [{'column': 'id', 'op': 'in',
                                        'value': {'a': []}}], 'ordering': [{}]})},
    {'params': json.dumps({'filters': 5, 'ordering': 'x', 'search': []}),
     'gtfilters': json.dumps([{'column': [], 'op': {}, 'value': None}])},
    {'params': json.dumps({'search': 'a\0b'}), 'offset': '1' + '0' * 30},
    {'params': json.dumps({'filters': [
        {'column': 'name', 'op': 'icontains', 'value': 'a\0b'}]})},
    {'ordering': 'user__password', 'order': '-nope__x', 'columns': '[]'},
    {'start': '9999-12-31T23:59:59-12:00', 'end': '0001-01-01',
     'from': '9999-12-31', 'to': 'x', 'cursor': '!!', 'bbox': 'nan,nan,nan,nan'},
    {'parent': BIG, 'selected': 'x', 'value': '\ud800', 'id': BIG, 'draft': 'x'},
    {'next': '//evil.example', 'state': '\0', 'transition': '\0',
     'priority': '²', 'due': '\0', 'flow': '\0'},
]
BODIES = ['', '[]', '5', 'null', '"x"', '{"rows": 5}', '{"transition": []}',
          '{"', DEEP, '{"title": {"a": 1}, "name": [], "id": "x"}']
RESTS = ['', 'x/', BIG + '/', 'cards/', 'form/', 'save/', '0/form/', 'x/move/',
         '%00/']
#: Found and accepted, with the reason. Anything else fails.
KNOWN = {
    # Django's own: the admin splits ?start= by hand.
    '/admin/demoapp/event/add/': (500,),
}


def is_drf_recursion(exc_info):
    """Whether it is DRF's own ``JSONParser``: it lets the ``RecursionError``
    of a body nested too deep out (Python 3.11 reads less depth than 3.13)."""
    if not exc_info or not issubclass(exc_info[0], RecursionError):
        return False
    return any(frame.filename.endswith('rest_framework/parsers.py')
               for frame in traceback.extract_tb(exc_info[2]))


@tag('scenarios')
class HostileRequestTests(ScenarioCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        logging.disable(logging.CRITICAL)
        cls.addClassCleanup(logging.disable, logging.NOTSET)

    def check(self, failures, method, url, *args, **kwargs):
        try:
            response = getattr(self.client, method)(
                url, *args, headers={'host': HOST_A}, **kwargs)
            status = response.status_code
            if status == 500 and is_drf_recursion(
                    getattr(response, 'exc_info', None)):
                return
        except Exception as error:  # noqa: BLE001 -- the report names it
            status = type(error).__name__
        if status not in KNOWN.get(url, ()) and (
                not isinstance(status, int) or (status >= 500 and status != 503)):
            failures.setdefault((method, url), (status, args or kwargs))

    def assertNone(self, failures):
        self.assertEqual(
            {}, failures, '%d requests failed:\n%s' % (len(failures), '\n'.join(
                '%s %s -> %s %s' % (key + (value[0], str(value[1])[:120]))
                for key, value in sorted(failures.items()))))

    def test_every_url_with_every_query(self):
        failures = {}
        for user in (self.admin, None):
            self.login(user)
            for url in plain_urls():
                for query in QUERIES:
                    self.check(failures, 'get', url, {
                        key: value.encode('utf-8', 'replace').decode()
                        for key, value in query.items()})
        self.assertNone(failures)

    def test_every_url_with_every_body(self):
        failures = {}
        self.login(self.admin)
        for url in plain_urls():
            for body in BODIES:
                self.check(failures, 'post', url, body,
                           content_type='application/json')
            self.check(failures, 'post', url, {'count': BIG, 'id': '²'})
        self.assertNone(failures)

    def test_every_data_source(self):
        """Their URL has the name of the source, so the plain URLs miss them."""
        failures, asked = {}, 0
        self.login(self.admin)
        for name in get_datasources():
            for suffix in ('', 'rows/', 'aggregate/', 'pivot/', 'facets/'):
                for query in QUERIES:
                    asked += 1
                    self.check(failures, 'get', reverse(
                        'gtdatasource', args=[name]).rstrip('/') + '/' + suffix, {
                        key: value.encode('utf-8', 'replace').decode()
                        for key, value in query.items()})
        self.assertGreater(asked, 100)
        self.assertNone(failures)

    def test_every_design_endpoint(self):
        failures = {}
        found = list(nodes())
        self.assertGreater(len(found), 10)
        self.login(self.admin)
        for page, node_id, _build in found:
            for rest in RESTS:
                try:
                    url = endpoint(page, node_id, rest)
                except Exception:  # noqa: BLE001, S112 -- not a URL
                    continue
                for query in QUERIES:
                    self.check(failures, 'get', url, {
                        key: value.encode('utf-8', 'replace').decode()
                        for key, value in query.items()})
                for body in BODIES:
                    self.check(failures, 'post', url, body,
                               content_type='application/json')
        self.assertNone(failures)
