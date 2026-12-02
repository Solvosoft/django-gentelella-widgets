"""Two people at the same time (scenarios C2, D3, E3, R2, R5): each race ends
with one result, nothing doubled, and no exception that is not the refusal.

They need row locks: PostgreSQL or MySQL. SQLite serializes the database.
"""

import threading
from unittest import skipUnless

from django.contrib.auth.models import Group, User
from django.contrib.sites.models import Site
from django.core import mail
from django.db import connection, connections
from django.test import TransactionTestCase, override_settings, tag
from django.utils import timezone
from rest_framework import serializers, viewsets
from rest_framework.test import APIRequestFactory

from demoapp.models import Meetup, SupportTicket
from djgentelella.async_notification.models import EmailNotification
from djgentelella.async_notification.sending import do_send_notification
from djgentelella.designs import publishing
from djgentelella.designs.models import Page
from djgentelella.flows import TransitionNotAllowed, get_flow, publish_definition
from djgentelella.flows.models import FlowDefinition, FlowInstance
from djgentelella.flows.timers import process_due
from djgentelella.locking import OptimisticLockMixin
from djgentelella.lov import register_lov, unregister_lov
from djgentelella.menu import export_tree, import_tree
from djgentelella.models import LOVTranslation, MenuItem, PushSubscription
from djgentelella.pwa import push
from djgentelella.tests.Designs_Test import design
from djgentelella.translations import store

ROUNDS = 5


def race(*functions):
    """Run them at once, each in its own thread and connection: the results
    and the exceptions, in order."""
    barrier = threading.Barrier(len(functions))
    results = [None] * len(functions)

    def run(index, function):
        try:
            connection.ensure_connection()
            barrier.wait(10)
            results[index] = function()
        except BaseException as error:  # noqa: BLE001 -- it is the result
            results[index] = error
        finally:
            connections.close_all()

    threads = [threading.Thread(target=run, args=item)
               for item in enumerate(functions)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    return results


class RaceMeetupSerializer(serializers.ModelSerializer):
    class Meta:
        model = Meetup
        fields = ['title', 'city']


class RaceMeetupViewSet(OptimisticLockMixin, viewsets.ModelViewSet):
    queryset = Meetup.objects.all()
    serializer_class = RaceMeetupSerializer
    permission_classes = ()
    authentication_classes = ()


@tag('scenarios')
@skipUnless(connection.features.has_select_for_update, 'needs row locks')
@override_settings(LANGUAGE_CODE='en')
class ConcurrencyTests(TransactionTestCase):
    def setUp(self):
        Site.objects.clear_cache()
        group, _created = Group.objects.get_or_create(name='Support')
        self.users = [User.objects.create_superuser(name, '', 'x')
                      for name in ('ana', 'beto')]
        group.user_set.add(*self.users)

    def assertNoErrors(self, results, allowed=()):
        self.assertEqual([repr(item) for item in results
                          if isinstance(item, BaseException)
                          and not isinstance(item, allowed)], [])

    def ticket(self):
        return SupportTicket.objects.create(subject='s', reporter=self.users[0])

    def test_one_instance_for_two_starts(self):
        flow = get_flow('demoapp.TicketFlow')
        for _round in range(ROUNDS):
            ticket = self.ticket()
            self.assertNoErrors(race(*[
                lambda user=user: flow.start(ticket, user) for user in self.users]))
            self.assertEqual(FlowInstance.objects.filter(
                object_id=str(ticket.pk)).count(), 1)
            # The automatic triage ran once.
            self.assertEqual(flow.history(ticket).filter(
                transition='triage').count(), 1)

    def test_two_decisions_make_one(self):
        flow = get_flow('demoapp.TicketFlow')
        for _round in range(ROUNDS):
            ticket = self.ticket()
            flow.start(ticket, self.users[0])
            results = race(lambda: flow.run(ticket, 'start', self.users[0]),
                           lambda: flow.run(ticket, 'start', self.users[1]))
            self.assertNoErrors(results, TransitionNotAllowed)
            self.assertEqual(sum(isinstance(item, TransitionNotAllowed)
                                 for item in results), 1)
            self.assertEqual(flow.history(ticket).filter(
                transition='start').count(), 1)

    def test_one_claim(self):
        flow = get_flow('demoapp.TicketFlow')
        for _round in range(ROUNDS):
            ticket = self.ticket()
            flow.start(ticket, self.users[0])
            results = race(*[lambda user=user: flow.claim(ticket, user)
                             for user in self.users])
            self.assertNoErrors(results, TransitionNotAllowed)
            self.assertEqual(sum(isinstance(item, TransitionNotAllowed)
                                 for item in results), 1)

    def test_a_deadline_runs_once(self):
        flow = get_flow('demoapp.TicketFlow')
        ticket = self.ticket()
        instance = flow.start(ticket, self.users[0])
        past = timezone.now() - timezone.timedelta(hours=1)
        for token in instance.tokens:
            token['due'] = past.isoformat()
        instance.due_at = past
        instance.save()
        self.assertNoErrors(race(process_due, process_due, process_due))
        self.assertEqual(flow.history(ticket).filter(
            transition='escalate').count(), 1)

    def test_an_email_is_sent_once(self):
        for _round in range(ROUNDS):
            mail.outbox.clear()
            notification = EmailNotification.objects.create(
                subject='s', message='m', recipients=['a@example.com'])
            self.assertNoErrors(race(*[
                lambda: do_send_notification(notification.pk)] * 3))
            self.assertEqual(len(mail.outbox), 1)

    def test_one_of_two_edits_is_a_conflict(self):
        view = RaceMeetupViewSet.as_view({'patch': 'partial_update',
                                          'get': 'retrieve'})
        factory = APIRequestFactory()
        for _round in range(ROUNDS):
            meetup = Meetup.objects.create(title='m', starts_at=timezone.now())
            version = view(factory.get('/'), pk=meetup.pk)['ETag']
            results = race(*[lambda city=city: view(factory.patch(
                '/', {'city': city}, format='json', headers={'If-Match': version}),
                pk=meetup.pk).status_code for city in ('Lima', 'Quito')])
            self.assertNoErrors(results)
            self.assertEqual(sorted(results), [200, 409])

    def test_a_page_published_twice_is_one_page(self):
        document = design()
        self.assertEqual(publishing.validate(document), [])
        site = Site.objects.create(domain='race.example', name='race')
        for scope in (None, site):
            for _round in range(ROUNDS):
                Page.objects.all().delete()
                results = race(*[lambda: publishing.publish(
                    document, site=scope, path='race')] * 3)
                self.assertNoErrors(results)
                self.assertEqual(Page.objects.filter(site=scope).count(), 1)

    def test_a_flow_published_twice_has_one_active_version(self):
        document = {'schema_version': 2, 'name': 'race.flow',
                    'model': 'demoapp.Country', 'initial': 'a',
                    'states': [{'id': 'a'}, {'id': 'b'}],
                    'transitions': [{'name': 'go', 'source': 'a', 'target': 'b'}]}
        for _round in range(ROUNDS):
            FlowDefinition.objects.filter(name='race.flow').delete()
            for _version in range(2):  # the first one, and over another
                self.assertNoErrors(race(*[
                    lambda: publish_definition(document)] * 3))
            found = FlowDefinition.objects.filter(name='race.flow')
            self.assertEqual(found.filter(is_active=True).count(), 1)
            versions = list(found.values_list('version', flat=True))
            self.assertEqual(len(versions), len(set(versions)))

    def test_a_menu_imported_twice_is_not_doubled(self):
        for _round in range(ROUNDS):
            MenuItem.objects.all().delete()
            root = MenuItem.objects.create(title='R', url_name='/r', key='r')
            MenuItem.objects.create(title='A', url_name='/a', parent=root)
            data = export_tree(None)
            for empty in (False, True):
                if empty:
                    MenuItem.objects.all().delete()
                self.assertNoErrors(race(*[lambda: import_tree(data, None)] * 3))
                self.assertEqual(export_tree(None), data)

    def test_a_device_subscribed_twice_is_one_row(self):
        data = {'endpoint': 'https://fcm.googleapis.com/x',
                'keys': {'p256dh': 'abcd', 'auth': 'abcd'}}
        for _round in range(ROUNDS):
            PushSubscription.objects.all().delete()
            self.assertNoErrors(race(*[
                lambda user=user: push.subscribe(user, data)
                for user in self.users * 2]))
            self.assertEqual(PushSubscription.objects.count(), 1)

    def test_a_label_saved_twice_is_one_row(self):
        register_lov('race')(lambda request=None, **kwargs: [('v', 'V')])
        self.addCleanup(unregister_lov, 'race')
        for _round in range(ROUNDS):
            LOVTranslation.objects.all().delete()
            self.assertNoErrors(race(*[
                lambda text=text: store.save_lov('race', {'v': {'es': text}})
                for text in 'abcd']))
            self.assertEqual(LOVTranslation.objects.count(), 1)
