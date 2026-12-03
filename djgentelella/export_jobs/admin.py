from django.contrib import admin

from djgentelella.export_jobs.models import ExportJob


@admin.register(ExportJob)
class ExportJobAdmin(admin.ModelAdmin):
    """To see them; not the files, which are of whoever asked."""

    list_display = ['pk', 'user', 'source', 'fmt', 'state', 'size', 'created_at']
    list_filter = ['state', 'site']
    fields = ['user', 'site', 'source', 'fmt', 'state', 'size', 'error', 'created_at',
              'finished_at', 'expires_at']
    readonly_fields = fields

    def has_add_permission(self, request):
        return False
