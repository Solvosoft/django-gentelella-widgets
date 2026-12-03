"""Exports of the data sources in the background (an optional app)::

    INSTALLED_APPS = [..., 'djgentelella.datasources', 'djgentelella.export_jobs']
    GT_DATASOURCE_EXPORT_HANDLER = 'djgentelella.export_jobs.handler'

An export of more than ``GT_EXPORT_JOB_MIN_ROWS`` (5000) rows becomes an
:class:`~djgentelella.export_jobs.models.ExportJob`, done by Celery (with
``CELERY_BROKER_URL``) or by ``manage.py process_export_jobs``: as whoever asked for
it, read again, in the Site and the scope (:mod:`djgentelella.scoped`) of the request,
with the permissions of that moment. Only a source that ``get_datasource(name,
request)`` gives: another one -- the rows of a viewset -- is exported at once.

Without the setting, the app does nothing: its URLs are a 404.
"""

from django.conf import settings

HANDLER = 'djgentelella.export_jobs.handler'


def enabled():
    """Whether the exports of the data sources go through the background jobs."""
    value = getattr(settings, 'GT_DATASOURCE_EXPORT_HANDLER', None)
    return value == HANDLER or value is handler


def handler(request, source, params, fmt):
    """``GT_DATASOURCE_EXPORT_HANDLER``: the job of a large export, or ``None`` to
    do it at once."""
    # It imports the models.
    from djgentelella.export_jobs.jobs import start  # noqa: PLC0415 -- app registry
    return start(request, source, params, fmt)
