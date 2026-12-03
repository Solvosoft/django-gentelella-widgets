"""Making and running the exports in the background."""

import logging
import re
import tempfile
from contextlib import contextmanager
from datetime import timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files import File
from django.db import transaction
from django.db.models import Q
from django.http import Http404, HttpResponseRedirect, JsonResponse, QueryDict
from django.urls import Resolver404, get_script_prefix, resolve, reverse
from django.utils import timezone, translation
from django.utils.module_loading import import_string
from django.utils.translation import gettext as _, gettext_noop

from djgentelella.datasources.base import get_datasource
from djgentelella.datasources.computed import ComputedDataSource
from djgentelella.datasources.export import export
from djgentelella.datasources.query import apply_params, parse_params
from djgentelella.export_jobs.models import ExportJob, export_storage
from djgentelella.notification import create_notification
from djgentelella.scoped import for_request, scope_of, using_scope
from djgentelella.sites import get_current_site, site_request

logger = logging.getLogger(__name__)

BLOCK = 64 * 1024


def option(name, default):
    """The setting ``GT_EXPORT_JOB_<name>``."""
    return getattr(settings, 'GT_EXPORT_JOB_' + name, default)


# -- asking --------------------------------------------------------------------------

def _registered(request, source):
    """Whether ``source`` is the one ``get_datasource`` gives for its name: what a
    job can find again."""
    if isinstance(source, ComputedDataSource):
        source = source.source
    try:
        return get_datasource(source.name, request) is source
    except LookupError:
        return False


def start(request, source, params, fmt):
    """Queue the export; ``None`` when it should be answered right away."""
    user = getattr(request, 'user', None)
    if user is None or not user.is_authenticated or not _registered(request, source):
        return None
    params = parse_params(params)
    rows = apply_params(source, request, params)
    minimum = option('MIN_ROWS', 5000)
    if not rows[minimum:minimum + 1].exists():
        return None
    raw = getattr(request, '_request', request)
    scope = scope_of(raw)
    stored = scope is not None and getattr(scope, '_meta', None) is not None \
        and scope.pk is not None
    if scope is not None and not stored:
        return None  # a scope that cannot be found again: at once, in it
    job = ExportJob(
        user=user, site=get_current_site(raw),
        scope_type=ContentType.objects.get_for_model(scope) if stored else None,
        scope_id=str(scope.pk) if stored else '', source=source.name,
        label=str(source.get_label())[:255], params=params, fmt=fmt,
        path=raw.path_info[:2000], query=raw.META.get('QUERY_STRING', ''),
        page=reverse('gt_export_jobs')[:2000],
        host=raw.META.get('HTTP_HOST', '')[:255],
        language=translation.get_language() or '',
        timezone=timezone.get_current_timezone_name())
    with transaction.atomic():
        # One at a time per user: two requests at once do not pass the limit.
        get_user_model()._default_manager.select_for_update().get(pk=user.pk)
        active = ExportJob.objects.filter(user=user).filter(
            Q(state=ExportJob.PENDING)
            | Q(state=ExportJob.RUNNING, heartbeat_at__gt=_stale_before())).count()
        limit = option('MAX_ACTIVE', 3)
        if active >= limit:
            raise ValidationError(_('You have %(limit)d exports in progress: wait for '
                                    'one to finish.') % {'limit': limit})
        job.save()
        transaction.on_commit(lambda: enqueue(job.pk))
    url = reverse('gt_export_job', args=[job.pk])
    if 'text/html' in raw.META.get('HTTP_ACCEPT', ''):
        response = HttpResponseRedirect(reverse('gt_export_jobs'))
        response.status_code = 303
        return response
    return JsonResponse({'job': job.pk, 'url': url,
                         'detail': _('The export was queued: you will be notified.')},
                        status=202)


def enqueue(pk):
    """Hand the job to Celery; without it, ``process_export_jobs`` does it."""
    if not getattr(settings, 'CELERY_BROKER_URL', None):
        return
    try:
        # Optional dependency: the `celery` extra.
        from djgentelella.export_jobs.tasks import (  # noqa: PLC0415 -- optional dependency
            run_export_job,
        )
        run_export_job.delay(pk)
    except Exception:
        # The queue is down: it stays waiting for the command.
        logger.exception('The export %s could not be queued', pk)


# -- doing ---------------------------------------------------------------------------

def _stale_before():
    return timezone.now() - timedelta(minutes=option('STALE_MINUTES', 30))


class _Failed(Exception):
    """The job cannot be done; the message is for whoever asked."""


def job_request(job):
    """A request like the one that asked for ``job``, of its user as it is now."""
    user = get_user_model()._default_manager.filter(pk=job.user_id).first()
    if user is None or not user.is_active:
        raise _Failed(_('The user is not active.'))
    request = site_request(job.site, user)
    request.path_info = job.path or '/'
    request.path = get_script_prefix().rstrip('/') + request.path_info
    request.META['QUERY_STRING'] = job.query
    request.GET = QueryDict(job.query)
    if job.host:
        request.META['HTTP_HOST'] = job.host
    try:
        request.resolver_match = resolve(request.path_info)
    except Resolver404:
        request.resolver_match = None
    # What the middlewares of the project would do (GT_EXPORT_JOB_PREPARE).
    prepare = option('PREPARE', None)
    if prepare:
        prepare = import_string(prepare) if isinstance(prepare, str) else prepare
        prepare(user, request)
    return request


def job_scope(job):
    """The scope of ``job``; it fails when it is not there any more."""
    if job.scope_type_id is None:
        return None
    model = job.scope_type.model_class()
    scope = model._base_manager.filter(pk=job.scope_id).first() \
        if model is not None else None
    if scope is None:
        raise _Failed(_('What it was exported in does not exist any more.'))
    return scope


@contextmanager
def in_context(job):
    """``(request, source)`` of ``job``, inside its context; ``PermissionDenied``
    when its user may not read the source now."""
    with for_job_locale(job):
        request, scope = job_request(job), job_scope(job)
        with for_request(request), using_scope(scope, request):
            try:
                source = get_datasource(job.source, request)
            except LookupError:
                raise _Failed(_('The data source does not exist any more.')) from None
            if not source.may_export(request):
                raise PermissionDenied
            yield request, source


@contextmanager
def for_job_locale(job):
    """The language and the time zone of whoever asked for the job."""
    try:
        zone = ZoneInfo(job.timezone) if job.timezone else None
    except (ZoneInfoNotFoundError, ValueError):
        zone = None
    with translation.override(job.language or None), timezone.override(zone):
        yield


def run(pk):
    """Do the job ``pk`` if nobody does. Whether it was done."""
    now = timezone.now()
    if not ExportJob.objects.filter(pk=pk, state=ExportJob.PENDING).update(
            state=ExportJob.RUNNING, heartbeat_at=now):
        return False
    job = ExportJob.objects.select_related('site', 'scope_type').get(pk=pk)
    try:
        with in_context(job) as (request, source):
            response = export(source, request, job.params, job.fmt,
                              max_rows=option('MAX_ROWS', None),
                              max_bytes=option('MAX_BYTES', None))
            _write(job, response)
    except _Failed as error:
        return _fail(job, str(error))
    except PermissionDenied:
        return _fail(job, gettext_noop('You may not export it.'))
    except ValidationError as error:
        return _fail(job, ' '.join(error.messages))
    except Exception:
        logger.exception('The export %s failed', pk)
        return _fail(job, gettext_noop('The export failed.'))
    try:
        kept = _finish(job)
    except Exception:
        logger.exception('The export %s could not be finished', pk)
        return _fail(job, gettext_noop('The export failed.'))
    if not kept:
        # Given up meanwhile (stale, deleted): the file is nobody's.
        job.file.delete(save=False)
        return False
    _tell(job, 'success', gettext_noop('Your export is ready: %s'), job)
    return True


def _finish(job):
    finished = timezone.now()
    return ExportJob.objects.filter(pk=job.pk, state=ExportJob.RUNNING).update(
        state=ExportJob.DONE, finished_at=finished, file=job.file.name,
        filename=job.filename, content_type=job.content_type, size=job.size,
        expires_at=finished + timedelta(days=option('DAYS', 7)))


def _write(job, response):
    if response.status_code != 200:
        raise _Failed(_('The export failed.'))
    chunks = response.streaming_content if getattr(response, 'streaming', False) \
        else [response.content[start:start + BLOCK] for start
              in range(0, len(response.content), BLOCK)]
    beat = timezone.now()
    with tempfile.NamedTemporaryFile() as target:
        for chunk in chunks:
            chunk = chunk.encode() if isinstance(chunk, str) else chunk
            target.write(chunk)
            job.size += len(chunk)
            if timezone.now() - beat > timedelta(seconds=5):
                beat = timezone.now()
                if not ExportJob.objects.filter(
                        pk=job.pk, state=ExportJob.RUNNING).update(
                            heartbeat_at=beat, size=job.size):
                    raise _Failed(_('The export was cancelled.'))
        target.flush()
        disposition = response.get('Content-Disposition', '')
        name = disposition.partition('filename="')[2].rstrip('"') or 'export'
        job.filename = name[-200:]
        job.content_type = response.get('Content-Type', '')[:255]
        target.seek(0)
        job.file.save('%d-%s' % (job.pk, job.created_at.strftime('%Y%m%d%H%M%S')),
                      File(target), save=False)


def _fail(job, message, state=ExportJob.RUNNING):
    with for_job_locale(job):
        message = _(message)
    if ExportJob.objects.filter(pk=job.pk, state=state).update(
            state=ExportJob.FAILED, error=message[:255],
            finished_at=timezone.now(),
            expires_at=timezone.now() + timedelta(days=option('DAYS', 7))):
        _tell(job, 'danger', gettext_noop('Your export failed: %s'), message)
    if job.file:
        job.file.delete(save=False)
    return False


def _tell(job, kind, message, about):
    try:
        with for_job_locale(job):
            create_notification(_(message) % about, job.user, kind,
                                link=job.page or reverse('gt_export_jobs'))
    except Exception:
        logger.exception('The notice of the export %s failed', job.pk)


def give_up_stale():
    """The jobs in progress without a sign of life fail; how many."""
    found = 0
    for job in ExportJob.objects.filter(state=ExportJob.RUNNING).filter(
            Q(heartbeat_at__lt=_stale_before()) | Q(heartbeat_at__isnull=True)):
        _fail(job, gettext_noop('It stopped without finishing.'))
        found += 1
    # Nobody took them: the message was lost, or nothing runs the command.
    day = timezone.now() - timedelta(hours=option('PENDING_HOURS', 24))
    for job in ExportJob.objects.filter(state=ExportJob.PENDING, created_at__lt=day):
        _fail(job, gettext_noop('Nobody took it.'), state=ExportJob.PENDING)
        found += 1
    return found


def run_pending(limit=None):
    """The jobs waiting, the oldest first; how many were done."""
    done = 0
    for pk in list(ExportJob.objects.filter(state=ExportJob.PENDING).order_by(
            'pk').values_list('pk', flat=True)[:limit]):
        done += bool(run(pk))
    return done


def delete_expired():
    """The jobs past their time, with their files; how many."""
    found = 0
    for job in ExportJob.objects.filter(expires_at__lte=timezone.now()):
        job.delete()  # with its file (signals)
        found += 1
    return found


#: The name ``_write`` gives, and the suffix of a storage that had it already.
JOB_FILE = re.compile(r'^\d+-\d{14}(_\w+)?$')


def delete_orphans():
    """The files of jobs that no job names, older than a day; how many. Any other
    file of the directory is left."""
    storage, found = export_storage(), 0
    if not storage.exists(''):
        return 0
    old = timezone.now() - timedelta(days=1)
    for name in storage.listdir('')[1]:
        if JOB_FILE.match(name) and storage.get_modified_time(name) < old and \
                not ExportJob.objects.filter(file=name).exists():
            storage.delete(name)
            found += 1
    return found


def may_download(job):
    """Whether its user may still read what ``job`` exported, in its context."""
    try:
        with in_context(job):
            return True
    except (_Failed, PermissionDenied, Http404):
        return False
    except Exception:
        # The hook of the project, a source that fails: it is not given.
        logger.exception('Whether the export %s may be given is not known', job.pk)
        return False
