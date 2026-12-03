"""Regressions of the review of the 0.8.0 release: each test failed before its
fix."""

import base64
import json
from datetime import timedelta
from unittest import mock

from django import forms
from django.contrib.auth.models import Permission, User
from django.contrib.contenttypes.models import ContentType
from django.contrib.sessions.backends.db import SessionStore
from django.contrib.sites.models import Site
from django.core import mail
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.base import ContentFile
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework import serializers, viewsets
from rest_framework.test import APIRequestFactory

from demoapp.models import Community, Country, Meetup, PeopleGroup
from djgentelella.async_notification.models import (
    AttachedFile,
    EmailNotification,
)
from djgentelella.async_notification.sending import do_send_notification
from djgentelella.cruds.base import CRUDMixin
from djgentelella.cruds.filter import get_filters
from djgentelella.datasources import query
from djgentelella.datasources.base import (
    DataSourceUnavailable,
    ModelDataSource,
    register_datasource,
    unregister_datasource,
)
from djgentelella.designs import engine, factories, regions, registry
from djgentelella.designs.conditions import without_hidden
from djgentelella.designs.data_components import design_page_for
from djgentelella.designs.exposure import expose
from djgentelella.designs.models import Page
from djgentelella.designs.views import render_choose_parent
from djgentelella.designs.wizard import WizardBuild, site_allows
from djgentelella.feedback.forms import FeedbackForm
from djgentelella.fields.files import ChunkedFileField
from djgentelella.firmador_digital.access import decode_document_value
from djgentelella.forms.forms import GTForm
from djgentelella.locking import OptimisticLockMixin
from djgentelella.lov import register_lov, unregister_lov
from djgentelella.menu import export_tree, import_tree, validate_tree
from djgentelella.models import MenuItem, PushSubscription
from djgentelella.pwa import push
from djgentelella.search import GlobalSearch, search
from djgentelella.tests.Designs_Test import DesignState, design, node
from djgentelella.translations import store, transfer
from djgentelella.wizard import GTWizardView, Step

__all__ = ['R080AttachmentTests', 'R080ConsumerApiTests', 'R080DesignsTests',
           'R080FilterTests',
           'R080InputTests', 'R080LockingTests', 'R080MenuTests', 'R080PushTests',
           'R080SearchTests', 'R080TranslationTests', 'R080WizardTests']

PNG = base64.b64decode(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwACfAF+'
    'AAAAAElFTkSuQmCC')


def author(name, *codenames):
    user = User.objects.create_user(name, name + '@example.com', 'pw')
    user.user_permissions.set(Permission.objects.filter(
        codename__in=codenames, content_type__app_label='async_notification'))
    return user


class R080AttachmentTests(TestCase):
    def pending(self, user, **kwargs):
        return AttachedFile.objects.create(
            content_type=ContentType.objects.get_for_model(EmailNotification),
            file=ContentFile(PNG, name='secret.png'), uploaded_by=user,
            **{'object_id': 0, 'is_inline': True, **kwargs})

    def send(self, user, attached):
        notification = EmailNotification.objects.create(
            subject='s', recipients=['e@example.com'], user=user,
            message='<img src="/async_notification/preview-file/%d/">' % attached.pk)
        do_send_notification(notification.pk)
        return [part for message in mail.outbox for part in message.attachments]

    def test_the_email_does_not_carry_the_pending_image_of_another_user(self):
        owner, other = author('owner'), author('other', 'add_emailnotification')
        self.assertEqual(self.send(other, self.pending(owner)), [])

    def test_the_email_carries_the_author_s_own_image(self):
        owner = author('owner', 'add_emailnotification')
        self.assertEqual(len(self.send(owner, self.pending(owner))), 1)

    def test_the_email_does_not_carry_the_attachment_of_another_object(self):
        other = author('other', 'add_emailnotification')
        attached = self.pending(None, object_id=99, is_inline=False)
        self.assertEqual(self.send(other, attached), [])

    def test_a_template_saved_by_the_api_links_its_images(self):
        owner = author('owner', 'add_emailtemplate')
        attached = self.pending(owner)
        self.client.force_login(owner)
        response = self.client.post(
            reverse('async_notification:api-emailtemplate-list'),
            json.dumps({'code': 'c', 'subject': 's', 'message':
                        '<img src="/async_notification/preview-file/%d/">'
                        % attached.pk}), content_type='application/json')
        self.assertEqual(response.status_code, 201, response.content)
        attached.refresh_from_db()
        self.assertNotEqual(attached.object_id, 0)
        self.assertEqual(attached.content_type.model, 'emailtemplate')

    def test_a_body_does_not_take_a_file_that_is_not_an_image(self):
        owner = author('owner', 'add_emailnotification', 'view_emailnotification')
        attached = self.pending(None, is_inline=False)
        self.client.force_login(owner)
        url = reverse('async_notification:preview_file', args=[attached.pk])
        self.client.post(
            reverse('async_notification:api-emailnotification-list'),
            json.dumps({'subject': 's', 'message': '<img src="%s">' % url,
                        'recipients': ['e@example.com']}),
            content_type='application/json')
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_reassociate_with_an_odd_id_is_a_404(self):
        self.client.force_login(author('owner', 'add_emailnotification'))
        for value in ('²', '9' * 5000):
            response = self.client.post(
                reverse('async_notification:reassociate_files'),
                {'upload_session': 's', 'object_id': value,
                 'content_type': 'async_notification.emailnotification'})
            self.assertEqual(response.status_code, 404)


class R080MenuTests(TestCase):
    def setUp(self):
        MenuItem.objects.all().delete()
        self.site = Site.objects.create(domain='z.example', name='z')

    def test_importing_the_global_menu_keeps_the_items_of_the_sites(self):
        root = MenuItem.objects.create(title='G', url_name='/g')
        mine = MenuItem.objects.create(title='Mine', url_name='/m', site=self.site,
                                       parent=root)
        import_tree(export_tree(None), None)
        mine.refresh_from_db()
        self.assertEqual(mine.parent_id, root.pk)
        import_tree([], None)
        mine.refresh_from_db()
        self.assertIsNone(mine.parent_id)

    def test_a_round_trip_keeps_the_order(self):
        root = MenuItem.objects.create(title='R', url_name='/r', key='r',
                                       site=self.site)
        MenuItem.objects.create(title='B', url_name='/b', parent=root, site=self.site)
        MenuItem.objects.create(title='A', url_name='/a', parent=root, key='a',
                                site=self.site)
        data = export_tree(self.site)
        import_tree(data, self.site)
        self.assertEqual(export_tree(self.site), data)

    def test_a_key_the_model_takes_is_valid(self):
        MenuItem.objects.create(title='M', url_name='/m', key='Main')
        self.assertEqual(validate_tree(export_tree(None), None), [])

    def test_empty_translations_are_saved(self):
        item = MenuItem.objects.create(title='M', url_name='/m')
        item.translations = None
        item.save()
        self.assertEqual(MenuItem.objects.get(pk=item.pk).translations, {})


class R080KeyForm(GTForm, forms.ModelForm):
    class Meta:
        model = MenuItem
        fields = ['title', 'key']
        widgets = {'title': forms.TextInput, 'key': forms.TextInput}


class R080SiteForm(GTForm, forms.ModelForm):
    class Meta:
        model = MenuItem
        fields = ['site']
        widgets = {'site': forms.Select}


class R080Wizard(GTWizardView):
    model = MenuItem
    steps = [Step('a', R080KeyForm), Step('b', R080SiteForm)]
    success_url = '/ok/'


class R080EditWizard(R080Wizard):
    optimistic_lock = True

    def get_object(self):
        return MenuItem.objects.get(pk=self.kwargs['pk'])


class R080ComputedWizard(R080Wizard):
    steps = [Step('a', R080KeyForm),
             Step('b', R080SiteForm, condition=lambda wizard: wizard.cleaned_value(
                 'a', 'title') == 'BIG'),
             Step('c', R080SiteForm)]


@override_settings(LANGUAGE_CODE='en')
class R080WizardTests(TestCase):
    def setUp(self):
        self.session = SessionStore()
        self.user = User.objects.create(username='x', is_superuser=True)

    def call(self, view, data=None, **kwargs):
        factory = RequestFactory()
        request = factory.get('/w/') if data is None else factory.post('/w/', data)
        request.session, request.user = self.session, self.user
        return view.as_view()(request, **kwargs)

    def test_a_constraint_over_two_steps_is_a_form_error(self):
        site = Site.objects.get_current()
        MenuItem.objects.create(title='t', url_name='/', key='k', site=site)
        self.call(R080Wizard, {'wizard_step': 'a', 'wizard_action': 'next',
                               'a-title': 't', 'a-key': 'k'})
        response = self.call(R080Wizard, {'wizard_step': 'b',
                                          'wizard_action': 'finish',
                                          'b-site': site.pk})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context_data['wizard']['form'].errors)
        self.assertEqual(MenuItem.objects.filter(key='k').count(), 1)

    def test_a_wizard_only_opened_starts_from_the_current_version(self):
        item = MenuItem.objects.create(title='x', url_name='/', key='k')
        self.call(R080EditWizard, pk=item.pk)
        MenuItem.objects.filter(pk=item.pk).update(title='y')
        self.call(R080EditWizard, pk=item.pk)
        self.call(R080EditWizard, {'wizard_step': 'a', 'wizard_action': 'next',
                                   'a-title': 'z', 'a-key': 'k'}, pk=item.pk)
        response = self.call(R080EditWizard, {
            'wizard_step': 'b', 'wizard_action': 'finish', 'b-site': ''}, pk=item.pk)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(MenuItem.objects.get(pk=item.pk).title, 'z')

    def test_a_change_while_typing_is_still_a_conflict(self):
        item = MenuItem.objects.create(title='x', url_name='/', key='k')
        self.call(R080EditWizard, {'wizard_step': 'a', 'wizard_action': 'next',
                                   'a-title': 'z', 'a-key': 'k'}, pk=item.pk)
        MenuItem.objects.filter(pk=item.pk).update(title='y')
        self.call(R080EditWizard, pk=item.pk)
        self.call(R080EditWizard, {'wizard_step': 'b', 'wizard_action': 'finish',
                                   'b-site': ''}, pk=item.pk)
        self.assertEqual(MenuItem.objects.get(pk=item.pk).title, 'y')

    def test_a_condition_sees_the_computed_value_in_the_next_request(self):
        self.call(R080ComputedWizard, {'wizard_step': 'a', 'wizard_action': 'next',
                                       'a-title': 'x', 'a-key': 'k'})
        state = next(iter(self.session['gt_wizard'].values()))
        state['computed'] = {'a': {'title': 'BIG'}}
        state['current'] = 'b'
        self.session.modified = True
        response = self.call(R080ComputedWizard)
        self.assertEqual([step['name'] for step in
                          response.context_data['wizard']['steps']], ['a', 'b', 'c'])


class R080MeetupSerializer(serializers.ModelSerializer):
    class Meta:
        model = Meetup
        fields = ['title', 'starts_at']


class R080MeetupViewSet(OptimisticLockMixin, viewsets.ModelViewSet):
    queryset = Meetup.objects.all()
    serializer_class = R080MeetupSerializer
    permission_classes = ()
    authentication_classes = ()


class R080LockingTests(TestCase):
    def test_the_etag_of_an_update_is_the_one_of_the_next_read(self):
        meetup = Meetup.objects.create(title='m', starts_at=timezone.now())
        view = R080MeetupViewSet.as_view({'patch': 'partial_update',
                                          'get': 'retrieve'})
        factory = APIRequestFactory()
        before = view(factory.get('/'), pk=meetup.pk)['ETag']
        saved = view(factory.patch(
            '/', {'starts_at': '2026-01-02T10:00:00Z'}, format='json',
            headers={'If-Match': before}), pk=meetup.pk)
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(saved['ETag'], view(factory.get('/'), pk=meetup.pk)['ETag'])


class R080FilterTests(TestCase):
    def test_a_unique_field_filters(self):
        Site.objects.create(domain='a.example', name='a')
        request = RequestFactory().get('/', {'domain': 'a.example'})
        queryset = Site.objects.all()
        for found in get_filters(Site, ['domain'], request):
            queryset = found.get_filter(queryset)
        self.assertEqual([site.domain for site in queryset], ['a.example'])


class R080PushTests(TestCase):
    KEYS = {'p256dh': 'abcd', 'auth': 'abcd'}

    def test_an_endpoint_read_as_another_host_is_refused(self):
        for endpoint in ('https://127.0.0.1\\.google.com/x', 'https://[abc',
                         'https://fcm.googleapis.com@127.0.0.1/x', '\ud800',
                         'https://fcm.googleapis.com:x/', 'https://a b.google.com/'):
            with self.assertRaises(ValidationError, msg=endpoint):
                push.clean_subscription({'endpoint': endpoint, 'keys': self.KEYS})

    def test_a_push_service_is_taken(self):
        endpoint = 'https://fcm.googleapis.com/fcm/send/a:b_c-d'
        self.assertEqual(push.clean_subscription(
            {'endpoint': endpoint, 'keys': self.KEYS})[0], endpoint)

    def test_resubscribe_with_a_lone_surrogate_is_not_a_500(self):
        self.assertIsNone(push.resubscribe(
            {'endpoint': '\ud800', 'keys': {'auth': 'x'}}, {}))

    def test_a_broker_that_is_down_does_not_break_the_request(self):
        with mock.patch.object(push, 'push_enabled', return_value=True), \
                mock.patch.object(push, 'dispatch_notification',
                                  side_effect=ConnectionError), \
                self.assertLogs('django.test', 'ERROR'), \
                self.captureOnCommitCallbacks(execute=True):
            push.on_notification_saved(None, object(), True)

    @override_settings(GT_PUSH_UNSUBSCRIBE_ON_LOGOUT=True)
    def test_logout_forgets_a_renewed_subscription(self):
        user = User.objects.create(username='x')
        old = {'endpoint': 'https://fcm.googleapis.com/a', 'keys': self.KEYS}
        push.subscribe(user, old)
        request = RequestFactory().get('/')
        request.session = SessionStore()
        push.remember_in_session(request, old['endpoint'])
        push.resubscribe(old, {'endpoint': 'https://fcm.googleapis.com/b',
                               'keys': self.KEYS})
        push.on_user_logged_out(None, request=request, user=user)
        self.assertFalse(PushSubscription.objects.filter(user=user).exists())


class R080Down(ModelDataSource):
    def get_queryset(self, request):
        raise DataSourceUnavailable()


class R080SearchTests(TestCase):
    def setUp(self):
        self.user = User.objects.create(username='x', is_superuser=True)
        for cls, name in ((R080Down, 'tests.r080.down'),
                          (ModelDataSource, 'tests.r080.up')):
            source = cls(Country, name=name, fields=['id', 'name'])
            source.global_search = GlobalSearch(fields={'name': 'A'})
            register_datasource(source)
            self.addCleanup(unregister_datasource, name)
        Country.objects.create(name='Needle')

    def request(self):
        request = RequestFactory().get('/')
        request.user = self.user
        return request

    def test_a_source_that_is_down_leaves_the_others(self):
        groups = search(self.request(), 'Needle',
                        sources=['tests.r080.down', 'tests.r080.up'])
        self.assertEqual([group.source for group in groups], ['tests.r080.up'])

    def test_a_huge_page_or_offset_is_an_empty_answer(self):
        self.client.force_login(self.user)
        big = '9' * 20
        self.assertEqual(self.client.get('/gtapis/search/', {
            'q': 'needle', 'sources': 'tests.r080.up', 'offset': big}).status_code, 200)


@override_settings(LANGUAGE_CODE='en')
class R080TranslationTests(TestCase):
    def setUp(self):
        register_lov('r080')(lambda request=None, **kwargs: [
            ('', '---')] + [('v%d' % i, 'V%d' % i) for i in range(600)])
        self.addCleanup(unregister_lov, 'r080')

    def test_the_screen_of_a_long_list_fits_in_one_post(self):
        self.client.force_login(User.objects.create(username='x', is_superuser=True))
        page = self.client.get(reverse('gt_translations_lov', args=['r080']))
        self.assertLess(page.content.count(b'name="v') + page.content.count(b'name="k'),
                        1000)
        self.assertContains(page, 'gt-translations-pages')

    def test_the_blank_option_does_not_stop_the_save(self):
        self.assertEqual(store.save_lov('r080', {'': {'es': ''}, 'v1': {'es': 'Uno'}}),
                         [])
        self.assertEqual(store.lov_translations('r080'), {'v1': {'es': 'Uno'}})

    def test_a_malformed_file_is_an_error(self):
        for value in (5, True, 'x', {'a': 1}):
            result = transfer._plan({'format': transfer.FORMAT,
                                     'version': transfer.VERSION, 'pages': value})
            self.assertTrue(result[1], value)


def parent_choice(request):
    return render_choose_parent(
        request, model=MenuItem, perms=['djgentelella.view_menuitem'],
        site_field='site', title='Choose', url_for=lambda obj: '/x/%s/' % obj.pk,
        queryset=MenuItem.objects.exclude(title='left out'))


class R080ConsumerApiTests(DesignState, TestCase):
    """What djgentelella-editor asked for: each one is additive."""

    def setUp(self):
        super().setUp()
        registry.get_components()
        expose(Country)
        MenuItem.objects.all().delete()

    def test_choose_parent_without_a_page(self):
        ours, theirs = (Site.objects.create(domain=name, name=name)
                        for name in ('a.example', 'b.example'))
        for title, site in (('mine', ours), ('global', None), ('other', theirs),
                            ('left out', ours)):
            MenuItem.objects.create(title=title, url_name='/', site=site)
        request = RequestFactory().get('/', headers={'host': 'a.example'})
        request.site = ours
        request.session = SessionStore()
        request.user = User.objects.create(username='x', is_superuser=True)
        with override_settings(ALLOWED_HOSTS=['*']):
            html = parent_choice(request).content.decode()
        item = MenuItem.objects.get(title='mine')
        self.assertIn('href="/x/%s/"' % item.pk, html)
        self.assertNotIn('data-gtdesign-page', html)
        links = html.split('gtdesign-choose-parent')[1]
        self.assertIn('global', links)
        self.assertNotIn('>other<', links)
        self.assertNotIn('>left out<', links)

    def test_choose_parent_needs_the_permissions(self):
        request = RequestFactory().get('/')
        request.user = User.objects.create(username='x')
        with self.assertRaises(PermissionDenied):
            parent_choice(request)

    def classic(self, **props):
        return design(node('crud_classic', 'crud', {
            'model': 'demoapp.Country', 'list_fields': ['name', 'code'], **props}))

    def test_crud_classic_takes_column_labels(self):
        resolved, errors = engine.resolve(self.classic(
            column_labels={'name': 'Land', 'code': ''}))
        self.assertEqual(errors, [])
        build = resolved.nodes['crud'].build
        self.assertEqual(build.column_labels, {'name': 'Land'})
        self.assertEqual(factories.crud_view_for(build).column_labels,
                         {'name': 'Land'})
        resolved, errors = engine.resolve(self.classic(column_labels={'nope': 'x'}))
        self.assertIn('column_labels', str(errors[0]))

    def test_crudview_takes_column_labels(self):
        class View(CRUDMixin):
            model = Country
            view_type = 'list'
            list_fields = ['name', 'code']
            namespace = None
            column_labels = {'name': 'Land'}
        view = View()
        view.request = RequestFactory().get('/')
        context = {}
        view.get_urls_and_fields(context)
        self.assertEqual(context['fields']['name'][0], 'Land')
        self.assertNotEqual(context['fields']['code'][0], 'Land')

    def test_the_menu_of_a_design_takes_translations(self):
        for texts, valid in (({'es': 'Paises'}, True), ({'xx': 'x'}, False),
                             ({'es': 'x' * 501}, False), ({'es': 1}, False)):
            document = self.classic()
            document['meta']['menu'] = {'category': 'main', 'translations': texts}
            self.assertEqual(not engine.resolve(document)[1], valid, texts)


class R080InputTests(TestCase):
    def test_the_password_change_page(self):
        self.client.force_login(User.objects.create_user('x', password='pw'))
        self.assertContains(self.client.get('/accounts/password_change/'),
                            'name="new_password1"')

    def test_a_feedback_url_that_is_not_one(self):
        form = FeedbackForm({'url': '//[x', 'kind': 'bug', 'text': 'x'})
        form.is_valid()
        self.assertEqual(form.cleaned_data.get('url'), '')

    def test_an_upload_value_that_is_not_an_object(self):
        for value in ('"token"', '["token"]'):
            self.assertIsNone(ChunkedFileField().parse_value(value))

    def test_a_deep_document_reference(self):
        self.assertIsNone(decode_document_value(
            base64.b64encode(b'[' * 100000).decode()))


class R080DesignsTests(TestCase):
    def request(self, site=None):
        request = RequestFactory().get('/')
        request.user = User(is_superuser=True, is_active=True)
        request.site = site or Site.objects.get_current()
        return request

    def test_a_hidden_column_with_a_relation_path(self):
        self.assertEqual(without_hidden(
            ['-category__name', 'price', 'category'], {'category__name'}),
            ['price', 'category'])

    def test_a_hidden_colour_is_not_drawn(self):
        build = regions.CalendarBuild('n', 'calendar', {}, color_field='kind')
        row = {'pk': 1, 'kind': '#ff0000'}
        self.assertEqual(regions.row_color(build, row), '#ff0000')
        self.assertIsNone(regions.row_color(build, row, hidden={'kind'}))

    def test_the_wizard_of_a_page_keeps_the_site_of_its_exposure(self):
        ours, theirs = (Site.objects.create(domain=name, name=name)
                        for name in ('a.example', 'b.example'))
        build = WizardBuild('n', 'wizard', {}, mode='edit', model=MenuItem,
                            parent_site_field='site')
        item = MenuItem.objects.create(title='t', url_name='/', site=theirs)
        self.assertFalse(site_allows(build, item, self.request(ours)))
        self.assertTrue(site_allows(build, item, self.request(theirs)))

    def test_a_constraint_with_the_site_is_an_error(self):
        site = Site.objects.get_current()
        MenuItem.objects.create(title='t', url_name='/', key='k', site=site)
        self.assertTrue(factories.site_errors(
            MenuItem(title='t', key='k', site=site), 'site',
            {'title', 'key', 'site'}))
        self.assertFalse(factories.site_errors(
            MenuItem(title='t', key='other', site=site), 'site',
            {'title', 'key', 'site'}))

    def test_a_many_to_many_count_does_not_multiply_the_others(self):
        group = PeopleGroup.objects.create(name='a')
        PeopleGroup.objects.create(name='b')
        for name in 'xyz':
            group.communities.add(Community.objects.create(name=name))
        source = ModelDataSource(PeopleGroup, name='tests.r080.groups',
                                 fields=['id', 'name', 'communities'])
        values = query.aggregate(source, self.request(), {'aggregates': [
            {'fn': 'count'}, {'fn': 'count_distinct', 'column': 'communities'}]})
        self.assertEqual(values, [{'count': 2, 'communities__count_distinct': 3}])

    def test_numbers_and_dates_at_the_edge(self):
        source = ModelDataSource(Meetup, name='tests.r080.meetups',
                                 fields=['id', 'starts_at'])
        colmap = source.column_map(self.request())
        with self.assertRaises(ValidationError):
            query.coerce_value(colmap['id'], '1e300000')
        with self.assertRaises(ValidationError):
            query.coerce_value(colmap['starts_at'], '9999-12-31T23:59:59-06:00')
        Meetup.objects.create(title='m', starts_at=timezone.now() - timedelta(days=1))
        q = query.filter_q(source, self.request(), {
            'column': 'starts_at', 'op': 'between',
            'value': ['2020-01-01', '9999-12-30']}, colmap, Meetup)
        self.assertEqual(Meetup.objects.filter(q).count(), 1)

    def test_a_row_link_prefers_the_page_of_the_site(self):
        ours, theirs = (Site.objects.create(domain=name, name=name)
                        for name in ('a.example', 'b.example'))
        for site in (theirs, ours):
            Page.objects.create(path='p', site=site, document={'meta': {}})
        self.assertEqual(design_page_for('page:p', ours).site, ours)
        self.assertEqual(design_page_for('page:p', theirs).site, theirs)
