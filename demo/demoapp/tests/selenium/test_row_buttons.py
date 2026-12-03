"""The label of a row button is text, wherever the browser puts it."""
from django.contrib.staticfiles import finders
from django.test import tag

from .base import SeleniumTestCase

LABEL = 'x" onmouseover="window.hacked=1"><img src=x onerror="window.hacked=1">'


@tag('selenium')
class RowButtonLabelTest(SeleniumTestCase):

    def test_the_label_is_text(self):
        self.go('/datasources/')
        with open(finders.find('gentelella/js/designs/row_buttons.js')) as script:
            self.js(script.read())
        # As ObjectCRUD draws it (obj_api_management.js).
        self.js("""
            var action = gtdesign_row_buttons('t', {buttons: [
                {name: 'button_a', label: arguments[0], icon: 'fa fa-x"y'}]})[0];
            var box = document.createElement('div');
            box.id = 'gt-label';
            box.innerHTML = '<i title="' + action.title + '" class="' +
                action.i_class + '"></i>';
            document.body.appendChild(box);
            """, LABEL)
        self.assertEqual(self.js(
            "return document.querySelector('#gt-label i').title"), LABEL)
        self.assertEqual(self.js(
            "return document.querySelectorAll('#gt-label *').length"), 1)
        self.js("""
            gtdesign_run_row_button({url: '/nowhere/', kind: 'process',
                                     label: arguments[0], confirm: 'Sure?'}, 1);
            """, LABEL)
        self.wait_js('return Swal.isVisible()', message='it did not ask')
        self.assertEqual(self.js(
            'return Swal.getConfirmButton().textContent'), LABEL)
        self.assertEqual(self.js(
            'return Swal.getConfirmButton().children.length'), 0)
        self.assertIsNone(self.js('return window.hacked || null'))
