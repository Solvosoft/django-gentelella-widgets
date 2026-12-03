from django.core.management.base import BaseCommand

from djgentelella.export_jobs import jobs


class Command(BaseCommand):
    help = 'Delete the exports past their time, with their files.'

    def handle(self, *args, **options):
        self.stdout.write('%d deleted' % jobs.delete_expired())
        jobs.delete_orphans()
