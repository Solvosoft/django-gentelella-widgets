"""window.GT, the export button and the reason dialog, in a browser."""

import json
from unittest import mock

from django.test import tag
from rest_framework.exceptions import ValidationError

from demoapp.models import A, Community, Country, ObjectManagerDemoModel
from demoapp.object_management.viewset import ObjectManagerDemoModelManagement

from .base import By, SeleniumTestCase
from .test_object_management import make_demo_object


@tag('selenium')
class GTApiTest(SeleniumTestCase):
    def setup_data(self):
        country = Country.objects.create(name='Costa Rica')
        community = Community.objects.create(name='Guanacaste')
        letter = A.objects.create(display='letra a')
        self.first = make_demo_object('primero', country, community, letter)
        make_demo_object('segundo', country, community, letter)

    def open(self):
        self.go('/object_management')
        self.wait_rows('#object_table', lambda rows: len(rows) >= 2)

    def call(self, script, *args):
        return self.driver.execute_async_script(
            'const done = arguments[arguments.length - 1];' + script, *args)

    def test_form_errors(self):
        self.open()
        self.js("document.body.insertAdjacentHTML('beforeend', `<form id='gtf'>"
                "<div class='gtformfield'><input name='p-name'></div>"
                "<input type='hidden' name='p-key'>"
                "<div class='gtformfield'><input name='p-set-0-qty'></div></form>`)")
        self.js("GT.formErrors(document.getElementById('gtf'), {errors: {"
                "name: ['<b id=injected>bad</b>'], key: 'hid', nope: ['lost'],"
                "set: [{qty: ['few']}], non_field_errors: ['all']}}, {prefix: 'p'})")
        self.assertFalse(self.js("return !!document.getElementById('injected')"))
        form = self.driver.find_element(By.ID, 'gtf')
        for text in ('<b id=injected>bad</b>', 'key: hid', 'nope: lost', 'few', 'all'):
            self.assertIn(text, form.text)
        self.assertEqual(self.js('return document.activeElement.name'), 'p-name')
        self.assertEqual(self.js("return [...document.querySelectorAll('#gtf "
                                 "[aria-invalid]')].map(e => e.name)"),
                         ['p-name', 'p-set-0-qty'])
        self.js("GT.formErrors(document.getElementById('gtf'), {name: ['again']},"
                " {prefix: 'p-'})")
        self.assertEqual(form.text.strip(), 'again')

    def test_api(self):
        self.open()
        answer = self.call(
            "GT.api('/pwa-nothing-here').then(() => done(null),"
            "e => done({status: e.status, conflict: e.conflict}))")
        self.assertEqual(answer, {'status': 404, 'conflict': False})
        sent = self.call(
            "const real = window.fetch; const seen = [];"
            "window.fetch = (u, i) => { seen.push('X-CSRFToken' in i.headers);"
            " return Promise.resolve(new Response('{\"errors\": {\"a\": \"b\"}}',"
            " {status: 409, headers: {'content-type': 'application/json'}})); };"
            "GT.api('https://other.example/x', {method: 'POST', data: {}})"
            ".catch(() => GT.api('/x', {method: 'POST', data: {}}))"
            ".catch(e => { window.fetch = real;"
            " done([seen, e.errors, e.conflict]); })")
        self.assertEqual(sent, [[False, True], {'a': ['b']}, True])

    def test_confirm(self):
        self.open()
        self.js("window.gtAnswer = null; GT.confirm('Sure?')"
                ".then(a => { window.gtAnswer = a; })")
        self.wait_js('return Swal.isVisible()')
        self.js('Swal.clickCancel()')
        self.wait_js('return window.gtAnswer === false')

    def test_the_export_sends_the_search(self):
        self.open()
        self.js("jQuery('#object_table').DataTable().search('primero').draw()")
        self.wait_rows('#object_table', lambda rows: len(rows) == 1)
        # location.assign cannot be replaced: the address is built the same way.
        url = self.js(
            'const p = Object.assign({}, ocrud.datatable.ajax.params());'
            'return $.param(p, true)')
        self.assertIn('search=primero', url)
        with mock.patch.object(
                ObjectManagerDemoModelManagement, 'get_export_queryset', autospec=True,
                side_effect=ObjectManagerDemoModelManagement.get_export_queryset
        ) as called:
            self.js("ocrud.export_rows('csv')")
            self.wait_js('return true')
            for _try in range(50):
                if called.called:
                    break
                self.call('setTimeout(done, 100)')
            query = called.call_args.args[0].request.query_params
        self.assertEqual((query['search'], query['fmt']), ('primero', 'csv'))
        self.assertNotIn('limit', query)

    def test_the_reason_is_asked_and_sent_again(self):
        reasons = []
        destroy = ObjectManagerDemoModelManagement.destroy

        def asking(view, request, *args, **kwargs):
            reason = request.META.get('HTTP_X_GT_JUSTIFICATION', '')
            reasons.append(reason)
            if not reason:
                raise ValidationError({'_justification': ['Why?']})
            return destroy(view, request, *args, **kwargs)

        with mock.patch.object(ObjectManagerDemoModelManagement, 'destroy', asking):
            self.open()
            for confirm in (False, True):
                self.js("call_obj_crud_event('setmeunique', 'destroy', 0)")
                self.wait_js("return jQuery('#delete_obj_modal').hasClass('show')")
                self.settle()
                self.js("jQuery('#delete_obj_modal .delbtn').first().click()")
                self.wait_js('return Swal.isVisible() && !!Swal.getInput()')
                if not confirm:
                    self.js('Swal.clickCancel()')
                    self.wait_js('return !Swal.isVisible()')
                    self.assertEqual(reasons, [''])
                    self.js("jQuery('#delete_obj_modal').modal('hide')")
                    self.settle()
                    continue
                # Bootstrap's focus trap must let the dialog be written in.
                box = self.driver.find_element(By.CSS_SELECTOR, '.swal2-textarea')
                box.click()
                box.send_keys('It is not needed any more')
                self.js('Swal.clickConfirm()')
                self.wait_rows('#object_table', lambda rows: len(rows) == 1)
        self.assertEqual(reasons[-1], 'It%20is%20not%20needed%20any%20more')
        self.assertEqual(ObjectManagerDemoModel.objects.count(), 1)

    def test_a_modal_of_an_action(self):
        self.open()
        sent = self.call(
            "document.body.insertAdjacentHTML('beforeend', `<div class='modal' id='mv'>"
            "<div class='modal-dialog'><div class='modal-content'><form action='/x'>"
            "<input type='hidden' class='form_prefix' value=''>"
            "<div class='gtformfield'><input id='id_place' name='place'></div></form>"
            "<button class='formadd'>ok</button></div></div></div>`);"
            "const real = window.fetch; const calls = [];"
            "window.fetch = (u, i) => { calls.push([u, i.method, i.body]);"
            " return Promise.resolve(new Response('{\"place\": [\"wrong\"]}',"
            " {status: 400, headers: {'content-type': 'application/json'}})); };"
            "ocrud.do_action({id: 7}, {name: 'move', modal: '#mv',"
            " url_fn: d => '/move/' + d.id + '/'});"
            "jQuery('#mv [name=place]').val('B');"
            "jQuery('#mv .formadd').click();"
            "setTimeout(() => { window.fetch = real; done([calls,"
            " jQuery('#mv').hasClass('show'), jQuery('#mv form').text()]); }, 900)")
        calls, shown, text = sent
        self.assertEqual(calls[0][:2], ['/move/7/', 'POST'])
        self.assertEqual(json.loads(calls[0][2])['place'], 'B')
        self.assertTrue(shown)
        self.assertIn('wrong', text)
