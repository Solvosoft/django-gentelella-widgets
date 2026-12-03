from django.core.management.base import BaseCommand

from djgentelella.export_jobs import jobs


class Command(BaseCommand):
    help = 'Do the exports waiting, and give up those that stopped.'

    def add_arguments(self, parser):
        parser.add_argument('--limit', type=int, help='At most this many.')

    def handle(self, *args, **options):
        stale = jobs.give_up_stale()
        done = jobs.run_pending(options['limit'])
        self.stdout.write('%d done, %d given up' % (done, stale))
