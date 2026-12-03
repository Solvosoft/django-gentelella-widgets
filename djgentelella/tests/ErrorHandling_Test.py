"""What the views and helpers do when something goes wrong."""

import json
from unittest import mock

import requests
from django.contrib.auth import get_user_model
from django.db.models.fields.files import FieldFile
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse
from django.utils import translation

from djgentelella import notification
from djgentelella.blog.templatetags.blog_tags import author_display
from djgentelella.firmador_digital.forms import SignatureConfigForm
from djgentelella.firmador_digital.models import UserSignatureConfig
from djgentelella.firmador_digital.utils import RemoteSignerClient
from djgentelella.notification import create_notification
from djgentelella.templatetags.crud_tags import format_value
from djgentelella.views.storyline import StorylineBuilder
from djgentelella.widgets.core import NullBooleanSelect
from djgentelella.widgets.selects import AutocompleteSelect

User = get_user_model()


class PermissionsOfTests(TestCase):
    def setUp(self):
        self.client.force_login(User.objects.create_superuser('boss'))

    def status(self, option):
        return self.client.get(reverse('permission_view_list', args=[99999]),
                               {'option': option, 'urlname': 'x'}).status_code

    def test_a_user_that_is_not_there(self):
        self.assertEqual(self.status('1'), 404)

    def test_a_group_that_is_not_there(self):
        self.assertEqual(self.status('2'), 404)


@override_settings(LANGUAGE_CODE='en')
class StoryLineErrorTests(TestCase):
    def test_any_failure_is_a_400_that_tells_nothing_of_the_server(self):
        class Broken(StorylineBuilder):
            urlbasename = 'x'

            def create_options(self):
                raise ValueError('/srv/secret')

        response = Broken().list(RequestFactory().get('/'))
        self.assertEqual(response.status_code, 400)
        self.assertEqual(json.loads(response.content),
                         {'error': 'An unexpected error occurred.'})


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class EmailContextTests(TestCase):
    def send(self, **kwargs):
        user = User.objects.create_user('ana%d' % User.objects.count(),
                                        email='ana@example.com')
        with mock.patch.object(notification, 'render_to_string',
                               return_value='') as render:
            note = create_notification('d', user, 'info', link='/',
                                       send_email=True, **kwargs)
        return note, render.call_args.kwargs['context']

    def test_the_context_of_the_caller_is_not_changed(self):
        mine = {'a': 1}
        note, context = self.send(email_context=mine)
        self.assertEqual(mine, {'a': 1})
        self.assertEqual(context, {'a': 1, 'object': note})

    def test_calls_share_no_context(self):
        first, first_context = self.send()
        second, second_context = self.send()
        self.assertEqual(first_context, {'object': first})
        self.assertEqual(second_context, {'object': second})


class SelectDefaultsTests(TestCase):
    def test_classes_share_no_defaults(self):
        one, two = AutocompleteSelect('x'), AutocompleteSelect('x')
        for name in ('extra_attrs', 'extra_url_args', 'extra_url_kwargs'):
            self.assertFalse(getattr(one, name))
            self.assertIsNot(getattr(one, name), getattr(two, name))


class EscapedMarkupTests(TestCase):
    EVIL = '"><b>x'

    def test_the_name_of_an_author(self):
        author = mock.Mock(get_absolute_url=lambda: '/a/',
                           get_short_name=lambda: self.EVIL)
        self.assertNotIn('<b>', author_display(author))

    def test_the_name_of_a_file(self):
        class Stored(FieldFile):
            url = '/media/x'

            def __init__(self, name):
                self.name = name

        obj = mock.Mock(spec=['attached'], attached=Stored(self.EVIL))
        self.assertNotIn('<b>', format_value(obj, 'attached'))

    def test_the_image_of_a_signature(self):
        user = User.objects.create_user('ana')
        config = UserSignatureConfig.objects.create(
            user=user, config={'image': 'data:image' + self.EVIL})
        markup = SignatureConfigForm(instance=config).preview_image()
        self.assertNotIn('<b>', markup)
        self.assertIn('id="image-preview"', markup)


@override_settings(FIRMADOR_VALIDA_URL='http://signer/valida', LANGUAGE_CODE='en',
                   FIRMADOR_SIGN_URL='http://signer/firme',
                   FIRMADOR_SIGN_COMPLETE='http://signer/completa')
class SignerFailureTests(TestCase):
    def answer(self, error, method, *args):
        client = RemoteSignerClient(None)
        with mock.patch.object(client, 'get_b64document', return_value=''), \
                mock.patch.object(client, 'load_settings', return_value={},
                                  create=True), \
                mock.patch.object(client, 'load_certificate', return_value='',
                                  create=True), \
                mock.patch('djgentelella.firmador_digital.utils.requests.post',
                           side_effect=error) as post:
            response = getattr(client, method)(*args)
        self.assertEqual(post.call_args.kwargs['timeout'], (10, 120))
        return response['status']

    def test_a_signer_that_is_down(self):
        error = requests.ConnectionError('down')
        for method, args in (('validate_document', [{'value': None}]),
                             ('send_document_to_sign', [{'value': None}, None, {}]),
                             ('_finalize_signature', [{'documentid': 'x'}, 't'])):
            with self.subTest(method):
                self.assertEqual(self.answer(error, method, *args), 503)

    def test_a_signer_that_hangs(self):
        error = requests.ReadTimeout('slow')
        for method, args in (('validate_document', [{'value': None}]),
                             ('send_document_to_sign', [{'value': None}, None, {}]),
                             ('_finalize_signature', [{'documentid': 'x'}, 't'])):
            with self.subTest(method):
                self.assertEqual(self.answer(error, method, *args), 408)


class NullBooleanLanguageTests(TestCase):
    def test_the_choices_follow_the_language_of_the_request(self):
        labels = set()
        for code in ('en', 'es'):
            with translation.override(code):
                labels.add(str(dict(NullBooleanSelect().choices)['true']))
        self.assertEqual(len(labels), 2)
