"""What the views and helpers do when something goes wrong."""

import json
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse

from djgentelella import notification
from djgentelella.notification import create_notification
from djgentelella.views.storyline import StorylineBuilder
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


class StoryLineErrorTests(TestCase):
    def test_any_failure_is_a_400_with_its_message(self):
        class Broken(StorylineBuilder):
            urlbasename = 'x'

            def create_options(self):
                raise ValueError('no options')

        response = Broken().list(RequestFactory().get('/'))
        self.assertEqual(response.status_code, 400)
        self.assertEqual(json.loads(response.content), {'error': 'no options'})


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
