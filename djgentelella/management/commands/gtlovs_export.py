"""``gtlovs_export [--site ID] [name ...]``: the lists of values as JSON."""

import json

from django.core.management.base import BaseCommand

from djgentelella.lov_store import export_lovs


class Command(BaseCommand):
    help = 'Write the lists of values of a Site (the global ones by default) as JSON.'

    def add_arguments(self, parser):
        parser.add_argument('names', nargs='*')
        parser.add_argument('--site', type=int, help='The id of the Site.')

    def handle(self, *args, **options):
        data = export_lovs(options['site'], options['names'] or None)
        self.stdout.write(json.dumps(data, indent=2, ensure_ascii=False))
