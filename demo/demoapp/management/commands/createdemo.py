from datetime import timedelta
from pathlib import Path
from random import randint

from django.conf import settings
from django.core.files import File
from django.core.management import BaseCommand, call_command
from django.templatetags.static import static
from django.utils.timezone import now

from demoapp import demo_menu, models
from demoapp.flowdemos.seed import seed as seed_flow_demos
from demoapp.models import SelectImage
from djgentelella.models import LOVTranslation, MenuItem
from djgentelella.utils import set_settings


class Command(BaseCommand):
    help = 'Load demo site structure'

    def create_menu(self):
        demo_menu.load(demo_menu.sidebar(), 'sidebar')
        demo_menu.load(demo_menu.sidebar_footer(), 'sidebarfooter')
        demo_menu.load(demo_menu.notification_bell(), 'main')

    def create_countries(self):
        models.Country.objects.all().delete()
        data = [
            models.Country(name='Costa Rica', code='cr'),
            models.Country(name='Panamá', code='pa'),
            models.Country(name='Nicaragua', code='ni'),
            models.Country(name='El Salvador', code='sv'),
            models.Country(name='Guatemala', code='gt'),
            models.Country(name='Hondura', code='hn'),
            models.Country(name='Belize', code='bz'),
        ]
        models.Country.objects.bulk_create(data)

    def create_img_flags(self):
        """Give the image-select demo a row that uses the flag autocomplete."""
        countries = list(models.Country.objects.exclude(code=''))
        if not countries:
            return
        img = models.Img.objects.first()
        if img is None:
            img = models.Img.objects.create()
        img.country = countries[0]
        img.save()
        img.countries.set(countries[:3])

    def create_warehouse(self):
        """The warehouse the positions grid page draws.

        The shape is deliberately ragged -- 2, 4, 3 and 4 cells -- because a
        regression that assumes a rectangle is invisible on a square grid and
        obvious on this one. One cell is left empty and one holds three boxes,
        so both edges of the cell renderer are on screen.
        """
        models.Warehouse.objects.all().delete()
        warehouse = models.Warehouse.objects.create(
            name='Bodega central', shape=[2, 4, 3, 4]
        )
        boxes = [
            ('BOX-001', 'Tornillos', 120, 0, 0),
            ('BOX-002', 'Tuercas', 80, 0, 1),
            ('BOX-003', 'Arandelas', 240, 1, 0),
            ('BOX-004', 'Brocas', 30, 1, 2),
            ('BOX-005', 'Cinta', 12, 1, 3),
            ('BOX-006', 'Guantes', 45, 2, 1),
            # Three in one cell: the cell renderer has to stack them.
            ('BOX-007', 'Cascos', 10, 3, 0),
            ('BOX-008', 'Gafas', 22, 3, 0),
            ('BOX-009', 'Mascarillas', 60, 3, 0),
        ]
        for order, (code, content, quantity, row, col) in enumerate(boxes):
            models.WarehouseBox.objects.create(
                warehouse=warehouse, code=code, content=content,
                quantity=quantity, row=row, col=col, order=order,
            )

    def create_places(self):
        """Points for the two map pages.

        Without these both pages render an empty map: /maps/dashboard draws
        whatever PlacesMapView returns, and that view reads this table. The
        seven Costa Rican cities are what makes the dashboard worth opening --
        enough points in one country to see the clustering group them and the
        heatmap light up -- and the other capitals give the layer switcher and
        the country filter something to switch between.

        Coordinates carry six decimals because that is the precision
        MapPointInput writes; a value edited on /maps/ and one loaded here then
        look the same.
        """
        models.Place.objects.all().delete()
        cities = [
            # Costa Rica, the country the dashboard opens on.
            ('Oficina San Jose', 'Costa Rica', 'San Jose', '9.928100,-84.090700'),
            ('Oficina Alajuela', 'Costa Rica', 'Alajuela', '10.016200,-84.211600'),
            ('Oficina Cartago', 'Costa Rica', 'Cartago', '9.864400,-83.919400'),
            ('Oficina Heredia', 'Costa Rica', 'Heredia', '9.998100,-84.119700'),
            ('Oficina Liberia', 'Costa Rica', 'Liberia', '10.633900,-85.437700'),
            ('Oficina Puntarenas', 'Costa Rica', 'Puntarenas',
             '9.976300,-84.838400'),
            ('Oficina Limon', 'Costa Rica', 'Limon', '9.990700,-83.035900'),
            # One per neighbouring country, so the layer switcher has layers.
            ('Sede Guatemala', 'Guatemala', 'Ciudad de Guatemala',
             '14.634900,-90.506900'),
            ('Sede Panama', 'Panamá', 'Ciudad de Panamá', '8.982400,-79.519900'),
            ('Sede Managua', 'Nicaragua', 'Managua', '12.114900,-86.236200'),
            ('Sede San Salvador', 'El Salvador', 'San Salvador',
             '13.692900,-89.218200'),
            ('Sede Tegucigalpa', 'Hondura', 'Tegucigalpa', '14.072300,-87.192100'),
        ]
        models.Place.objects.bulk_create([
            models.Place(name=name, country=country, city=city, location=location)
            for name, country, city, location in cities
        ])

    def create_person(self):
        models.Person.objects.all().delete()
        for x in range(10):
            models.Person.objects.create(
                name='Person ' + str(x),
                num_children=randint(1, 10),
                country=models.Country.objects.all().order_by('?').first(),
                # Spread over ten years, so the data source demo's date facet
                # has more than one bucket.
                born_date=now() - timedelta(days=randint(0, 3650)),
                last_time=now(),
            )

    def create_communities(self):
        models.Community.objects.all().delete()
        for x in range(10):
            models.Community.objects.create(name='Community ' + str(x))

    def abcde(self):
        models.A.objects.all().delete()
        al, bl, cl, dl, el = [], [], [], [], []
        bid = cid = did = eid = 0

        for a in range(1, 11):
            al.append(models.A(display='A ' + str(a), id=a))
            for b in range(1, 11):
                bid += 1
                bl.append(models.B(display='B %d a(%d)' % (b, a), id=bid, a_id=a))
                for c in range(1, 6):
                    cid += 1
                    cl.append(
                        models.C(
                            display='C %d b(%d) a(%d)' % (c, b, a), id=cid, b_id=bid
                        )
                    )
                    for d in range(1, 5):
                        did += 1
                        dl.append(
                            models.D(
                                display='D %d c(%d) b(%d) a(%d)' % (d, c, b, a),
                                id=did,
                                c_id=cid,
                            )
                        )
                        for e in range(1, 4):
                            eid += 1
                            el.append(
                                models.E(
                                    display='E %d d(%d) c(%d) b(%d) a(%d)'
                                    % (e, d, c, b, a),
                                    id=eid,
                                    d_id=did,
                                )
                            )
        models.A.objects.bulk_create(al)
        models.B.objects.bulk_create(bl)
        models.C.objects.bulk_create(cl)
        models.D.objects.bulk_create(dl)
        models.E.objects.bulk_create(el)

    def create_images_demo(self):
        workdir = Path(settings.BASE_DIR) / '../djgentelella/static/gentelella/images/'
        workdir = workdir.glob('*.png')
        for f in workdir:
            if not SelectImage.objects.filter(name=f.name.replace('.png', '')).exists():
                SelectImage.objects.create(
                    name=f.name.replace('.png', ''),
                    img=File(open(f, 'rb'), name=f.name),
                )

    def create_calendar_events(self):
        models.Event.objects.all().delete()
        calendar, _created = models.Calendar.objects.get_or_create(title='Demo')
        events = [
            ('Reunión de equipo', timedelta(days=0, hours=9), '#4e73df',
             'Revisión semanal de avances con todo el equipo.'),
            ('Entrega de proyecto', timedelta(days=3, hours=14), '#e74c3c',
             'Fecha límite para entregar el módulo de reportes.'),
            ('Capacitación', timedelta(days=7, hours=10), '#2ecc71',
             'Taller interno sobre los nuevos widgets del demo.'),
        ]
        for title, offset, color, description in events:
            models.Event.objects.create(
                calendar=calendar, title=title, start=now() + offset,
                color=color, description=description)

    def create_settings(self):
        # GentelellaSettings values go through mark_safe as-is, so the URL
        # has to be resolved here -- storing the {% static %} tag itself
        # would render literally, not the image.
        set_settings(
            'site_logo',
            f'<img src="{static("images/logo.png")}" alt="logo" height="40">',
        )

    def create_meetups(self):
        """The rows of /designs/meetups/: cards, calendar and map over the
        ``demoapp.meetups`` data source, around today and in Costa Rica."""
        models.Meetup.objects.all().delete()
        start = now().replace(hour=18, minute=0, second=0, microsecond=0)
        meetups = [
            ('Django by the volcano', 'talk', 'Cartago', 0, '9.864400,-83.919400'),
            ('Leaflet workshop', 'workshop', 'San Jose', 2, '9.928100,-84.090700'),
            ('Coffee and code', 'social', 'Heredia', 5, '9.998100,-84.119700'),
            ('Async email in practice', 'talk', 'Alajuela', 9, '10.016200,-84.211600'),
            ('Beach sprint', 'workshop', 'Puntarenas', 16, '9.976300,-84.838400'),
            ('Caribbean meetup', 'social', 'Limon', 33, '9.990700,-83.035900'),
            ('Last month recap', 'talk', 'Liberia', -27, '10.633900,-85.437700'),
        ]
        for title, kind, city, days, point in meetups:
            begin = start + timedelta(days=days)
            models.Meetup.objects.create(
                title=title, kind=kind, city=city, starts_at=begin,
                ends_at=begin + timedelta(hours=2 if kind != 'workshop' else 26),
                location=point)

    def create_departments(self):
        """The organization chart of /designs/insights/ (``tree`` over the
        ``demoapp.departments`` data source)."""
        models.Department.objects.all().delete()
        chart = [
            ('Board', None, 'fa fa-institution', 'Ana'),
            ('Operations', 'Board', 'fa fa-cogs', 'Beto'),
            ('Logistics', 'Operations', 'fa fa-truck', ''),
            ('Warehouse', 'Logistics', 'fa fa-cubes', ''),
            ('Purchasing', 'Operations', 'fa fa-shopping-cart', ''),
            ('Technology', 'Board', 'fa fa-laptop', 'Carla'),
            ('Development', 'Technology', 'fa fa-code', ''),
            ('Support', 'Technology', 'fa fa-life-ring', ''),
            ('Finance', 'Board', 'fa fa-money', ''),
        ]
        made = {}
        for name, parent, icon, head in chart:
            made[name] = models.Department.objects.create(
                name=name, parent=made.get(parent), icon=icon, head=head)

    def create_shop_items(self):
        """What the order page of the pipeline demo sells
        (/designs/shop-orders/)."""
        for name, price, stock in (('Notebook', '3.50', 20), ('Pen', '1.25', 50),
                                   ('Backpack', '28.00', 3)):
            models.ShopItem.objects.update_or_create(
                name=name, defaults={'price': price, 'stock': stock})

    def create_design_demos(self):
        """The catalogue the design demos show, and the designs, published.

        ``category_products`` goes first: ``dashboard`` links its rows to it.
        """
        food, _created = models.ProductCategory.objects.get_or_create(
            name='Food', defaults={'description': 'Things to eat'})
        tools, _created = models.ProductCategory.objects.get_or_create(
            name='Tools', defaults={'description': 'Things to make things'})
        red, _created = models.ProductTag.objects.get_or_create(name='red')
        blue, _created = models.ProductTag.objects.get_or_create(name='blue')
        today = now().date()
        catalogue = [
            ('Apple', '2.00', 'active', food), ('Bread', '4.50', 'active', food),
            ('Cheese', '9.00', 'draft', food), ('Hammer', '30.00', 'active', tools),
            ('Saw', '25.00', 'retired', tools), ('Drill', '80.00', 'active', tools)]
        for index, (name, price, status, category) in enumerate(catalogue):
            product, created = models.Product.objects.get_or_create(
                name=name, defaults={'price': price, 'status': status,
                                     'category': category,
                                     'available_since': today - timedelta(
                                         days=index * 40)})
            if created:
                product.tags.add(red if index % 2 else blue)
        self.create_meetups()
        self.create_departments()
        self.create_shop_items()
        designs = Path(models.__file__).resolve().parent / 'gtdesign'
        for name in ('welcome', 'category_products', 'product_admin',
                     'sales_dashboard', 'product_grid', 'ticket_kanban',
                     'meetups', 'insights', 'employee_wizard', 'employee_edit',
                     'shop_order_done', 'shop_orders', 'translated'):
            call_command('gtdesigns_publish', str(designs / ('%s.json' % name)))
        # Metadata translations (W34): a LOV written in Spanish, with its
        # English translation.
        LOVTranslation.objects.update_or_create(
            lov='demo_countries', value='pa', language='en',
            defaults={'label': 'Panama'})

    def handle(self, *args, **options):

        MenuItem.objects.all().delete()

        self.create_menu()
        self.create_settings()
        self.create_countries()
        self.create_img_flags()
        self.create_places()
        self.create_warehouse()
        self.create_person()
        self.create_calendar_events()
        self.create_communities()
        self.abcde()
        seed_flow_demos()
        self.create_images_demo()
        self.create_design_demos()
        call_command('create_notification_demo', '--clear')
