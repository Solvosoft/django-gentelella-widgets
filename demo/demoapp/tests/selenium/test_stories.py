"""Four long stories, as their people live them: a scholarship, a purchase, a file five
roles open and two clients with the same names."""

import json
from decimal import Decimal

from django.conf import settings
from django.contrib.auth.models import Group, Permission, User
from django.contrib.sites.models import Site
from django.test import Client, override_settings, tag
from django.urls import reverse

from demoapp.flowdemos.seed import create_users, task_of
from demoapp.gtflows import PURCHASE_COMMITTEE
from demoapp.models import (
    Department,
    EditorialDocument,
    NewHire,
    Product,
    ProductCategory,
    PurchaseRequest,
)
from djgentelella.designs import engine, factories, publishing
from djgentelella.flows import get_flow
from djgentelella.models import MenuItem, Notification, WizardDraft
from djgentelella.tests.Designs_Test import design, node
from djgentelella.tests.DesignsData_Test import product_form, table

from .base import EC, By, SeleniumTestCase

LONG = 'The reasons of the application, written so that the committee reads them all.'


class StoryCase(SeleniumTestCase):
    site_host = None

    def setup_data(self):
        engine.clear_cache()
        factories.clear_cache()
        Site.objects.clear_cache()

    def url(self, path):
        base = self.live_server_url
        if self.site_host:
            base = 'http://%s:%s' % (self.site_host, base.rsplit(':', 1)[1])
        return base + path

    def go(self, path):
        self.driver.get(self.url(path))
        self.wait_js("return document.readyState === 'complete' && typeof jQuery"
                     " !== 'undefined' && jQuery.isReady")

    def become(self, user):
        """The session of ``user`` in the browser."""
        client = Client()
        client.force_login(user)
        self.driver.get(self.url('/static/favicon.png'))
        self.driver.delete_all_cookies()
        self.driver.add_cookie({
            'name': settings.SESSION_COOKIE_NAME, 'path': '/',
            'value': client.cookies[settings.SESSION_COOKIE_NAME].value})

    def fetch(self, path, method='GET', body=None):
        """``(status, text)`` of a call with the session of the browser."""
        return tuple(self.driver.execute_async_script(
            'const done = arguments[arguments.length - 1];'
            'const cookie = /csrftoken=([^;]+)/.exec(document.cookie);'
            'const input = document.querySelector("[name=csrfmiddlewaretoken]");'
            'fetch(arguments[0], {method: arguments[1], credentials: "same-origin",'
            ' headers: {"X-CSRFToken": input ? input.value : cookie ? cookie[1] : "",'
            ' "Content-Type": "application/json"}, body: arguments[2]})'
            '.then(r => r.text().then(t => done([r.status, t])));', path, method,
            json.dumps(body) if body is not None else None))

    def click(self, selector):
        element = self.wait.until(EC.element_to_be_clickable(
            (By.CSS_SELECTOR, selector)))
        self.driver.execute_script('arguments[0].scrollIntoView({block: "center"})',
                                   element)
        element.click()

    def fill(self, name, value):
        self.js("jQuery('[name=\"' + arguments[0] + '\"]').val(arguments[1])"
                ".trigger('change')", name, value)

    def publish(self, document, **kwargs):
        page, errors = publishing.publish(document, **kwargs)
        self.assertEqual([str(error) for error in errors], [])
        return page

    def texts(self):
        return self.js('return document.body.textContent')


@tag('selenium')
class ScholarshipTest(StoryCase):
    """The application in steps, with a draft; it comes back for changes; the
    committee decides, and its applicant is told."""

    def test_it(self):
        ana, beto, carla = create_users()
        ana.user_permissions.add(*Permission.objects.filter(
            codename__in=['add_newhire', 'view_newhire', 'view_department']))
        unit = Department.objects.create(name='Grants')

        # The steps: a draft is kept, in another session too.
        self.become(ana)
        self.go('/wizard/employee/')
        self.fill_step({'name': 'Ana Mora', 'email': 'ana@example.com',
                        'birth_date': '01/02/2000'})
        self.click('.gt-wizard-save')
        self.wait.until(lambda d: WizardDraft.objects.count() == 1)
        self.become(beto)
        self.go('/wizard/employee/')
        self.assertNotIn('Ana Mora', self.texts())
        self.become(ana)
        self.go('/wizard/employee/')
        if self.driver.find_elements(By.CSS_SELECTOR, '.gt-wizard-resume'):
            self.click('.gt-wizard-resume')
        self.assertEqual(self.step_value('name'), 'Ana Mora')
        self.click('.gt-wizard-next')
        self.wait.until(EC.presence_of_element_located(
            (By.CSS_SELECTOR, '[name$="start_date"]')))
        self.click('.gt-wizard-previous')  # and back, with what was written
        self.wait.until(EC.presence_of_element_located(
            (By.CSS_SELECTOR, '[name$="birth_date"]')))
        self.assertEqual(self.step_value('email'), 'ana@example.com')
        self.click('.gt-wizard-next')
        self.wait.until(EC.presence_of_element_located(
            (By.CSS_SELECTOR, '[name$="start_date"]')))
        self.fill_step({'department': str(unit.pk), 'start_date': '01/03/2026'})
        self.click('.gt-wizard-finish')
        self.wait.until(lambda d: NewHire.objects.count() == 1)
        hire = NewHire.objects.get()
        self.assertEqual((hire.name, hire.department), ('Ana Mora', unit))
        self.assertEqual(WizardDraft.objects.count(), 0)

        # The review: nobody reviews their own, and it comes back once.
        letter = EditorialDocument.objects.create(title='Application', body=LONG,
                                                  author=ana)
        flow = get_flow('demoapp.EditorialFlow')
        flow.start(letter, ana)
        self.run_transition(flow, letter, 'send', {})
        self.assertEqual(flow.state(letter), 'review')
        self.go(reverse('flow_detail', args=[flow.name, letter.pk]))
        self.assertFalse(self.driver.find_elements(
            By.CSS_SELECTOR, 'a[href*="/run/publish/"]:not(.disabled)'))
        self.become(beto)
        self.run_transition(flow, letter, 'request_changes',
                            {'reviewer_notes': 'Add the <b>marks</b>'})
        self.assertEqual(flow.state(letter), 'changes')
        self.become(ana)
        self.go(reverse('flow_detail', args=[flow.name, letter.pk]))
        self.run_transition(flow, letter, 'send', {})
        self.become(carla)
        self.run_transition(flow, letter, 'publish', {})
        self.assertEqual(flow.state(letter), 'published')

        # The committee, in parallel; the first vote decides nothing.
        grant_ = PurchaseRequest.objects.create(title='Scholarship', amount=5000,
                                                requester=ana)
        committee = get_flow('demoapp.PurchaseFlow')
        committee.run(grant_, 'submit', ana)
        for member, state in ((beto, 'committee'), (carla, 'approved')):
            self.become(member)
            self.go('/flows/inbox/')
            self.click('tr[data-task="%d"] a.btn' % task_of(grant_, member).pk)
            self.click('.gt-task-complete button[value="approve"]')
            self.wait.until(EC.url_contains('/flows/inbox/'))
            self.assertEqual(committee.state(grant_), state)
        self.assertTrue(Notification.objects.filter(
            user=ana, description__contains='Scholarship',
            message_type='success').exists())
        # The committee changes with a request open: it is decided without him.
        other = PurchaseRequest.objects.create(title='Second', amount=9000,
                                               requester=ana)
        beto.groups.remove(Group.objects.get(name=PURCHASE_COMMITTEE))
        committee.run(other, 'submit', ana)
        self.become(beto)
        self.go('/flows/inbox/')
        self.assertNotIn('Second', self.texts())

    def step_value(self, name):
        return self.js("return document.querySelector('.gt-wizard-fields [name$=\"' +"
                       " arguments[0] + '\"]').value", name)

    def fill_step(self, values):
        for name, value in values.items():
            self.js("jQuery('.gt-wizard-fields [name$=\"' + arguments[0] + '\"]')"
                    ".val(arguments[1]).trigger('change')", name, value)

    def run_transition(self, flow, obj, name, values):
        self.go(reverse('flow_transition', args=[flow.name, name, obj.pk]))
        for field, value in values.items():
            self.js("jQuery('[name$=\"' + arguments[0] + '\"]').val(arguments[1])"
                    ".trigger('change')", field, value)
        before = flow.state(obj)
        self.click('form button[type=submit].btn-primary, '
                   'form button[type=submit].btn-success, '
                   'form button[type=submit].btn-warning')
        self.wait.until(lambda driver: flow.state(obj) != before)


@tag('selenium')
class PurchaseTest(StoryCase):
    """A branch by its amount, two approvals, a conflict of edition and the export of
    finance."""

    def test_it(self):
        ana, beto, carla = create_users()
        flow = get_flow('demoapp.PurchaseFlow')
        self.become(ana)
        for title, amount, state in (('Pens', '250', 'approved'),
                                     ('Server', '8000', 'committee')):
            obj = PurchaseRequest.objects.create(title=title, amount=Decimal(amount),
                                                 requester=ana)
            flow.start(obj, ana)
            self.go('/flowdemos/purchases/')
            self.click('a[href*="/run/submit/%d/"]' % obj.pk)
            self.click('form button[type=submit].btn-primary')
            self.wait.until(lambda driver, obj=obj: flow.state(obj) != 'draft')
            self.assertEqual(flow.state(obj), state)
        # The requester is no committee: no task, no shortcut by the URL.
        pk = task_of(obj, beto).pk
        self.go('/flows/inbox/')
        self.assertFalse(self.driver.find_elements(
            By.CSS_SELECTOR, 'tr[data-task="%d"]' % pk))
        self.assertEqual(self.fetch(reverse('task_detail', args=[pk]))[0], 404)
        for member in (beto, carla):
            self.become(member)
            self.go(reverse('task_detail', args=[task_of(obj, member).pk]))
            self.click('.gt-task-complete button[value="approve"]')
            self.wait.until(EC.url_contains('/flows/inbox/'))
        self.assertEqual(flow.state(obj), 'approved')
        self.become(beto)
        self.go(reverse('task_detail', args=[pk]))
        self.assertFalse(self.driver.find_elements(
            By.CSS_SELECTOR, '.gt-task-complete'))  # decided: not twice

        # Finance edits a product while another one does: told, nothing lost.
        category = ProductCategory.objects.create(name='C')
        product = Product.objects.create(name='Rack', price=10, status='active',
                                         category=category)
        Product.objects.create(name='Cable', price=5, status='draft', category=category)
        carla.user_permissions.add(*Permission.objects.filter(
            codename__endswith='_product'))
        self.publish(design(table(optimistic_lock=True, export_formats=['json'],
                                  list_fields=['name', 'price', 'status']),
                            forms=product_form('name', 'price', 'status')),
                     path='finance')
        self.become(carla)
        self.go('/designs/finance')
        self.wait_rows('#products_table', lambda rows: len(rows) == 2)
        self.js("var t = jQuery('#products_table').DataTable();"
                "var i = t.rows().data().toArray().findIndex(r => r.name === 'Rack');"
                "call_obj_crud_event('products', 'update', i);")
        self.wait_js("return jQuery('#products_update_modal').hasClass('show') &&"
                     " jQuery('[name=products_update-name]').val() === 'Rack'")
        self.settle()
        Product.objects.filter(pk=product.pk).update(price=99)
        self.fill('products_update-name', 'Rack of carla')
        self.click('#products_update_modal .formadd')
        self.wait_js('return Swal.isVisible()')
        self.assertEqual(Product.objects.get(pk=product.pk).price, 99)
        self.assertEqual(self.js("return jQuery('[name=products_update-name]').val()"),
                         'Rack of carla')
        self.js('Swal.close()')
        # What she exports is what she sees.
        self.go('/designs/finance')
        self.wait_rows('#products_table', lambda rows: len(rows) == 2)
        self.js("window.exported = null; const real = window.fetch;"
                "window.fetch = (u, i) => real(u, i).then(r => {"
                " if (String(u).includes('/export/')) r.clone().json().then("
                "d => { window.exported = d.data; }); return r; });"
                "HTMLAnchorElement.prototype.click = () => {};"
                "jQuery('#products_table').DataTable().search('Rack').draw()")
        self.wait_rows('#products_table', lambda rows: len(rows) == 1)
        self.js("Object.values(gt_crud_objs)[0].export_rows('json')")
        self.wait_js('return window.exported !== null')
        rows = self.js('return window.exported')
        self.assertEqual([(row['name'], float(row['price'])) for row in rows],
                         [('Rack', 99.0)])


@tag('selenium')
class FileOfFiveRolesTest(StoryCase):
    """Reception, nurse, doctor, billing and somebody with nothing: none sees a field
    too many, by any channel."""

    ROLES = {  # what each sees of (description, price)
        'reception': ([], False, False),
        'nurse': (['demoapp.view_producttag'], True, False),
        'billing': (['demoapp.view_community'], False, True),
        'doctor': (['demoapp.view_producttag', 'demoapp.view_community'], True, True),
    }
    DIAGNOSIS, FEE = 'ZQXDIAGNOSIS', '7319.17'

    def test_it(self):
        category = ProductCategory.objects.create(name='C')
        record = Product.objects.create(name='Patient', description=self.DIAGNOSIS,
                                        price=Decimal(self.FEE), status='active',
                                        category=category)
        conditions = {'description': {'perm': 'demoapp.view_producttag'},
                      'price': {'perm': 'demoapp.view_community'}}
        columns = ['name', 'description', 'price', 'status']
        pages = {
            't': self.publish(design(table(
                't', list_fields=columns, search_fields=['name', 'description'],
                export_formats=['json'], column_conditions=conditions),
                forms=product_form(*columns)), path='file-table'),
            'c': self.publish(design(node('cards', 'c', {
                'model': 'demoapp.Product', 'title_field': 'name',
                'fields': ['description', 'price'],
                'column_conditions': conditions})), path='file-cards'),
            'g': self.publish(design(node('interactive_grid', 'g', {
                'model': 'demoapp.Product', 'columns': columns, 'actions': ['update'],
                'column_conditions': conditions})), path='file-grid'),
        }
        for name, (perms, diagnosis, fee) in self.ROLES.items():
            user = User.objects.create_user(name)
            user.user_permissions.add(*Permission.objects.filter(
                codename__in=['view_product', 'change_product', 'view_productcategory']
                + [perm.split('.')[1] for perm in perms]))
            self.become(user)
            seen = []
            for node_id, page in pages.items():
                self.go('/designs/' + page.path)
                self.wait_js("return document.body.textContent.includes('Patient')")
                api = reverse('gt-design-endpoint', kwargs={
                    'page_id': page.pk, 'node_id': node_id, 'rest': ''})
                seen.append(('page', self.texts()))
                calls = [api, api + '?limit=10']
                if node_id == 't':
                    calls += [api + '%d/' % record.pk, api + 'export/?fmt=json',
                              api + '%d/get_values_for_update/' % record.pk,
                              api + 'detail_template/']
                if node_id == 'g':
                    calls += [api + '%d/' % record.pk]
                for url in calls:
                    seen.append((url, self.fetch(url)[1]))
                if node_id == 't':
                    # Nor found out by searching what is not seen.
                    found = json.loads(self.fetch(
                        api + '?search=' + self.DIAGNOSIS)[1])
                    self.assertEqual(found['recordsFiltered'], int(diagnosis), name)
            for where, text in seen:
                for value, allowed in ((self.DIAGNOSIS, diagnosis), (self.FEE, fee)):
                    if not allowed:
                        self.assertNotIn(value, text.replace(',', '.'),
                                         (name, where))
            everything = ' '.join(text for _where, text in seen)
            self.assertEqual(self.DIAGNOSIS in everything, diagnosis, name)
            self.assertEqual(self.FEE in everything.replace(',', '.'), fee, name)
            # Nor written: a hidden column does not change.
            api = reverse('gt-design-endpoint', kwargs={
                'page_id': pages['t'].pk, 'node_id': 't',
                'rest': '%d/' % record.pk})
            self.fetch(api, 'PUT', {'name': 'Patient', 'description': 'X',
                                    'price': '1', 'status': 'active'})
            record.refresh_from_db()
            self.assertEqual(record.description == 'X', diagnosis, name)
            self.assertEqual(record.price == 1, fee, name)
            Product.objects.filter(pk=record.pk).update(
                name='Patient', description=self.DIAGNOSIS, price=Decimal(self.FEE))
        self.become(User.objects.create_user('nobody'))
        for node_id, page in pages.items():
            self.go('/designs/' + page.path)
            self.assertNotIn('Patient', self.texts())
            self.assertIn(self.fetch(reverse('gt-design-endpoint', kwargs={
                'page_id': page.pk, 'node_id': node_id, 'rest': ''}))[0], (403, 404))


@tag('selenium')
@override_settings(ALLOWED_HOSTS=['*'])
class TwoClientsTest(StoryCase):
    """Two Sites with pages, menus and rows of the same names: nothing crosses."""

    def test_it(self):
        sites = {name: Site.objects.create(domain='%s.localhost' % name, name=name)
                 for name in ('norte', 'sur')}
        Site.objects.clear_cache()
        user = User.objects.create_user('consultant')
        user.user_permissions.add(*Permission.objects.filter(
            codename__endswith='_department'))
        pages, rows = {}, {}
        for name, site in sites.items():
            document = design(table(
                'units', model='demoapp.Department', form='unit_form',
                list_fields=['name', 'head'], site_field='site',
                export_formats=['json']), forms={'unit_form': {
                    'model': 'demoapp.Department', 'fields': ['name', 'head']}})
            document['meta']['title'] = 'Units of ' + name
            pages[name] = self.publish(document, path='units', site=site)
            rows[name] = Department.objects.create(name='Sales', head='ZQX' + name,
                                                   site=site)
            MenuItem.objects.create(title='Menu ' + name, url_name='/', site=site,
                                    category='sidebar', is_reversed=False)
        for name, other in (('norte', 'sur'), ('sur', 'norte')):
            self.site_host = '%s.localhost' % name
            self.become(user)
            self.go('/designs/units')
            self.wait_rows('#units_table', lambda found: len(found) == 1)
            text = self.texts()
            self.assertIn('ZQX' + name, text)
            self.assertNotIn('ZQX' + other, text)
            self.assertNotIn('Menu ' + other, text)
            own, foreign = [reverse('gt-design-endpoint', kwargs={
                'page_id': pages[item].pk, 'node_id': 'units', 'rest': ''})
                for item in (name, other)]
            for url in (own + '?limit=100', own + '?search=ZQX',
                        own + 'export/?fmt=json'):
                status, body = self.fetch(url)
                self.assertEqual(status, 200, url)
                self.assertIn('ZQX' + name, body)
                self.assertNotIn('ZQX' + other, body, url)
            self.assertEqual(self.fetch(foreign)[0], 404)
            for method, body in (('GET', None), ('DELETE', None),
                                 ('PUT', {'name': 'taken', 'head': 'taken'})):
                self.assertEqual(self.fetch(
                    own + '%d/' % rows[other].pk, method, body)[0], 404, method)
            rows[other].refresh_from_db()
            self.assertEqual(rows[other].name, 'Sales')
            # A row made here is of here.
            self.assertEqual(self.fetch(own, 'POST', {
                'name': 'Made in ' + name, 'head': ''})[0], 201)
            made = Department.objects.get(name='Made in ' + name)
            self.assertEqual(made.site, sites[name])
            made.delete()
        # Without a session, nothing.
        self.driver.delete_all_cookies()
        self.driver.get(self.url('/accounts/login/'))
        status, body = self.fetch(own)
        self.assertNotEqual(status, 200)
        self.assertNotIn('ZQX', body)
