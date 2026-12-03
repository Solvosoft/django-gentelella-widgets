"""The mail connections with MAILERS (Django 6.1) and with EMAIL_*."""

from unittest import mock, skipUnless

from django.core import mail
from django.test import SimpleTestCase, override_settings

from djgentelella.async_notification import sending
from djgentelella.async_notification.connections import (
    mail_connection,
    newsletter_connection,
    send_message,
    uses_mailers,
)
from djgentelella.async_notification.models import EmailNotification
from djgentelella.async_notification.tests import AsyncNotificationTestBase

LOCMEM = 'django.core.mail.backends.locmem.EmailBackend'
MAILERS = {'default': {'BACKEND': LOCMEM},
           'news': {'BACKEND': LOCMEM}}
has_mailers = skipUnless(hasattr(mail, 'mailers'), 'MAILERS is of Django 6.1')


class ConnectionTests(SimpleTestCase):
    def test_without_mailers(self):
        self.assertFalse(uses_mailers())
        self.assertTrue(mail_connection())
        with self.assertRaises(ValueError):
            mail_connection('news')

    def test_the_server_of_the_newsletters(self):
        with mock.patch.object(mail, 'get_connection') as found:
            newsletter_connection({'host': 'smtp.example.com', 'username': 'u'})
        found.assert_called_once_with(host='smtp.example.com', port=587, username='u',
                                      password='', use_tls=True)
        for nothing in (None, {}, {'name': {'host': 'x'}}):
            self.assertTrue(newsletter_connection(nothing))

    def test_a_message_without_recipients_is_not_sent(self):
        connection = mock.Mock()
        self.assertEqual(send_message(connection, mail.EmailMessage('s', 'b')), 0)
        connection.send_messages.assert_not_called()

    @has_mailers
    @override_settings(MAILERS=MAILERS)
    def test_with_mailers(self):
        self.assertTrue(uses_mailers())
        self.assertEqual(mail_connection().alias, 'default')
        self.assertEqual(newsletter_connection({'using': 'news'}).alias, 'news')
        self.assertEqual(newsletter_connection(None).alias, 'default')


class SendingTests(AsyncNotificationTestBase):
    def send(self):
        notification = EmailNotification.objects.create(
            subject='S', message='<p>M</p>', recipients=['a@b.com'])
        sending.do_send_notification(notification.pk)
        notification.refresh_from_db()
        self.assertEqual((notification.status, notification.error_message),
                         ('sent', ''))

    @has_mailers
    @override_settings(MAILERS=MAILERS)
    def test_a_notification_with_mailers_and_nothing_deprecated(self):
        with mock.patch.object(mail, 'get_connection',
                               side_effect=AssertionError('deprecated')):
            self.send()
        self.assertEqual(len(mail.outbox), 1)

    def test_a_notification(self):
        self.send()
        self.assertEqual(len(mail.outbox), 1)
