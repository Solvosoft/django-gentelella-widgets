"""What the database holds is text in the tables, the bell and the modals."""
from django.contrib.auth import get_user_model
from django.template.loader import render_to_string
from django.test import tag
from django.urls import reverse

from djgentelella.async_notification.models import (
    EmailNotification,
    EmailTemplate,
    NewsLetter,
    NewsLetterTemplate,
)
from djgentelella.models import Notification

from .base import SeleniumTestCase

EVIL = '<img src=x onerror="window.hacked=1">'
MAIL = '/async_notification/'


@tag('selenium')
class StoredTextTest(SeleniumTestCase):

    def setup_data(self):
        super().setup_data()
        self.template = NewsLetterTemplate.objects.create(title=EVIL, slug='evil')

    def is_text(self, script="return document.body.innerText.includes('<img src=x')"):
        self.wait_js(script, message='the text is not shown')
        self.assertEqual(self.js(
            "return document.querySelectorAll('img[src=\"x\"]').length"), 0)
        self.assertIsNone(self.js('return window.hacked || null'))

    def test_the_templates_of_the_emails(self):
        EmailTemplate.objects.create(code='evil', subject=EVIL, message='m')
        self.go(MAIL + 'email-templates/')
        self.is_text()

    def test_the_emails(self):
        EmailNotification.objects.create(subject=EVIL, message='m',
                                         recipients='a@b.example')
        self.go(MAIL + 'email-notifications/')
        self.is_text()

    def test_the_templates_of_the_newsletters(self):
        self.go(MAIL + 'newsletter-templates/')
        self.is_text()

    def test_the_newsletters(self):
        NewsLetter.objects.create(subject=EVIL, template=self.template, message='m')
        self.go(MAIL + 'newsletters/')
        self.is_text()

    def test_the_notifications(self):
        Notification.objects.create(
            user=get_user_model().objects.get(is_superuser=True), state='visible',
            message_type='info', description=EVIL, link='javascript:window.hacked=1')
        self.go('/notification/list/')
        self.is_text("return Array.from(document.querySelectorAll("
                     "'#notificationdatatable td')).some(cell => "
                     "cell.textContent.includes('<img src=x'))")
        # The bell, which the menu of this page does not have.
        self.js("var box = document.createElement('div');"
                "box.innerHTML = arguments[0]; document.body.appendChild(box);"
                "$('#gt-bell').notificationWidget();",
                render_to_string('gentelella/menu/notificacion.html', {
                    'id': 'gt-bell', 'api_url': reverse('notifications'),
                    'lang_code': 'en', 'view_url': '/', 'item': {'icon': 'fa'}}))
        self.is_text("return Array.from(document.querySelectorAll('.nitem')).some("
                     "item => item.textContent.includes('<img src=x'))")
        self.assertEqual(self.js("return document.querySelectorAll("
                                 "'a[href^=\"javascript:window\"]').length"), 0)

    def test_the_delete_modal(self):
        self.go(MAIL + 'newsletter-templates/')
        self.is_text()
        self.wait_js("return document.querySelector('td .fa-trash') !== null",
                     message='no delete button')
        self.js("document.querySelector('td .fa-trash').click()")
        self.is_text("return Array.from(document.querySelectorAll('.objtext')).some("
                     "text => text.textContent.includes('<img src=x'))")

    def test_the_printers_of_a_cell(self):
        self.go('/datasources/')
        for call in ('emptyprint(arguments[0])',
                     "selectobjprint({display_name: 'a'})({a: arguments[0]})",
                     'listobjprint([{display_name: arguments[0]}])',
                     "gt_print_list_object('a')([{a: arguments[0]}])",
                     "objshowlink({url: 'javascript:1', display_name: arguments[0]})"):
            found = self.js('return ' + call, EVIL)
            self.assertNotIn('<img', found, call)
            self.assertNotIn('javascript', found, call)
        # Each keeps its own name.
        self.assertEqual(self.js(
            "var a = selectobjprint({display_name: 'a'});"
            "selectobjprint({display_name: 'b'}); return a({a: 'x', b: 'y'})"), 'x')
