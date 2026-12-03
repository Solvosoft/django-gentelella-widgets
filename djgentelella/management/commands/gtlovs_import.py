"""``gtlovs_import file [--site ID] [--replace] [--dry-run]``."""

from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from djgentelella.jsonutils import loads
from djgentelella.lov_store import import_lovs, validate_lovs


class Command(BaseCommand):
    help = 'Read lists of values from a JSON file, all or none.'

    def add_arguments(self, parser):
        parser.add_argument('file')
        parser.add_argument('--site', type=int, help='The id of the Site (the '
                            'global scope by default).')
        parser.add_argument('--replace', action='store_true',
                            help='Delete the lists that are not in the file.')
        parser.add_argument('--dry-run', action='store_true',
                            help='Only check the file.')

    def handle(self, *args, **options):
        try:
            data = loads(Path(options['file']).read_text(encoding='utf-8'))
        except (OSError, ValueError) as error:
            raise CommandError('%s: %s' % (options['file'], error)) from error
        try:
            if options['dry_run']:
                summary, errors = None, validate_lovs(data, options['site'])
            else:
                summary, errors = import_lovs(data, options['site'],
                                              replace=options['replace'])
        except ValueError as error:  # no such Site
            raise CommandError(str(error)) from error
        if errors:
            raise CommandError('\n'.join(str(error) for error in errors))
        if summary is None:
            self.stdout.write('The file is valid.')
        else:
            self.stdout.write('%(created)d created, %(updated)d updated, '
                              '%(deleted)d deleted' % summary)
