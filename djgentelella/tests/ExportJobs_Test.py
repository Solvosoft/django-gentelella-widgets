"""Exports of the data sources in the background (djgentelella.export_jobs)."""

import json
import os
import shutil
import tempfile
import threading
from datetime import timedelta
from io import StringIO
from unittest import mock, skipUnless

from django.contrib.auth.models import Permission, User
from django.contrib.sites.models import Site
from django.core.files.base import ContentFile
from django.core.management import call_command
from django.db import connection
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone, translation

from demoapp.models import Product, ProductCategory
from djgentelella.datasources.base import (
    ModelDataSource,
    register_datasource,
    unregister_datasource,
)
from djgentelella.export_jobs import HANDLER, jobs
from djgentelella.export_jobs.models import ExportJob, export_storage
from djgentelella.models import Notification
from djgentelella.scoped import current_scope
from djgentelella.tests.Computed_Test import DOUBLE
from djgentelella.tests.DesignsData_Test import grant

SOURCE = 'tests.export_jobs'
SEEN = []


class SeenSource(ModelDataSource):
    """Says how it was read."""

    def get_queryset(self, request):
        SEEN.append({'user': request.user, 'scope': current_scope(),
                     'query': request.GET.dict(),
                     'language': translation.get_language(),
                     'zone': timezone.get_current_timezone_name(),
                     'prepared': getattr(request, 'prepared', False),
                     'match': request.resolver_match})
        return super().get_queryset(request)


def prepare(user, request):
    request.prepared = True


def broken(user, request):
    raise RuntimeError('prepare')


def strict(user, perm, scope, *, obj=None, request=None):
    """Only in the Site called as the user."""
    return scope.name == user.username if isinstance(scope, Site) else None


ROOT = tempfile.mkdtemp()
SETTINGS = {'GT_DATASOURCE_EXPORT_HANDLER': HANDLER, 'GT_EXPORT_JOB_MIN_ROWS': 2,
            'GT_EXPORT_JOB_ROOT': ROOT, 'ALLOWED_HOSTS': ['*']}


class ExportJobBase:
    def make(self):
        Site.objects.clear_cache()
        SEEN.clear()
        self.site = Site.objects.create(domain='one.example', name='ana')
        self.other = Site.objects.create(domain='two.example', name='two')
        self.user = grant(User.objects.create_user('ana'), 'demoapp.view_product')
        self.client.force_login(self.user)
        self.category = ProductCategory.objects.create(name='C')
        for index in range(4):
            Product.objects.create(name='P%d' % index, price=index,
                                   category=self.category, status='active')
        register_datasource(SeenSource(
            Product, name=SOURCE, perms=['demoapp.view_product'],
            fields=['name', 'price', 'status']))
        self.addCleanup(unregister_datasource, SOURCE)

    def ask(self, fmt='csv', host='one.example', accept='application/json', **params):
        return self.client.get(
            reverse('gtdatasource-export', args=[SOURCE]),
            {'fmt': fmt, 'params': json.dumps(params)},
            headers={'host': host, 'accept': accept})

    def job(self, **params):
        response = self.ask(**params)
        self.assertEqual(response.status_code, 202, response.content)
        return ExportJob.objects.get(pk=response.json()['job'])

    def file(self, job, user=None):
        if user is not None:
            self.client.force_login(user)
        return self.client.get(reverse('gt_export_job_file', args=[job.pk]),
                               headers={'host': 'one.example'})


@override_settings(**SETTINGS)
class ExportJobTests(ExportJobBase, TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(ROOT, ignore_errors=True)

    def setUp(self):
        super().setUp()
        self.make()

    def test_from_asking_to_the_file(self):
        with translation.override('en'):
            job = self.job(filters=[{'column': 'name', 'op': 'ne', 'value': 'P0'}],
                           computed=[DOUBLE], columns=['name', 'double'],
                           ordering=['-name'])
        self.assertEqual((job.state, job.site, job.user),
                         (ExportJob.PENDING, self.site, self.user))
        self.assertEqual(self.file(job).status_code, 404)
        self.assertTrue(jobs.run(job.pk))
        job.refresh_from_db()
        self.assertEqual(job.state, ExportJob.DONE)
        response = self.file(job)
        body = b''.join(response.streaming_content).decode()
        self.assertEqual([line.split(',')[0] for line in
                          body.strip().splitlines()[1:]], ['P3', 'P2', 'P1'])
        self.assertIn('no-store', response['Cache-Control'])
        self.assertIn('attachment', response['Content-Disposition'])
        self.assertEqual(Notification.objects.filter(user=self.user).count(), 1)
        self.assertFalse(jobs.run(job.pk))

    def test_a_small_one_is_done_at_once(self):
        with override_settings(GT_EXPORT_JOB_MIN_ROWS=10):
            self.assertEqual(self.ask().status_code, 200)
        self.assertEqual(self.ask(filters=[{'column': 'name', 'value': 'P1'}])
                         .status_code, 200)
        self.assertFalse(ExportJob.objects.exists())

    def test_the_answer_of_a_page(self):
        response = self.ask(accept='text/html')
        self.assertEqual((response.status_code, response['Location']),
                         (303, reverse('gt_export_jobs')))

    def test_a_wrong_one_is_a_400_and_no_job(self):
        self.assertEqual(self.ask(columns=['nope']).status_code, 400)
        self.assertEqual(self.ask(fmt='nope').status_code, 400)
        self.assertFalse(ExportJob.objects.exists())

    def test_a_source_that_is_not_registered_is_done_at_once(self):
        request = mock.Mock(user=self.user, _request=None)
        loose = ModelDataSource(Product, name=SOURCE, perms=[])
        self.assertIsNone(jobs.start(request, loose, {}, 'csv'))

    def test_as_the_request_was(self):
        with translation.override('en'), timezone.override('Asia/Tokyo'), \
                override_settings(LANGUAGE_CODE='en'):
            job = self.job()
        ExportJob.objects.filter(pk=job.pk).update(
            query='a=1', language='en', timezone='Asia/Tokyo')
        SEEN.clear()
        with override_settings(GT_EXPORT_JOB_PREPARE=__name__ + '.prepare'):
            self.assertTrue(jobs.run(job.pk))
        seen = SEEN[-1]
        self.assertEqual((seen['user'], seen['query'], seen['language'], seen['zone']),
                         (self.user, {'a': '1'}, 'en', 'Asia/Tokyo'))
        self.assertEqual(seen['scope'], self.site)
        self.assertTrue(seen['prepared'])
        self.assertEqual(seen['match'].kwargs, {'name': SOURCE})

    def failed(self, job):
        self.assertFalse(jobs.run(job.pk))
        job.refresh_from_db()
        self.assertEqual(job.state, ExportJob.FAILED)
        self.assertFalse(job.file)
        return job.error

    def test_the_permission_of_then(self):
        job = self.job()
        self.user.user_permissions.clear()
        self.assertTrue(self.failed(job))

    def test_an_inactive_user_or_a_source_that_is_gone(self):
        for change, why in (
                (lambda: User.objects.update(is_active=False), 'not active'),
                (lambda: unregister_datasource(SOURCE), 'does not exist')):
            job = self.job()
            ExportJob.objects.filter(pk=job.pk).update(language='en')
            change()
            self.assertIn(why, self.failed(job))
            User.objects.update(is_active=True)

    def test_a_failure_says_nothing_of_why(self):
        job = self.job()
        with mock.patch('djgentelella.export_jobs.jobs.export',
                        side_effect=RuntimeError('SECRET path')), \
                self.assertLogs('djgentelella.export_jobs', 'ERROR'):
            self.assertNotIn('SECRET', self.failed(job))
        self.assertNotIn('SECRET', str(Notification.objects.values_list()))

    def test_the_scope_is_gone(self):
        job = self.job()
        ExportJob.objects.filter(pk=job.pk).update(scope_id='99999')
        self.failed(job)

    def test_too_large(self):
        job = self.job()
        with override_settings(GT_EXPORT_JOB_MAX_ROWS=1):
            self.failed(job)
        job = self.job()
        with override_settings(GT_EXPORT_JOB_MAX_BYTES=3):
            self.failed(job)

    def test_whose_file_it_is(self):
        job = self.job()
        jobs.run(job.pk)
        boss = User.objects.create_superuser('boss')
        other = grant(User.objects.create_user('eva'), 'demoapp.view_product')
        for user in (boss, other):
            self.assertEqual(self.file(job, user).status_code, 404)
            for name in ('gt_export_job', 'gt_export_job_delete'):
                method = self.client.post if 'delete' in name else self.client.get
                self.assertEqual(method(reverse(name, args=[job.pk])).status_code, 404)
        # Its links, not a text the CSRF token may hold by chance.
        self.assertNotContains(self.client.get(reverse('gt_export_jobs')),
                               reverse('gt_export_job_file', args=[job.pk]))
        self.client.logout()
        self.assertEqual(self.client.get(reverse('gt_export_job_file', args=[job.pk]))
                         .status_code, 302)
        self.assertEqual(self.file(job, self.user).status_code, 200)

    def test_without_the_permission_any_more(self):
        job = self.job()
        jobs.run(job.pk)
        self.user.user_permissions.clear()
        self.assertEqual(self.file(job).status_code, 403)

    @override_settings(
        GT_PERMISSION_PROVIDERS=[__name__ + '.strict'],
        AUTHENTICATION_BACKENDS=['djgentelella.scoped.ScopePermissionBackend',
                                 'django.contrib.auth.backends.ModelBackend'],
        MIDDLEWARE=['django.contrib.sessions.middleware.SessionMiddleware',
                    'django.contrib.auth.middleware.AuthenticationMiddleware',
                    'django.contrib.messages.middleware.MessageMiddleware',
                    'djgentelella.scoped.ScopeMiddleware'])
    def test_the_scope_of_the_job_not_of_who_downloads(self):
        self.user.user_permissions.clear()
        job = self.job()  # in "ana", where they may
        self.assertEqual(self.ask(host='two.example').status_code, 403)
        self.assertTrue(jobs.run(job.pk))
        for host in ('one.example', 'two.example'):
            response = self.client.get(reverse('gt_export_job_file', args=[job.pk]),
                                       headers={'host': host})
            self.assertEqual(response.status_code, 200, host)
        Site.objects.filter(pk=self.site.pk).update(name='renamed')
        Site.objects.clear_cache()
        self.assertEqual(self.file(job).status_code, 403)

    def test_the_limit(self):
        with override_settings(GT_EXPORT_JOB_MAX_ACTIVE=2):
            one, _two = self.job(), self.job()
            self.assertEqual(self.ask().status_code, 400)
            jobs.run(one.pk)
            self.assertEqual(self.ask().status_code, 202)
            ExportJob.objects.update(state=ExportJob.RUNNING,
                                     heartbeat_at=timezone.now() - timedelta(hours=2))
            # Those that stopped take no place.
            self.assertEqual(self.ask().status_code, 202)

    def test_one_that_stopped(self):
        job = self.job()
        ExportJob.objects.update(state=ExportJob.RUNNING,
                                 heartbeat_at=timezone.now())
        self.assertEqual(jobs.give_up_stale(), 0)
        ExportJob.objects.update(heartbeat_at=timezone.now() - timedelta(hours=2))
        self.assertEqual(jobs.give_up_stale(), 1)
        job.refresh_from_db()
        self.assertEqual(job.state, ExportJob.FAILED)

    def test_given_up_while_it_was_done(self):
        job = self.job()

        def give_up(*args, **kwargs):
            ExportJob.objects.update(state=ExportJob.FAILED)
            return original(*args, **kwargs)

        original = jobs._write
        before = set(export_storage().listdir('')[1]) \
            if export_storage().exists('') else set()
        with mock.patch.object(jobs, '_write', give_up):
            self.assertFalse(jobs.run(job.pk))
        job.refresh_from_db()
        self.assertEqual(job.state, ExportJob.FAILED)
        self.assertEqual(set(export_storage().listdir('')[1]), before)

    def test_they_expire(self):
        job = self.job()
        jobs.run(job.pk)
        job.refresh_from_db()
        path = job.file.path
        ExportJob.objects.update(expires_at=timezone.now())
        self.assertEqual(self.file(job).status_code, 404)
        with self.captureOnCommitCallbacks(execute=True):
            call_command('delete_expired_exports', stdout=StringIO())
        self.assertFalse(ExportJob.objects.exists())
        self.assertFalse(export_storage().exists(path))

    def test_deleting_one(self):
        job = self.job()
        jobs.run(job.pk)
        job.refresh_from_db()
        name = job.file.name
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse('gt_export_job_delete', args=[job.pk]))
        self.assertFalse(export_storage().exists(name))

    def test_the_command_and_the_pages(self):
        job = self.job()
        out = StringIO()
        call_command('process_export_jobs', stdout=out)
        self.assertIn('1 done', out.getvalue())
        self.assertContains(self.client.get(reverse('gt_export_jobs')),
                            reverse('gt_export_job_file', args=[job.pk]))
        state = self.client.get(reverse('gt_export_job', args=[job.pk])).json()
        self.assertEqual((state['state'], state['ready']), ('done', True))

    def test_without_the_setting_there_is_nothing(self):
        job = self.job()
        with override_settings(GT_DATASOURCE_EXPORT_HANDLER=None):
            self.assertEqual(self.ask().status_code, 200)
            for name, args in (('gt_export_jobs', ()), ('gt_export_job', (job.pk,)),
                               ('gt_export_job_file', (job.pk,))):
                self.assertEqual(self.client.get(reverse(name, args=args)).status_code,
                                 404)

    def test_the_queue_is_down(self):
        with override_settings(CELERY_BROKER_URL='memory://'), \
                mock.patch.dict('sys.modules',
                                {'djgentelella.export_jobs.tasks': None}), \
                self.assertLogs('djgentelella.export_jobs', 'ERROR'):
            jobs.enqueue(1)

    def test_the_file_goes_with_the_row(self):
        for delete in (lambda job: job.delete(),
                       lambda job: ExportJob.objects.filter(pk=job.pk).delete(),
                       lambda job: User.objects.get(pk=job.user_id).delete()):
            job = self.job()
            jobs.run(job.pk)
            job.refresh_from_db()
            with self.captureOnCommitCallbacks(execute=True):
                delete(job)
            self.assertFalse(export_storage().exists(job.file.name))

    def test_deleted_while_it_is_done(self):
        job = self.job()
        original = jobs._write

        def write(*args):
            original(*args)
            ExportJob.objects.all().delete()

        before = set(export_storage().listdir('')[1]) \
            if export_storage().exists('') else set()
        with mock.patch.object(jobs, '_write', write):
            self.assertFalse(jobs.run(job.pk))
        self.assertEqual(set(export_storage().listdir('')[1]), before)

    def test_files_of_no_job(self):
        name = export_storage().save('7-20200101000000', ContentFile(b'x'))
        self.assertEqual(jobs.delete_orphans(), 0)
        path = export_storage().path(name)
        os.utime(path, (0, 0))
        self.assertEqual(jobs.delete_orphans(), 1)
        self.assertFalse(os.path.exists(path))

    def test_one_nobody_takes(self):
        job = self.job()
        self.assertEqual(jobs.give_up_stale(), 0)
        ExportJob.objects.update(created_at=timezone.now() - timedelta(days=2))
        self.assertEqual(jobs.give_up_stale(), 1)
        job.refresh_from_db()
        self.assertEqual(job.state, ExportJob.FAILED)

    def test_it_cannot_be_finished(self):
        job = self.job()
        with mock.patch.object(jobs, '_finish', side_effect=RuntimeError), \
                self.assertLogs('djgentelella.export_jobs', 'ERROR'):
            self.assertFalse(jobs.run(job.pk))
        job.refresh_from_db()
        self.assertEqual((job.state, bool(job.file)), (ExportJob.FAILED, False))

    def test_the_source_says_whether_it_may_be_had(self):
        job = self.job()
        jobs.run(job.pk)
        with mock.patch.object(SeenSource, 'may_export', return_value=False):
            self.assertEqual(self.file(job).status_code, 403)
        with override_settings(GT_EXPORT_JOB_PREPARE=__name__ + '.broken'), \
                self.assertLogs('djgentelella.export_jobs', 'ERROR'):
            self.assertEqual(self.file(job).status_code, 403)
        job.refresh_from_db()
        os.remove(job.file.path)
        self.assertEqual(self.file(job).status_code, 404)

    def test_the_error_is_in_the_language_of_the_job(self):
        job = self.job()
        ExportJob.objects.filter(pk=job.pk).update(language='en')
        with translation.override('es'), mock.patch(
                'djgentelella.export_jobs.jobs.export', side_effect=RuntimeError), \
                self.assertLogs('djgentelella.export_jobs', 'ERROR'):
            self.assertEqual(self.failed(job), 'The export failed.')

    def test_the_files_are_not_public(self):
        with override_settings(GT_EXPORT_JOB_ROOT=None, MEDIA_ROOT='/srv/x/media'):
            self.assertEqual(export_storage().location, '/srv/x/gt_exports')
        with self.assertRaises(ValueError):
            export_storage().url('x')

    def test_reading_needs_the_permission_when_asked_too(self):
        self.user.user_permissions.remove(Permission.objects.get(
            codename='view_product'))
        self.assertEqual(self.ask().status_code, 403)


@skipUnless(connection.vendor == 'postgresql', 'needs row locks')
@override_settings(**SETTINGS)
class ExportJobRaceTests(ExportJobBase, TransactionTestCase):
    def test_two_at_once_do_not_pass_the_limit(self):
        self.make()
        answers = []
        barrier = threading.Barrier(2)

        def ask():
            client = self.client_class()
            client.force_login(self.user)
            barrier.wait()
            try:
                answers.append(client.get(
                    reverse('gtdatasource-export', args=[SOURCE]),
                    {'fmt': 'csv'}, headers={'host': 'one.example'}).status_code)
            finally:
                connection.close()

        with override_settings(GT_EXPORT_JOB_MAX_ACTIVE=1):
            threads = [threading.Thread(target=ask) for _index in range(2)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        self.assertEqual(sorted(answers), [202, 400])
