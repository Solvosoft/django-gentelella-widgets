from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class ExportJobsConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'djgentelella.export_jobs'
    label = 'gtexportjobs'
    verbose_name = _('Exports in the background')
