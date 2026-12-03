"""The menus of the demo, as data.

``createdemo`` loads the sidebar, its footer and the notification bell; ``demomenu``
adds ``top()``. A sidebar root is a section heading, so it needs no icon.
"""
from django.db.models import Max
from django.urls import reverse

from demoapp.flowdemos.views import DEMOS as FLOW_DEMOS
from djgentelella.models import MenuItem


def item(title, url_name='#', icon='', children=(), **fields):
    """An entry: a URL name, or ``#`` for a group that only holds children."""
    fields.setdefault('is_reversed', not fields.get('is_widget')
                      and url_name[:1] not in '#/')
    return dict(fields, title=title, url_name=url_name, icon=icon,
                children=children)


def section(title, *children):
    return item(title, '/', children=children)


def design(title, path, icon, **fields):
    return item(title, 'gt-design-page', icon, reversed_args=path, **fields)


def load(entries, category, parent=None):
    """Create ``entries`` in order, after the siblings already there."""
    last = MenuItem.objects.filter(
        category=category, parent=parent, site=None
    ).aggregate(last=Max('position'))['last']
    start = 0 if last is None else last + 1
    for position, entry in enumerate(entries, start):
        fields = dict(entry)
        children = fields.pop('children')
        created = MenuItem.objects.create(
            parent=parent, category=category, position=position, **fields)
        load(children, category, created)


def sidebar():
    return [
        section(
            'General',
            item('Home', 'home', 'fa fa-home'),
            item('Dashboard', 'dashboard', 'fa fa-tachometer'),
            item('Charts', 'chartjs_view', 'fa fa-line-chart'),
            item('Calendar', 'calendar_view', 'fa fa-calendar'),
            item('Blog', icon='fa fa-quote-left', children=[
                item('Blog entries', 'blog:entrylist', 'fa fa-list'),
                item('Create entry', 'blog:entrycreate',
                     'fa fa-pencil-square-o'),
            ]),
        ),
        section(
            'Forms',
            item('All form widgets', 'formwidgets', 'fa fa-star'),
            item('Quantity, dependent select, files', 'morewidgets',
                 'fa fa-balance-scale'),
            item('Inputs', icon='fa fa-tasks', children=[
                item('Knob', 'knobwidgets', 'fa fa-adjust'),
                item('Input mask', 'input-mask-list', 'fa fa-ellipsis-h'),
                item('Date range', 'date-range-list', 'fa fa-calendar'),
                item('Yes / No', 'yes-no-input-add', 'fa fa-toggle-on'),
                item('Tagging', 'input_tagging-list', 'fa fa-tags'),
                item('Grid slider', 'grid-slider-list', 'fa fa-sliders'),
            ]),
            item('Selects', icon='fa fa-caret-square-o-down', children=[
                item('Autocomplete', 'pgroup-list', 'fa fa-search'),
                item('Autocomplete related', 'abcde-list', 'fa fa-sitemap'),
                item('Select with image', 'imgselect-list', 'fa fa-camera'),
                item('Select in modal', 'bt_modal_display',
                     'fa fa-mouse-pointer'),
                item('Filtered select multiple', 'filteredselect',
                     'fa fa-exchange'),
            ]),
            item('Editors and voice', icon='fa fa-text-width', children=[
                item('TinyMCE editor', 'tinymce-list', 'fa fa-text-width'),
                item('Voice dictation', 'voice-demo', 'fa fa-microphone'),
            ]),
            item('Files', icon='fa fa-file-o', children=[
                item('Chunked upload', 'chunkeduploaditem-list',
                     'fa fa-upload'),
                item('PDF viewer', 'pdfviewer-list', 'fa fa-file-pdf-o'),
                item('Media recorder', 'mediaupload_view', 'fa fa-play'),
            ]),
            item('Formsets', icon='fa fa-server', children=[
                item('Formset', 'add_formset', 'fa fa-plus-square'),
                item('Model formset', 'add_model_formset', 'fa fa-list-alt'),
            ]),
            item('Dynamic actions', icon='fa fa-bolt', children=[
                item('In a form', 'dynamic_actions_form', 'fa fa-wpforms'),
                item('In a formset', 'dynamic_actions_formset',
                     'fa fa-server'),
                item('In a CRUD', 'dynamic_actions_crud', 'fa fa-table'),
            ]),
            item('Digital signature', icon='fa fa-certificate', children=[
                item('Sign a document', 'digitalsignature-list',
                     'fa fa-pencil'),
                item('Sign in a formset', 'digital_signature_formset',
                     'fa fa-server'),
            ]),
        ),
        section(
            'Data',
            item('Datatables', 'datatable_view', 'fa fa-table'),
            item('Data sources', 'datasource_view', 'fa fa-filter'),
            item('Object management', 'object_management_index',
                 'fa fa-cubes'),
            item('CRUD views', icon='fa fa-database', children=[
                item('Countries', 'demoapp_country_list', 'fa fa-globe'),
                item('People', 'demoapp_person_list', 'fa fa-users'),
                item('Menu items', 'djgentelella_menuitem_list',
                     'fa fa-bars'),
            ]),
            item('Card list', 'cardlist_view', 'fa fa-list-alt'),
            item('Positions grid', 'positionsgrid_view', 'fa fa-th'),
            item('Trash', 'trash', 'fa fa-trash',
                 condition={'perm': 'djgentelella.view_trash'}),
            item('History', 'history', 'fa fa-history',
                 condition={'perm': 'admin.view_logentry'}),
        ),
        section(
            'Maps and stories',
            # MapPointInput is a form field, but both Leaflet widgets are
            # easier to find together.
            item('Maps', icon='fa fa-map-marker', children=[
                item('Pick a point', 'map-point', 'fa fa-map-marker'),
                item('Map dashboard', 'map-dashboard', 'fa fa-globe'),
            ]),
            item('Stories', icon='fa fa-book', children=[
                item('Gigapixel StoryMap', 'gigapixel_view',
                     'fa fa-picture-o'),
                item('Map based StoryMap', 'mapbased_view', 'fa fa-map'),
                item('StoryLine', 'storyline_view', 'fa fa-area-chart'),
                item('Timeline', 'timeline_view', 'fa fa-clock-o'),
            ]),
        ),
        section(
            'Notifications',
            item('In the site', icon='fa fa-bell', children=[
                item('Create notification', '/create/notification',
                     'fa fa-plus-square-o'),
                item('Create with email', '/create/notification?email=1',
                     'fa fa-envelope-o'),
                item('Push notifications', 'gt_push_preferences',
                     'fa fa-mobile'),
            ]),
            item('Email', icon='fa fa-envelope', children=[
                item('Email notifications',
                     'async_notification:email_notification',
                     'fa fa-envelope-o'),
                item('Email templates', 'async_notification:email_template',
                     'fa fa-file-text-o'),
            ]),
            item('Newsletters', icon='fa fa-newspaper-o', children=[
                item('Newsletters', 'async_notification:newsletter',
                     'fa fa-newspaper-o'),
                item('Templates', 'async_notification:newsletter_template',
                     'fa fa-columns'),
                item('Tasks', 'async_notification:newsletter_task',
                     'fa fa-clock-o'),
            ]),
        ),
        section(
            'Flows',
            item('All the flow demos', 'flow_demo_index', 'fa fa-sitemap'),
            item('Task inbox', 'task_inbox', 'fa fa-inbox'),
            item('Flow demos', icon='fa fa-random', children=[
                item(str(demo.title), 'flow_demo_list', demo.icon,
                     reversed_args=demo.slug)
                for demo in FLOW_DEMOS
            ]),
        ),
        section(
            'Designs',
            item('Catalogue', icon='fa fa-cubes', children=[
                design('Products', 'products', 'fa fa-cubes'),
                design('Catalogue dashboard', 'dashboard',
                       'fa fa-dashboard'),
                design('Product prices (grid)', 'product-grid', 'fa fa-th'),
                # Metadata translations (W34): its key names it in the
                # exported translations.
                design('Catálogo traducido', 'translated', 'fa fa-language',
                       key='designs-translated',
                       translations={'en': 'Translated catalogue'}),
            ]),
            item('Boards and views', icon='fa fa-columns', children=[
                design('Help desk board', 'tickets-board', 'fa fa-columns'),
                design('Meetups (cards, calendar, map)', 'meetups',
                       'fa fa-map-marker'),
                design('Insights (tree, timeline, metrics)', 'insights',
                       'fa fa-sitemap'),
            ]),
            item('Wizards and pipelines', icon='fa fa-magic', children=[
                design('Hire an employee (wizard)', 'employees/new',
                       'fa fa-list-ol'),
                item('Hire an employee (wizard in code)', 'employee_wizard',
                     'fa fa-code'),
                design('Orders (page pipeline)', 'shop-orders',
                       'fa fa-shopping-cart'),
            ]),
        ),
    ]


def sidebar_footer():
    return [
        item('Logout', '/accounts/logout/', 'fa fa-power-off',
             only_icon=True),
        item('Settings signature', 'signature_config', 'fa fa-cog',
             only_icon=True),
        item('', 'djgentelella.menu_widgets.palette.PalleteWidget',
             'fa fa-envelope-o', is_widget=True, only_icon=True,
             reversed_args=reverse('help')),
    ]


def notification_bell():
    return [
        item('top_navigation',
             'djgentelella.notification.widgets.NotificationMenu',
             'fa fa-envelope', is_widget=True,
             reversed_args=reverse('notifications')),
    ]


def top():
    return [
        # Icon reference pages: each entry wears an icon of its own set.
        item('Icons', 'fontawesome_icons', 'fa fa-star', [
            item('Font Awesome', 'fontawesome_icons', 'fa fa-flag-o'),
            item('Friconix', 'friconix_icons', 'fa fa-diamond'),
            item('Material Design', 'mdi_icons', 'fa fa-square-o'),
            item('Country flags', 'flag_icons', 'fa fa-globe'),
        ]),
        item('Theme and feedback', 'gt_theme_roller', 'fa fa-paint-brush', [
            item('Theme', 'gt_theme_roller', 'fa fa-paint-brush'),
            item('Feedback', 'gt_feedback_inbox', 'fa fa-comments'),
            item('Translations', 'gt_translations', 'fa fa-language',
                 translations={'es': 'Traducciones'}),
        ]),
        # Bootstrap 5 has no submenus: the top menu draws its nested levels
        # itself, so the demo keeps one branch deep enough to see them.
        item('Nested menu', '/', 'fa fa-sitemap', [
            item('Level 1', '/', 'fa fa-angle-right', [
                item('Level 2', '/', 'fa fa-angle-right', [
                    item('Level 3', '/', 'fa fa-angle-right', [
                        item('Level 4 A', '/', 'fa fa-angle-right'),
                        item('Level 4 B', '/', 'fa fa-angle-right'),
                    ]),
                    item('Level 3, no children', '/', 'fa fa-angle-right'),
                ]),
            ]),
            item('Level 1, no children', '/', 'fa fa-angle-right'),
        ]),
        item('Language', 'demoapp.menu_widgets.LanguageMenu', None,
             is_widget=True),
    ]
