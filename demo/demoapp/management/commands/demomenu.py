from django.contrib.sites.models import Site
from django.core.management import BaseCommand

from demoapp import demo_menu
from djgentelella.models import MenuItem
from djgentelella.utils import set_settings


class Command(BaseCommand):
    help = 'Load demo site structure'

    def add_arguments(self, parser):
        parser.add_argument(
            '--with-site', action='store_true',
            help='Also create a second Site with menu items and settings of '
                 'its own (docs/source/sites.rst).')
        parser.add_argument(
            '--site-domain', default='127.0.0.1',
            help='Domain of that second Site; browse the demo with this host '
                 'to see it. Default: 127.0.0.1 (localhost stays global).')

    def handle(self, *args, **options):
        self.create_global_menu()
        if options['with_site']:
            self.create_site_menu(options['site_domain'])

    def create_site_menu(self, domain):
        """A second Site: one item of its own, one override, one setting."""
        site, _created = Site.objects.get_or_create(
            domain=domain, defaults={'name': 'Demo site 2'})
        MenuItem.objects.filter(site=site).delete()
        MenuItem.objects.create(
            title='Site 2 home',
            url_name='home',
            category='main',
            is_reversed=True,
            icon='fa fa-building',
            position=2,
            site=site,
        )
        # Same url_name and category as the global "Icons": on this Site it
        # replaces that item, children included.
        icons = MenuItem.objects.create(
            title='Icons (site 2)',
            url_name='fontawesome_icons',
            category='main',
            is_reversed=True,
            icon='fa fa-star-o',
            position=1,
            site=site,
        )
        MenuItem.objects.create(
            parent=icons,
            title='Font Awesome',
            url_name='fontawesome_icons',
            category='main',
            is_reversed=True,
            icon='fa fa-flag-o',
            site=site,
        )
        set_settings('sidebar_title', 'Demo site 2', site=site)
        self.stdout.write('Site %s: menu and settings created' % site.domain)

    def create_global_menu(self):
        # Run again, it replaces its own items.
        entries = demo_menu.top()
        MenuItem.objects.filter(
            category='main', parent=None, site=None,
            title__in=[entry['title'] for entry in entries]).delete()
        demo_menu.load(entries, 'main')
