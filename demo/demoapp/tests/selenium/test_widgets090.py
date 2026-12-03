"""The widgets of 0.9.0 in a browser."""

import json
from datetime import date
from unittest import mock

from django.test import tag

from demoapp.models import Product, ProductCategory
from djgentelella.designs import engine, factories, publishing
from djgentelella.designs.grid import GridMixin

from .base import SeleniumTestCase
from .test_interactive_grid import DEMO_DESIGNS, TABLE


@tag('selenium')
class Widgets090Test(SeleniumTestCase):
    def setup_data(self):
        engine.clear_cache()
        factories.clear_cache()
        self.food, self.tools = [ProductCategory.objects.create(name=name)
                                 for name in ('Food', 'Tools')]
        for name, category in (('Apple', self.food), ('Bread', self.food),
                               ('<b id=x>Saw</b>', self.tools)):
            Product.objects.create(name=name, price=1, category=category,
                                   status='active', available_since=date(2026, 1, 15))

    def results(self):
        """Open the select and read what it offers."""
        self.js("jQuery('#id_m-product').select2('close').select2('open')")
        self.wait_js("return document.querySelectorAll('.select2-results__option"
                     ":not(.loading-results)').length > 0")
        return self.js("return [...document.querySelectorAll("
                       "'.select2-results__option')].map(e => e.textContent)")

    def choose(self, category):
        self.js("jQuery('#id_m-category').val(arguments[0]).trigger('change')",
                str(category.pk))

    def test_a_select_that_depends_on_another(self):
        self.go('/formwidgets/more/')
        self.assert_widget_ready('#id_m-product')
        self.choose(self.food)
        self.assertEqual(self.results(), ['Apple', 'Bread'])
        self.js("jQuery('#id_m-product').append(new Option('Apple', '1', true, true))"
                ".trigger('change')")
        self.choose(self.food)  # the same value empties nothing
        self.assertEqual(self.js("return jQuery('#id_m-product').val()"), '1')
        self.choose(self.tools)
        self.assertIsNone(self.js("return jQuery('#id_m-product').val()"))
        self.assertEqual(self.results(), ['<b id=x>Saw</b>'])
        self.assertFalse(self.js("return !!document.getElementById('x')"))

    def test_a_quantity(self):
        self.go('/formwidgets/more/')
        self.assertEqual(self.js("return [id('id_m-weight_0'), id('id_m-weight_1')];"
                                 "function id(x) {return document.getElementById(x)"
                                 ".value}"), ['2', 'kg'])
        self.choose(self.food)
        self.js("document.getElementById('id_m-weight_0').value = '1.5';"
                "document.getElementById('more_form').submit()")
        self.wait_js("return !!document.getElementById('more_result')")
        self.assertRegex(self.js("return document.getElementById('more_result')"
                                 ".textContent"), '= *1.?500')

    def test_the_viewer_draws_the_pdf(self):
        self.go('/formwidgets/more/')
        self.wait_js("return document.querySelector('.gt-file-viewer canvas').width"
                     " === 200", message='the PDF was never drawn')

    def test_the_errors_a_grid_starts_with(self):
        with open(DEMO_DESIGNS / 'product_grid.json') as stream:
            _page, errors = publishing.publish(json.load(stream))
        self.assertEqual(errors, [])
        pk = Product.objects.get(name='Apple').pk

        def wrong(view, objects):
            return {pk: {'name': ['<i id=bad>wrong</i>']}}

        with mock.patch.object(GridMixin, 'get_initial_errors', wrong):
            self.go('/designs/product-grid')
            row = '%s tr[data-id="%d"]' % (TABLE, pk)
            self.wait_js("var r = document.querySelector(arguments[0]);"
                         "return !!r && r.classList.contains('gtgrid-failed')", row)
        self.assertFalse(self.js("return !!document.getElementById('bad')"))
        self.assertIn('wrong', self.js(
            'return document.querySelector(arguments[0]).textContent', row))
        cell = row + ' td[data-column="name"]'
        self.js('document.querySelector(arguments[0]).click()', cell)
        self.wait_js("var e = document.querySelector(arguments[0] + ' input');"
                     "return !!e && e.value === 'Apple'", cell)
        self.wait_js("return !!document.querySelector(arguments[0] + ' .gtgrid-error')",
                     cell)
        self.js("var e = document.querySelector(arguments[0] + ' input');"
                "e.value = 'Pear';"
                "e.dispatchEvent(new Event('input', {bubbles: true}));"
                "e.dispatchEvent(new Event('change', {bubbles: true}))", cell)
        self.wait_js("return !document.querySelector(arguments[0])"
                     ".classList.contains('gtgrid-failed')", row)

    def rules(self, rules, fields, server=True):
        """A form with ``rules`` in the page, and the fields that are seen."""
        self.go('/formwidgets/more/')
        self.js('const box = document.createElement("form"); box.id = "ruled";'
                'arguments[1].forEach(n => box.insertAdjacentHTML("beforeend",'
                ' `<div class="gtformfield"><input name="${n}"></div>`));'
                'const marker = document.createElement("div");'
                'marker.setAttribute("data-gt-dynamic", JSON.stringify(arguments[0]));'
                'marker.setAttribute("data-gt-dynamic-fields",'
                ' JSON.stringify(arguments[1]));'
                'if (arguments[2]) marker.setAttribute("data-gt-dynamic-server", "1");'
                'box.appendChild(marker); document.body.appendChild(box);'
                'gt_dynamic_initialize(box);', rules, fields, server)

    def write(self, name, value):
        self.js("jQuery('#ruled [name=' + arguments[0] + ']').val(arguments[1])"
                ".trigger('change')", name, value)

    def hidden(self):
        return self.js("return jQuery('#ruled .gtformfield').filter(function () {"
                       "return this.style.display === 'none'}).find('input').map("
                       "function () {return this.name}).get()")

    def test_the_rules_do_as_the_server(self):
        def rule(when, value, action, field):
            return {'when': [when], 'trigger': 'equals', 'value': value,
                    'actions': [{'action': action, 'fields': [field]}]}

        both = [rule('a', '1', 'show', 'x'), rule('b', '1', 'hide', 'x')]
        self.rules(both, ['a', 'b', 'x'])
        self.assertEqual(self.hidden(), [])
        self.write('b', '1')
        self.write('a', '1')  # the last rule wins, whichever changed
        self.assertEqual(self.hidden(), ['x'])
        self.write('b', '')
        self.assertEqual(self.hidden(), [])
        # A hidden field counts with what it keeps.
        self.rules([rule('k', 'p', 'hide', 'b'), rule('b', 'x', 'show', 'c')],
                   ['k', 'b', 'c'])
        self.assertEqual(self.hidden(), ['c'])
        self.write('b', 'x')
        self.assertEqual(self.hidden(), [])
        self.write('k', 'p')
        self.assertEqual(self.hidden(), ['b', 'c'])
        # Without the server, as in 0.8.0: only the rules of what changed.
        self.rules(both, ['a', 'b', 'x'], server=False)
        self.write('b', '1')
        self.write('a', '1')
        self.assertEqual(self.hidden(), [])
