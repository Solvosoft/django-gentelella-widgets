"""The lists of values of the database (E4) in the modals of a published page."""

from django.contrib.sites.models import Site
from django.test import tag

from demoapp.models import Department
from djgentelella.designs import engine, factories, publishing
from djgentelella.models import ListOfValues
from djgentelella.tests.Designs_Test import design
from djgentelella.tests.DesignsData_Test import table

from .base import SeleniumTestCase

UPDATE = '#products_update_modal'


def entries(*pairs, **extra):
    return [{'value': value, 'label': label, **extra} for value, label in pairs]


@tag('selenium')
class StoredLovTest(SeleniumTestCase):
    def setup_data(self):
        engine.clear_cache()
        factories.clear_cache()
        ListOfValues.objects.create(
            name='t.country', entries=entries(('cr', 'Costa Rica'), ('mx', 'México')))
        ListOfValues.objects.create(
            name='t.city', depends_on=['country'],
            entries=entries(('sj', 'San José'), parents={'country': 'cr'})
            + entries(('gd', 'Guadalajara'), parents={'country': 'mx'}))
        for name, city in (('cr', 'sj'), ('mx', 'gd'), ('gone', 'old')):
            Department.objects.create(name=name, head=city)

    def page(self, widget='LOVSelect'):
        form = {'model': 'demoapp.Department', 'fields': ['name', 'head'],
                'widgets': {'name': widget, 'head': 'LOVSelect'},
                'widget_options': {
                    'name': {'lov': 't.country'},
                    'head': {'lov': 't.city', 'parents': {'country': 'name'}}}}
        document = design(table(model='demoapp.Department',
                                list_fields=['name', 'head']),
                          forms={'product_form': form})
        _page, errors = publishing.publish(document, path='lovs')
        self.assertEqual([str(error) for error in errors], [])
        self.go('/designs/lovs')
        self.wait_rows('#products_table', lambda rows: len(rows) == 3)

    def edit(self, name):
        pk = Department.objects.get(name=name).pk
        self.js("var t = jQuery('#products_table').DataTable();"
                "var i = t.rows().data().toArray()"
                ".findIndex(r => r.id == arguments[0]);"
                "call_obj_crud_event('products', 'update', i);", pk)
        self.wait_js("return jQuery(arguments[0]).hasClass('show') && jQuery("
                     "'[name=products_update-name]').val() === arguments[1]",
                     UPDATE, name)
        self.settle()

    def close(self):
        self.js("jQuery(arguments[0]).modal('hide')", UPDATE)
        self.wait_js("return !jQuery(arguments[0]).hasClass('show')", UPDATE)
        self.settle()

    def value(self, field, prefix='update'):
        return self.js("return jQuery('[name=products_' + arguments[1] + '-' +"
                       " arguments[0] + ']').val()", field, prefix)

    def offered(self, field, prefix='update'):
        self.js("var s = jQuery('[name=products_' + arguments[1] + '-' + arguments[0]"
                " + ']'); s.select2('close'); s.select2('open');", field, prefix)
        self.wait_js("return document.querySelectorAll('.select2-results__option"
                     ":not(.loading-results)').length > 0 && "
                     "!document.querySelector('.select2-results .loading-results')")
        found = self.js("return [...document.querySelectorAll("
                        "'.select2-results__option')].map(e => e.textContent)")
        self.js("jQuery('[name=products_' + arguments[1] + '-' + arguments[0] + ']')"
                ".select2('close')", field, prefix)
        return found

    def choose(self, field, value):
        self.js("var s = jQuery('[name=products_update-' + arguments[0] + ']');"
                "s.append(new Option(arguments[1], arguments[1], true, true))"
                ".trigger('change')", field, value)

    def test_a_list_that_depends_on_another(self):
        self.page()
        # Two rows one after the other: each with its own, not emptied on filling.
        for name, city in (('cr', 'sj'), ('mx', 'gd'), ('cr', 'sj')):
            self.edit(name)
            self.assertEqual(self.value('head'), city)
            self.close()
        self.edit('cr')
        self.assertEqual(self.offered('head'), ['San José'])
        self.js("jQuery('[name=products_update-name]').trigger('change')")
        self.assertEqual(self.value('head'), 'sj')  # the same value empties nothing
        self.choose('name', 'mx')
        self.assertFalse(self.value('head'))
        self.assertEqual(self.offered('head'), ['Guadalajara'])

    def test_a_value_the_list_has_no_more_is_kept(self):
        self.page()
        self.edit('gone')
        self.assertEqual(self.value('head'), 'old')
        self.js("jQuery(arguments[0] + ' .formadd').first().click()", UPDATE)
        self.wait_js("return !jQuery(arguments[0]).hasClass('show')", UPDATE)
        self.assertEqual(Department.objects.get(name='gone').head, 'old')

    def test_the_popup_in_a_modal(self):
        self.page('LOVPopupSelect')
        self.edit('cr')
        label = ("return jQuery(arguments[0] + ' input[readonly]').first().val()")
        self.assertEqual(self.js(label, UPDATE), 'Costa Rica')
        self.assertEqual(self.value('head'), 'sj')
        self.close()
        self.edit('mx')
        self.assertEqual(self.js(label, UPDATE), 'México')
        self.assertEqual(self.value('head'), 'gd')

    def test_one_that_is_disabled(self):
        self.page()
        ListOfValues.objects.filter(name='t.country').update(enabled=False)
        self.go('/designs/lovs')
        self.wait_rows('#products_table', lambda rows: len(rows) == 3)
        # The page does not fall: the list says it is not available.
        self.assertTrue(self.js(
            "var s = document.querySelector('[name=products_create-name]');"
            "return s === null || s.disabled"))

    def test_the_list_of_the_site_wins(self):
        site, _new = Site.objects.get_or_create(domain=self.live_server_url.split(
            '//')[1], defaults={'name': 'live'})
        Site.objects.clear_cache()
        ListOfValues.objects.create(name='t.country', site=site,
                                    entries=entries(('pa', 'Panamá')))
        other = Site.objects.create(domain='other.example', name='other')
        ListOfValues.objects.create(name='t.country', site=other,
                                    entries=entries(('xx', 'Secret')))
        self.page()
        self.js("jQuery('#products_create_modal').modal('show')")
        self.wait_js("return jQuery('#products_create_modal').hasClass('show')")
        self.settle()
        self.assertEqual(self.offered('name', 'create'), ['Panamá'])
