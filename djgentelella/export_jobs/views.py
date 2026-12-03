"""The exports of the user: a list, the state of one and its file."""

from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_POST

from djgentelella.export_jobs import enabled, jobs
from djgentelella.export_jobs.models import ExportJob


def only_enabled(view):
    """Decorate a view: 404 while the jobs are off, then a login."""
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not enabled():
            raise Http404()
        return login_required(view)(request, *args, **kwargs)
    return wrapped


def own(request):
    """The jobs of the user of the request."""
    return ExportJob.objects.filter(user=request.user)


@only_enabled
@require_GET
def job_list(request):
    """The last hundred jobs of the user."""
    return render(request, 'gentelella/export_jobs/list.html',
                  {'jobs': own(request)[:100]})


@only_enabled
@require_GET
def job_state(request, pk):
    """The state of a job, as JSON."""
    job = get_object_or_404(own(request), pk=pk)
    return JsonResponse({
        'id': job.pk, 'state': job.state, 'state_label': job.get_state_display(),
        'size': job.size, 'error': job.error, 'ready': job.is_ready})


@only_enabled
@require_GET
def job_file(request, pk):
    """The file of a job, if the user may still download it."""
    job = get_object_or_404(own(request), pk=pk)
    if not job.is_ready:
        raise Http404()
    if not jobs.may_download(job):
        raise PermissionDenied
    try:
        content = job.file.open('rb')
    except OSError:
        raise Http404() from None
    response = FileResponse(content, as_attachment=True,
                            filename=job.filename,
                            content_type=job.content_type or None)
    response['Cache-Control'] = 'no-store, private'
    response['X-Content-Type-Options'] = 'nosniff'
    return response


@only_enabled
@require_POST
def job_delete(request, pk):
    """Delete a job and its file."""
    with transaction.atomic():
        # Locked: one that finishes meanwhile finds no row, and drops its file.
        get_object_or_404(own(request).select_for_update(), pk=pk).delete()
    return redirect('gt_export_jobs')
