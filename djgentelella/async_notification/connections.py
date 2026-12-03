"""The mail connections, in the Django that has ``MAILERS`` (6.1) and before."""

from django.conf import settings
from django.core import mail


def uses_mailers():
    """Whether the project sends with ``MAILERS`` and not with ``EMAIL_*``."""
    return hasattr(mail, 'mailers') and hasattr(settings, 'MAILERS')


def mail_connection(using=None):
    """The connection of the mailer ``using`` (the default one)."""
    if uses_mailers():
        return mail.mailers[using or 'default']
    if using:
        raise ValueError('The mailer %r needs MAILERS (Django 6.1).' % (using,))
    return mail.get_connection()


def newsletter_connection(config):
    """The connection of the newsletters: ``{'using': alias}`` of ``MAILERS``, a
    ``{'host': ...}`` of its own, or the default one."""
    if not isinstance(config, dict):
        return mail_connection()
    if config.get('using'):
        return mail_connection(config['using'])
    if 'host' not in config:
        return mail_connection()
    options = {
        'host': config.get('host'),
        'port': config.get('port', 587),
        'username': config.get('username', ''),
        'password': config.get('password', ''),
        'use_tls': config.get('use_tls', True),
    }
    return mail.get_connection(**options)


def send_message(connection, message):
    """Send ``message`` by ``connection``, which is open. As ``message.send()``,
    but without the ``connection`` of the message."""
    if not message.recipients():
        return 0
    return connection.send_messages([message])
