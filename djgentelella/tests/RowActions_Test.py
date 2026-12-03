"""``BaseObjectManagement.row_actions`` and the rows without an envelope."""

from django.contrib.auth.models import Permission, User
from django.contrib.sites.models import Site
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.test import APIRequestFactory, force_authenticate

from demoapp.models import Country
from djgentelella.objectmanagement import AuthAllPermBaseObjectManagement
from djgentelella.serializers import DataTableSerializer


class CountryRowSerializer(serializers.ModelSerializer):
    class Meta:
        model = Country
        fields = ['id', 'name']


class CountryEnvelope(DataTableSerializer):
    data = serializers.ListField(child=CountryRowSerializer())


class RowWithActions(CountryRowSerializer):
    actions = serializers.SerializerMethodField()

    class Meta(CountryRowSerializer.Meta):
        fields = ['id', 'name', 'actions']

    def get_actions(self, obj):
        return {'own': True}


def is_open(request, obj):
    if obj.name == 'boom':
        raise RuntimeError('boom')
    return obj.name.startswith('open')


class Countries(AuthAllPermBaseObjectManagement):
    serializer_class = CountryRowSerializer
    queryset = Country.objects.order_by('pk')
    permission_classes = (AllowAny,)
    perms = {'list': [], 'destroy': ['demoapp.delete_country'], 'retrieve': []}
    ordering = ('pk',)
    row_actions = {
        'update': is_open,
        'destroy': True,
        'labels': True,
        'never': {'any': []},
        'special': {'condition': is_open, 'perms': ['demoapp.change_country']},
        'close': is_open,
    }

    @action(detail=True, methods=['post'])
    def close(self, request, pk=None):
        self.get_object()
        return Response('closed')


class RowActionsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user('ana')
        cls.open, cls.shut, cls.boom = [
            Country.objects.create(name=name) for name in ('open', 'shut', 'boom')]

    def call(self, viewset, method, name, data=None, **kwargs):
        request = getattr(APIRequestFactory(), method)('/', data or {}, format='json') \
            if method != 'get' else APIRequestFactory().get('/', {'limit': 10})
        force_authenticate(request, self.user)
        return viewset.as_view({method: name})(request, **kwargs)

    def rows(self, viewset=Countries):
        response = self.call(viewset, 'get', 'list')
        self.assertEqual(response.status_code, 200)
        return {row['name']: row for row in response.data['data']}

    def test_a_row_serializer_is_wrapped(self):
        response = self.call(Countries, 'get', 'list')
        self.assertEqual((response.data['recordsTotal'],
                          response.data['recordsFiltered']), (3, 3))
        self.assertEqual(list(response.data['data'][0])[:2], ['id', 'name'])

    def test_an_envelope_is_left_as_it_is(self):
        class Wrapped(Countries):
            serializer_class = CountryEnvelope
            row_actions = {}

        response = self.call(Wrapped, 'get', 'list')
        self.assertEqual(set(response.data['data'][0]), {'id', 'name'})

    def test_the_actions_of_each_row(self):
        with self.assertLogs('djgentelella.objectmanagement', 'ERROR'):
            rows = self.rows()
        self.assertEqual(rows['open']['actions'], {
            'update': True, 'destroy': False, 'labels': True, 'never': False,
            'special': False, 'close': True})
        self.assertFalse(rows['shut']['actions']['update'])
        self.assertFalse(rows['boom']['actions']['update'])
        for codename in ('delete_country', 'change_country'):
            self.user.user_permissions.add(Permission.objects.get(codename=codename))
        self.user = User.objects.get(pk=self.user.pk)
        with self.assertLogs('djgentelella.objectmanagement', 'ERROR'):
            rows = self.rows()
        self.assertTrue(rows['shut']['actions']['destroy'])
        self.assertTrue(rows['open']['actions']['special'])
        self.assertFalse(rows['shut']['actions']['special'])

    def test_actions_of_the_serializer_win_in_the_list(self):
        class Own(Countries):
            serializer_class = RowWithActions

        self.assertEqual(self.rows(Own)['shut']['actions'], {'own': True})
        self.assertEqual(self.call(Own, 'post', 'close', pk=self.shut.pk).status_code,
                         403)

    def test_the_rule_holds_when_it_runs(self):
        for obj, status in ((self.open, 200), (self.shut, 403)):
            for method, name in (('post', 'close'), ('get', 'get_values_for_update'),
                                 ('patch', 'partial_update')):
                response = self.call(Countries, method, name, {'name': obj.name},
                                     pk=obj.pk)
                self.assertEqual(response.status_code, status, (obj, name))
        with self.assertLogs('djgentelella.objectmanagement', 'ERROR'):
            self.assertEqual(self.call(Countries, 'post', 'close',
                                       pk=self.boom.pk).status_code, 403)
        self.assertEqual(self.call(Countries, 'delete', 'destroy',
                                   pk=self.open.pk).status_code, 403)

    def test_detail_is_retrieve(self):
        class Detail(Countries):
            row_actions = {'detail': is_open}

        self.assertEqual(self.call(Detail, 'get', 'retrieve',
                                   pk=self.shut.pk).status_code, 403)
        self.assertEqual(self.call(Detail, 'get', 'retrieve',
                                   pk=self.open.pk).status_code, 200)

    def test_the_kwargs_reach_the_callable(self):
        seen = []

        class Kwargs(Countries):
            row_actions = {'x': lambda request, obj: seen.append(
                request.parser_context['kwargs'])}

        self.call(Kwargs, 'get', 'list', org_pk=7)
        self.assertEqual(seen[0], {'org_pk': 7})

    def test_no_query_per_row(self):
        self.boom.delete()
        counts = []
        for _index in range(2):
            Site.objects.clear_cache()
            user = User.objects.get(pk=self.user.pk)  # its permissions, unread
            with CaptureQueriesContext(connection) as queries:
                self.user = user
                self.rows()
            counts.append(len(queries))
            Country.objects.bulk_create(
                [Country(name='open %d' % n) for n in range(7)])
        self.assertEqual(counts[0], counts[1])

    def test_without_row_actions_nothing_is_added(self):
        class Plain(Countries):
            row_actions = {}

        self.assertNotIn('actions', self.rows(Plain)['open'])
