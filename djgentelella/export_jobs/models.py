import os
from pathlib import Path

from django.conf import settings
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ImproperlyConfigured
from django.core.files.storage import FileSystemStorage
from django.db import models, transaction
from django.db.models.signals import post_delete
from django.dispatch import receiver
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from djgentelella.settings import USER_MODEL_BASE


class ExportStorage(FileSystemStorage):
    """Where the files go, not under ``MEDIA_ROOT``: ``GT_EXPORT_JOB_ROOT``, by
    default ``gt_exports`` beside it. They have no URL."""

    @property
    def base_location(self):
        root = getattr(settings, 'GT_EXPORT_JOB_ROOT', None)
        if not root and settings.MEDIA_ROOT:
            root = Path(settings.MEDIA_ROOT).resolve().parent / 'gt_exports'
        if not root:
            raise ImproperlyConfigured('export_jobs needs GT_EXPORT_JOB_ROOT (or '
                                       'MEDIA_ROOT).')
        return str(root)

    @property
    def location(self):
        return os.path.abspath(self.base_location)

    def url(self, name):
        raise ValueError('An export has no public URL.')


def export_storage():
    """Where the files are kept. A function, so that no path is in a migration."""
    return ExportStorage()


class ExportJob(models.Model):
    """One export in the background, of whoever asked for it."""

    PENDING, RUNNING, DONE, FAILED = 'pending', 'running', 'done', 'failed'
    STATES = [(PENDING, _('Waiting')), (RUNNING, _('In progress')),
              (DONE, _('Ready')), (FAILED, _('Failed'))]
    ACTIVE = (PENDING, RUNNING)

    user = models.ForeignKey(USER_MODEL_BASE, on_delete=models.CASCADE,
                             related_name='gt_export_jobs', verbose_name=_('User'))
    site = models.ForeignKey('sites.Site', on_delete=models.CASCADE, null=True,
                             blank=True, related_name='+', verbose_name=_('Site'))
    #: The scope of the request (djgentelella.scoped), when it is a model's.
    scope_type = models.ForeignKey(ContentType, on_delete=models.CASCADE, null=True,
                                   blank=True, related_name='+')
    scope_id = models.CharField(max_length=255, blank=True)
    source = models.CharField(_('Data source'), max_length=255)
    label = models.CharField(_('What'), max_length=255, blank=True)
    params = models.JSONField(default=dict)
    fmt = models.CharField(_('Format'), max_length=60)
    #: What the request was, to build one like it.
    path = models.CharField(max_length=2000, blank=True)
    query = models.TextField(blank=True)
    #: The page of the exports as that request reached it, for the notice: a
    #: worker does not know the script prefix nor the urlconf.
    page = models.CharField(max_length=2000, blank=True)
    host = models.CharField(max_length=255, blank=True)
    language = models.CharField(max_length=20, blank=True)
    timezone = models.CharField(max_length=64, blank=True)
    state = models.CharField(_('State'), max_length=10, choices=STATES,
                             default=PENDING, db_index=True)
    size = models.PositiveBigIntegerField(_('Bytes written'), default=0)
    file = models.FileField(storage=export_storage, blank=True, max_length=255)
    filename = models.CharField(max_length=255, blank=True)
    content_type = models.CharField(max_length=255, blank=True)
    error = models.CharField(_('Error'), max_length=255, blank=True)
    created_at = models.DateTimeField(_('Asked'), auto_now_add=True)
    #: The last sign of life of one in progress.
    heartbeat_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(_('Finished'), null=True, blank=True)
    expires_at = models.DateTimeField(_('Expires'), null=True, blank=True,
                                      db_index=True)

    class Meta:
        ordering = ['-created_at', '-pk']
        verbose_name = _('Export')
        verbose_name_plural = _('Exports')

    def __str__(self):
        return '%s (%s)' % (self.label or self.source, self.fmt)

    @property
    def is_ready(self):
        return self.state == self.DONE and bool(self.file) and not self.is_expired

    @property
    def is_expired(self):
        return self.expires_at is not None and self.expires_at <= timezone.now()


@receiver(post_delete, sender=ExportJob)
def delete_file(sender, instance, **kwargs):
    """However the row goes (its user, its Site, the admin), its file does too."""
    if instance.file:
        storage, name = instance.file.storage, instance.file.name
        transaction.on_commit(lambda: storage.delete(name))
