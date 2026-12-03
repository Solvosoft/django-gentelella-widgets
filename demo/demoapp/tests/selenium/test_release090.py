"""The javascript of the stages of 0.9.0 on published pages: row buttons, control
breaks, regions drawn again, rules of a form, lists of values and the exports."""

from decimal import Decimal
from unittest import mock

from django.http import HttpResponse
from django.test import tag
from django.urls import reverse
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from demoapp.models import Product, ProductCategory
from djgentelella.authorization import authorization
from djgentelella.datasources.base import (
    ModelDataSource, register_datasource, unregister_datasource,
)
from djgentelella.designs import engine, factories, publishing
from djgentelella.designs.pipeline import register_process, unregister_process
from djgentelella.models import ListOfValues
from djgentelella.objectexport import ExportMixin
from djgentelella.tests.Designs_Test import design, node
from djgentelella.tests.DesignsData_Test import product_form, table
from .base import By, SeleniumTestCase

SOURCE = 'tests.release090'
XSS = '<img src=x onerror="window.hacked=1">'


@authorization('tests.release090.draft')
def is_draft(request, obj=None):
    return obj is not None and obj.status == 'draft'


def activate(ctx, **params):
    ctx.instance.status = 'active'
    ctx.instance.save()


def refuse(ctx, **params):
    ctx.add_error(None, XSS)


@tag('selenium')
class Release090Test(SeleniumTestCase):
    def setup_data(self):
        engine.clear_cache()
        factories.clear_cache()
        self.food, self.tools = [ProductCategory.objects.create(name=name)
                                 for name in ('Food', 'Tools')]
        for name, price, status, category in (
                ('Apple', '2.00', 'active', self.food),
                ('Bread', '4.00', 'draft', self.food),
                ('Hammer', '30.00', 'active', self.tools), (XSS, '1.00', 'draft',
                                                            self.tools)):
            Product.objects.create(name=name, price=Decimal(price), status=status,
                                   category=category)
        for name, function in (('activate', activate), ('refuse', refuse)):
            register_process('tests_090.' + name, function, kind='process')
            self.addCleanup(unregister_process, 'tests_090.' + name)
        register_datasource(ModelDataSource(
            Product, name=SOURCE, perms=[], fields=['name', 'price', 'status',
                                                    'category']))
        self.addCleanup(unregister_datasource, SOURCE)

    def tearDown(self):
        self.assertFalse(self.js('return !!window.hacked'), 'a text ran as HTML')
        super().tearDown()

    def page(self, *nodes, forms=None, path='release090'):
        document = design(*nodes, forms=forms if forms is not None else product_form())
        _page, errors = publishing.publish(document, path=path)
        self.assertEqual([str(error) for error in errors], [])
        self.go('/designs/' + path)

    def text_of(self, css):
        return self.js("var e = document.querySelector(arguments[0]);"
                       "return e ? e.textContent : ''", css)

    def swal(self):
        self.wait_js('return Swal.isVisible()')
        return self.js('return Swal.getPopup().textContent')

    # -- row buttons (E2) -------------------------------------------------------------

    BUTTONS = [
        {'key': 'activate', 'label': 'Activate', 'kind': 'process',
         'target': 'tests_090.activate', 'confirm': XSS,
         'condition': {'auth': 'tests.release090.draft'}},
        {'key': 'refuse', 'label': 'Refuse', 'kind': 'process',
         'target': 'tests_090.refuse'}]

    def press(self, pk, key):
        self.js("var t = jQuery('#products_table').DataTable();"
                "var i = t.rows().data().toArray().findIndex(r => r.id == "
                "arguments[0]);"
                "call_obj_crud_event('products', arguments[1], i);", pk, key)

    def test_row_buttons_of_a_table(self):
        self.page(table(row_buttons=self.BUTTONS))
        self.wait_rows('#products_table', lambda rows: len(rows) == 4)
        bread = Product.objects.get(name='Bread')
        name = self.js("return Object.values(gt_crud_objs)[0].object_actions"
                       ".map(a => a.name).filter(n => n.includes('activate'))[0]")
        flags = self.js("return jQuery('#products_table').DataTable().rows().data()"
                        ".toArray().map(r => [r.name, r.actions[arguments[0]]])", name)
        self.assertEqual({row[0] for row in flags if row[1]}, {'Bread', XSS})
        self.press(bread.pk, name)
        self.press(bread.pk, name)  # a second click asks nothing else
        self.assertIn('<img', self.swal())
        self.js('Swal.clickCancel()')
        self.wait_js('return !Swal.isVisible()')
        bread.refresh_from_db()
        self.assertEqual(bread.status, 'draft')
        self.press(bread.pk, name)
        self.swal()
        self.js('Swal.clickConfirm()')
        self.wait_js("return jQuery('#products_table').DataTable().rows().data()"
                     ".toArray().some(r => r.name === 'Bread' && r.status && "
                     "!r.actions[arguments[0]])", name)
        bread.refresh_from_db()
        self.assertEqual(bread.status, 'active')
        self.press(bread.pk, name.replace('activate', 'refuse'))
        self.assertIn('<img', self.swal())

    def test_row_buttons_of_cards(self):
        self.page(node('cards', 'list', {
            'model': 'demoapp.Product', 'title_field': 'name', 'ordering': ['name'],
            'row_buttons': self.BUTTONS}))
        self.wait_js("return document.querySelectorAll('.gt-row-button').length > 0")
        before = self.js("return document.querySelectorAll('.gt-row-button').length")
        self.js("[...document.querySelectorAll('.gt-row-button')].find("
                "b => b.textContent.includes('Activate')).click()")
        self.swal()
        self.js('Swal.clickConfirm()')
        self.wait_js("return document.querySelectorAll('.gt-row-button').length"
                     " === arguments[0] - 1", before)

    # -- control breaks (E3) -----------------------------------------------------------

    def test_the_groups_of_a_list(self):
        self.page(node('object_management', 'products', {
            'datasource': SOURCE, 'list_fields': ['name', 'price'],
            'break': [{'column': 'category', 'aggregates': [
                {'column': 'price', 'fn': 'sum'}]}]}))
        self.wait_js("return document.querySelectorAll('#products_table tbody tr')"
                     ".length > 4")
        text = self.text_of('#products_table tbody')
        self.assertEqual((text.count('Food'), text.count('Tools')), (1, 1))
        self.assertLess(text.index('Food'), text.index('Apple'))
        self.assertLess(text.index('Bread'), text.index('Tools'))
        self.js("jQuery('#products_table').DataTable().search('Apple').draw()")
        self.wait_js("return !document.querySelector('#products_table tbody')"
                     ".textContent.includes('Tools')")
        self.assertIn('Food (1)', self.text_of('#products_table tbody'))

    # -- drawn again (E5) --------------------------------------------------------------

    def test_a_stat_is_drawn_again_when_a_row_is_deleted(self):
        refresh = [{'on': 'deleted', 'node': 'products', 'nodes': ['total']}]
        document = design(table(), node('stat', 'total', {
            'model': 'demoapp.Product', 'aggregate': 'count'}), forms=product_form())
        document['root']['props'] = {**document['root'].get('props', {}),
                                     'refresh': refresh}
        _page, errors = publishing.publish(document, path='refreshed')
        self.assertEqual([str(error) for error in errors], [])
        self.go('/designs/refreshed')
        self.wait_rows('#products_table', lambda rows: len(rows) == 4)
        count = '[data-gtdesign="total"] .count'
        self.assertEqual(self.text_of(count).strip(), '4')
        self.js("call_obj_crud_event('products', 'destroy', 0)")
        self.wait_js("return jQuery('#products_delete_modal').hasClass('show')")
        self.settle()
        self.js("jQuery('#products_delete_modal .delbtn').click()")
        self.wait_js("return document.querySelector(arguments[0]).textContent.trim()"
                     " === '3'", count)

    # -- rules (E5) --------------------------------------------------------------------

    def test_the_rules_in_both_modals(self):
        forms = product_form('name', 'price', 'status', 'description')
        forms['product_form']['dynamic_actions'] = [
            {'when': ['status'], 'trigger': 'equals', 'value': 'draft',
             'actions': [{'action': 'hide', 'fields': ['description']}]}]
        self.page(table(), forms=forms)
        self.wait_rows('#products_table', lambda rows: len(rows) == 4)
        bread = Product.objects.get(name='Bread')
        apple = Product.objects.get(name='Apple')
        shown = ("var f = document.querySelector('[name=products_update-description]');"
                 "return f.closest('.gtformfield').style.display !== 'none'")
        for product, visible in ((bread, False), (apple, True), (bread, False)):
            self.press(product.pk, 'update')
            self.wait_js("return jQuery('#products_update_modal').hasClass('show') &&"
                         " document.querySelector('[name=products_update-name]').value"
                         " === arguments[0]", product.name)
            self.settle()
            self.assertEqual(self.js(shown), visible, product.name)
            self.js("jQuery('#products_update_modal').modal('hide')")
            self.wait_js("return !jQuery('#products_update_modal').hasClass('show')")
            self.settle()

    # -- lists of values (E4) ----------------------------------------------------------

    def test_a_list_in_both_modals_two_rows_in_a_row(self):
        ListOfValues.objects.create(name='t.names', entries=[
            {'value': 'Apple', 'label': 'La manzana'},
            {'value': 'Bread', 'label': 'El pan ' + XSS}])
        forms = {'product_form': {
            'model': 'demoapp.Product', 'fields': ['name', 'price', 'status'],
            'widgets': {'name': 'LOVSelect'},
            'widget_options': {'name': {'lov': 't.names'}}}}
        self.page(table(), forms=forms)
        self.wait_rows('#products_table', lambda rows: len(rows) == 4)
        for name, label in (('Apple', 'La manzana'), ('Bread', 'El pan ' + XSS),
                            ('Apple', 'La manzana')):
            self.press(Product.objects.get(name=name).pk, 'update')
            self.wait_js("return jQuery('#products_update_modal').hasClass('show') &&"
                         " jQuery('[name=products_update-name]').val() === "
                         "arguments[0]",
                         name)
            self.settle()
            self.assertEqual(self.js(
                "return jQuery('[name=products_update-name] option:selected').text()"),
                label)
            self.js("jQuery('#products_update_modal').modal('hide')")
            self.wait_js("return !jQuery('#products_update_modal').hasClass('show')")
            self.settle()

    # -- exports (E8, E9) --------------------------------------------------------------

    def test_the_button_and_what_goes_wrong(self):
        self.page(table(export_formats=['csv', 'json']))
        self.wait_rows('#products_table', lambda rows: len(rows) == 4)
        url = self.driver.current_url
        self.assertTrue(self.js("return !!document.querySelector("
                                "'#products_table_wrapper .fa-download')"))

        def answer(value):
            def export(view, request, *args, **kwargs):
                if isinstance(value, Exception):
                    raise value
                return value
            return mock.patch.object(ExportMixin, 'export_filtered', export)

        for value, text in (
                (Response({'detail': ['Too many ' + XSS]}, status=413),
                 'Too many <img'),
                (PermissionDenied('Not you'), 'Not you'),
                (HttpResponse('<html>login</html>'), '')):
            with answer(value):
                self.js("Object.values(gt_crud_objs)[0].export_rows('json')")
                self.assertIn(text, self.swal())
                self.js('Swal.close()')
                self.wait_js('return !Swal.isVisible()')
            self.assertEqual(self.driver.current_url, url)
        # And what goes right: a link is clicked with the name of the file.
        self.js('window.saved = [];'
                'HTMLAnchorElement.prototype.click = function () {'
                ' window.saved.push(this.download); };')
        self.js("jQuery('#products_table').DataTable().search('Apple').draw()")
        self.wait_rows('#products_table', lambda rows: len(rows) == 1)
        self.js("Object.values(gt_crud_objs)[0].export_rows('json')")
        self.wait_js('return window.saved.length === 1')
        self.assertTrue(self.js('return window.saved[0]').endswith('.json'))

    def test_the_screens_of_the_lists_and_the_exports(self):
        self.go(reverse('gt_lovs_add'))
        self.js("var set = (n, v) => jQuery('[name=' + n + "
                "']').val(v).trigger('change');"
                "set('name', 't.new'); set('label', 'New');"
                "set('entries-0-value', 'a'); set('entries-0-label', "
                "arguments[0]);", XSS)
        self.js("document.querySelector('.gt-lovs form').submit()")
        self.wait_js('return location.pathname !== arguments[0]',
                     reverse('gt_lovs_add'))
        self.assertEqual(ListOfValues.objects.get(name='t.new').entries,
                         [{'value': 'a', 'label': XSS}])
        with self.settings(
                GT_DATASOURCE_EXPORT_HANDLER='djgentelella.export_jobs.handler'):
            self.go(reverse('gt_export_jobs'))
            self.assertTrue(self.driver.find_elements(By.CSS_SELECTOR,
                                                      '.gt-export-jobs'))
