"""What djodo and djgentelella-editor found validating 0.9.0: each of these
failed before its fix."""

import json
import shutil
import tempfile
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

from django.contrib.auth import get_user_model
from django.http import QueryDict
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import get_script_prefix, reverse, set_script_prefix
from rest_framework import serializers
from rest_framework.response import Response

from demoapp.models import Product
from djgentelella.datasources.export import _csv_value
from djgentelella.designs import row_buttons
from djgentelella.export_jobs import jobs
from djgentelella.flows.actions import Notify
from djgentelella.forms.dynamic import When
from djgentelella.forms.dynamic_server import DynamicActionsSerializerMixin
from djgentelella.models import Notification
from djgentelella.tests.ExportJobs_Test import SETTINGS, SOURCE, ExportJobBase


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
        button = SimpleNamespace(key='a')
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
                return [SimpleNamespace(key='a')], []

            def row_button_parent_denied(self, button, model):
                return False

            def row_button_site_field(self):
                return None

            def get_queryset(self):
                return SimpleNamespace(model=Product, in_bulk=lambda pks: {
                    pk: SimpleNamespace(pk=pk) for pk in pks})

        with mock.patch.object(row_buttons, 'button_allowed', return_value=True):
            data = View().list(None).data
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
