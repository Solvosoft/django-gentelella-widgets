"""The names that code generated for a project imports.

A tool that generates code writes it once: it is not generated again when
djgentelella is upgraded. So these names, the calls written to them, the
methods overridden and the templates named are public: they are only removed
after a minor release of notice (docs: public_api).

A call is checked by binding it (``inspect.signature().bind``), so a new
optional argument breaks nothing here, as it breaks nothing there.
"""

import dataclasses
import inspect
import re
from pathlib import Path

from django.contrib.staticfiles import finders
from django.template import TemplateDoesNotExist
from django.template.loader import get_template
from django.test import SimpleTestCase
from django.urls import get_resolver
from django.utils.module_loading import import_module, import_string

from djgentelella.async_notification.models import EmailTemplate
from djgentelella.forms.widgetmap import WIDGETS
from djgentelella.menu_widgets.palette import PalleteWidget
from djgentelella.models import Help, MenuItem

NAMES = [
    'async_notification.registry.register_context',
    'async_notification.sending.send_email_from_template',
    'authorization.evaluate_condition',
    'chartjs.DoughnutChart',
    'chartjs.HorizontalBarChart',
    'chartjs.LineChart',
    'chartjs.PieChart',
    'chartjs.VerticalBarChart',
    'cruds.base.CRUDMixin',
    'cruds.base.CRUDView',
    'datasources.export.available_formats',
    'designs.builds.ChartBuild',
    'designs.builds.FacetsBuild',
    'designs.builds.ObjectManagementBuild',
    'designs.builds.RowLink',
    'designs.builds.StatBuild',
    'designs.data_components.facets_page_context',
    'designs.data_components.table_page_context',
    'designs.exposure.request_site',
    'designs.factories.GTFiltersMixin',
    'designs.factories.chart_getter_for',
    'designs.factories.facets_viewset_for',
    'designs.factories.site_rows_by_field',
    'designs.flow_kanban.FlowKanbanBuild',
    'designs.flow_kanban.FlowKanbanViewSet',
    'designs.flow_kanban.kanban_page_context',
    'designs.grid.InteractiveGridBuild',
    'designs.grid.grid_page_context',
    'designs.grid.grid_viewset_for',
    'designs.openapi.openapi_parameters',
    'designs.pipeline.BranchBuild',
    'designs.pipeline.PipelineBuild',
    'designs.pipeline.PipelineFormMixin',
    'designs.pipeline.PipelinePageMixin',
    'designs.pipeline.PipelineViewSetMixin',
    'designs.pipeline.StepBuild',
    'designs.pipeline.get_process',
    'designs.pipeline.register_process',
    'designs.refresh.region_html_view_for',
    'designs.regions.CalendarBuild',
    'designs.regions.CalendarViewSet',
    'designs.regions.CardsBuild',
    'designs.regions.CardsViewSet',
    'designs.regions.MapBuild',
    'designs.regions.MapViewSet',
    'designs.regions.region_page_context',
    'designs.source_tables.SourceGridViewSet',
    'designs.source_tables.SourceTableViewSet',
    'designs.tree_timeline_metrics.MetricsBuild',
    'designs.tree_timeline_metrics.MetricsViewSet',
    'designs.tree_timeline_metrics.TimelineBuild',
    'designs.tree_timeline_metrics.TimelineViewSet',
    'designs.tree_timeline_metrics.TreeBuild',
    'designs.tree_timeline_metrics.TreeViewSet',
    'designs.views.render_choose_parent',
    'designs.wizard.when_holds',
    'fields.drfdatetime.DateRangeTextWidget',
    'fields.drfdatetime.DateTimeRangeTextWidget',
    'flows.ActionActivity',
    'flows.Assign',
    'flows.Flow',
    'flows.HumanTask',
    'flows.Join',
    'flows.Notify',
    'flows.Parallel',
    'flows.SendEmail',
    'flows.SetField',
    'flows.SetVariable',
    'flows.State',
    'flows.Switch',
    'flows.Transition',
    'flows.Wait',
    'flows.register_callable',
    'flows.register_flow',
    'forms.dynamic_server.DynamicActionsSerializerMixin',
    'forms.forms.GTForm',
    'groute.register_lookups',
    'locking.OptimisticLockMixin',
    'notification.create_notification',
    'objectexport.ExportMixin',
    'objectmanagement.AuthAllPermBaseObjectManagement',
    'objectmanagement.BaseInlineObjectManagement',
    'parents.ParentObjectMixin',
    'permission_management.AllPermissionByAction',
    'permission_management.get_actions_by_perms',
    'scoped.global_row_denied',
    'scoped.has_global_perm',
    'serializers.GTDateField',
    'serializers.GTDateTimeField',
    'serializers.selects.GTS2SerializerBase',
    'sites.get_current_site',
    'sites.site_pk',
    'sites.site_q',
    'views.select2autocomplete.BaseSelect2View',
    'widgets.core',
    'widgets.core.DateInput',
    'widgets.core.DateTimeInput',
    'widgets.core.EmailInput',
    'widgets.core.FloatInput',
    'widgets.core.NumberInput',
    'widgets.core.RadioHorizontalSelect',
    'widgets.core.Select',
    'widgets.core.TextInput',
    'widgets.core.Textarea',
    'widgets.extras.ComboboxInput',
    'widgets.extras.RangeInput',
    'widgets.extras.StarRatingInput',
    'widgets.extras.SwitchInput',
    'widgets.selects.AutocompleteSelect',
    'widgets.selects.AutocompleteSelectMultiple',
    'widgets.tinymce.EditorTinymce',
    'wizard.GTWizardView',
    'wizard.Step',
]

#: name: (positional arguments, keywords) it is called with.
CALLS = {
    'fields.lov.LOVChoiceField': (1, ['parents', 'coerce', 'site', 'keep_current']),
    'serializers.lov.LOVSerializerField': (1, ['parents', 'coerce', 'keep_current']),
    'widgets.lov.LOVSelect': (0, ['lov', 'parents', 'attrs']),
    'designs.builds.RowButton': (2, [
        'icon', 'kind', 'target', 'params', 'condition', 'confirm', 'perms']),
    'designs.row_buttons.row_buttons_context': (2, ['url', 'model']),
    'designs.data_components.stat_page_context': (2, []),
    'async_notification.registry.register_context': (0, ['code', 'models', 'subject']),
    'async_notification.sending.send_email_from_template': (3, ['user']),
    'authorization.evaluate_condition': (3, []),
    'designs.builds.ChartBuild': (2, [
        'aggregate', 'computed', 'datasource', 'facet_columns', 'facets',
        'facets_target',
        'group_by', 'page_hash', 'perms', 'title', 'value_field',
    ]),
    'designs.builds.FacetsBuild': (2, [
        'columns', 'datasource', 'inline', 'model', 'page_hash', 'perms', 'target',
        'title',
    ]),
    'designs.builds.StatBuild': (2, [
        'aggregate', 'columns', 'compare_field', 'computed', 'datasource', 'model',
        'page_hash', 'perms', 'title', 'value_field',
    ]),
    'designs.builds.ObjectManagementBuild': (2, [
        'break_by', 'column_conditions', 'computed', 'datasource', 'list_fields',
        'model', 'ordering', 'page_hash', 'parent_field', 'parent_model',
        'parent_perms', 'perms', 'row_links', 'search_fields', 'source_columns',
        'title',
    ]),
    'designs.builds.RowLink': (0, ['icon', 'title', 'url_name']),
    'designs.data_components.facets_page_context': (2, ['parent', 'target', 'url']),
    'designs.data_components.table_page_context': (3, []),
    'designs.exposure.request_site': (1, []),
    'designs.factories.chart_getter_for': (1, []),
    'designs.refresh.region_html_view_for': (1, ['perms']),
    'designs.factories.facets_viewset_for': (1, ['parent', 'target']),
    'designs.factories.site_rows_by_field': (3, []),
    'designs.flow_kanban.FlowKanbanBuild': (2, [
        'fields', 'flow', 'limit', 'model', 'ordering', 'page_hash', 'page_size',
        'select_related', 'states', 'title', 'title_field',
    ]),
    'designs.flow_kanban.kanban_page_context': (3, []),
    'designs.grid.InteractiveGridBuild': (2, [
        'actions', 'columns', 'datasource', 'edit_conditions', 'editable',
        'list_fields', 'model', 'optimistic_lock', 'ordering', 'page_hash',
        'page_size', 'perms', 'search_fields', 'source_columns', 'title',
    ]),
    'designs.grid.grid_page_context': (3, ['columns', 'form_class']),
    'designs.grid.grid_viewset_for': (1, []),
    'designs.openapi.openapi_parameters': (2, []),
    'designs.pipeline.BranchBuild': (1, ['condition', 'url', 'url_name']),
    'designs.pipeline.PipelineBuild': (1, ['branches', 'model', 'steps']),
    'designs.pipeline.StepBuild': (6, []),
    'designs.pipeline.get_process': (1, []),
    'designs.pipeline.register_process': (2, ['kind', 'label']),
    'designs.regions.CalendarBuild': (2, [
        'choices', 'color_field', 'color_rules', 'colors', 'datasource',
        'end_field', 'group', 'kinds', 'labels', 'limit', 'model', 'page_hash',
        'perms', 'row_links', 'start_field', 'subtitle_field', 'title',
        'title_field',
    ]),
    'designs.regions.CardsBuild': (2, [
        'break_by', 'choices', 'datasource', 'fields', 'group', 'image_field', 'kinds',
        'labels', 'model', 'ordering', 'page_hash', 'page_size', 'perms',
        'row_links', 'site_field', 'source_fields', 'subtitle_field', 'title',
        'title_field',
    ]),
    'designs.regions.MapBuild': (2, [
        'choices', 'cluster', 'datasource', 'fields', 'group', 'height', 'kinds',
        'labels', 'limit', 'model', 'page_hash', 'perms', 'point_field', 'title',
        'title_field',
    ]),
    'designs.regions.region_page_context': (3, []),
    'designs.tree_timeline_metrics.MetricsBuild': (2, [
        'datasource', 'date_field', 'group', 'kinds', 'labels', 'metrics', 'model',
        'page_hash', 'perms', 'source_fields', 'title',
    ]),
    'designs.tree_timeline_metrics.TimelineBuild': (2, [
        'choices', 'color_field', 'colors', 'datasource', 'group', 'kinds',
        'labels', 'model', 'page_hash', 'page_size', 'perms', 'start_field',
        'subtitle_field', 'title', 'title_field',
    ]),
    'designs.tree_timeline_metrics.TreeBuild': (2, [
        'datasource', 'group', 'icon_field', 'kinds', 'labels', 'limit', 'model',
        'page_hash', 'parent_field', 'perms', 'row_links', 'site_field',
        'source_fields', 'title', 'title_field',
    ]),
    'designs.views.render_choose_parent': (1, [
        'model', 'perms', 'queryset', 'title', 'url_for',
    ]),
    'designs.wizard.when_holds': (2, []),
    'fields.drfdatetime.DateRangeTextWidget': (0, ['attrs']),
    'flows.ActionActivity': (2, ['actions', 'next']),
    'flows.Assign': (0, ['group']),
    'flows.HumanTask': (2, [
        'due', 'groups', 'on_expire', 'outcomes', 'owners', 'priority', 'title',
    ]),
    'flows.Join': (2, ['next', 'wait_for']),
    'flows.Notify': (0, ['message', 'message_type', 'to']),
    'flows.Parallel': (2, ['branches']),
    'flows.SendEmail': (0, ['code', 'to']),
    'flows.SetField': (0, ['field', 'value']),
    'flows.SetVariable': (0, ['name', 'value']),
    'flows.State': (2, []),
    'flows.Switch': (2, ['cases', 'default']),
    'flows.Transition': (3, [
        'actions', 'condition', 'css_class', 'form', 'help_text', 'icon', 'label',
        'perms',
    ]),
    'flows.Wait': (2, ['next', 'signal']),
    'flows.register_flow': (1, []),
    'groute.register_lookups': (0, ['basename', 'prefix']),
    'notification.create_notification': (3, ['link']),
    'permission_management.get_actions_by_perms': (2, []),
    'serializers.GTDateField': (0, []),
    'serializers.selects.GTS2SerializerBase': (0, ['many']),
    'sites.get_current_site': (1, []),
    'sites.site_pk': (1, []),
    'sites.site_q': (1, ['field']),
    'widgets.extras.ComboboxInput': (0, ['choices']),
    'widgets.extras.RangeInput': (0, ['max_value', 'min_value', 'step', 'suffix']),
    'widgets.extras.StarRatingInput': (0, ['stars']),
    'widgets.extras.SwitchInput': (0, ['label']),
    'widgets.selects.AutocompleteSelect': (1, []),
    'widgets.selects.AutocompleteSelectMultiple': (1, []),
    'wizard.Step': (3, ['condition', 'description', 'pipeline']),
}

#: base classes, in the order written: methods overridden or called.
METHODS = {
    ('chartjs.LineChart',): [
        'get_datasets',
        'get_labels',
    ],
    ('chartjs.PieChart',): [
        'get_datasets',
        'get_labels',
    ],
    ('chartjs.VerticalBarChart',): [
        'get_datasets',
        'get_labels',
    ],
    ('designs.pipeline.PipelineFormMixin',
     'cruds.base.CRUDMixin'): [
        'get_pipeline',
    ],
    ('designs.pipeline.PipelinePageMixin',): [
        'get_context_data',
        'get_pipeline',
    ],
    ('designs.pipeline.PipelineViewSetMixin',
     'objectmanagement.AuthAllPermBaseObjectManagement'): [
        'get_pipeline',
    ],
    ('locking.OptimisticLockMixin',
     'objectmanagement.BaseInlineObjectManagement',
     'objectmanagement.AuthAllPermBaseObjectManagement'): [
        'get_parent_queryset',
    ],
    ('objectmanagement.AuthAllPermBaseObjectManagement',): [
        'perform_create',
        'perform_update',
    ],
    ('objectmanagement.BaseInlineObjectManagement',
     'objectmanagement.AuthAllPermBaseObjectManagement'): [
        'get_parent_object',
        'get_parent_queryset',
        'get_serializer',
        'get_serializer_context',
        'initial',
    ],
    ('wizard.GTWizardView',): [
        'done',
        'extra_values',
        'get_object',
        'get_pipeline',
        'get_steps',
        'get_success_url',
        'save_object',
    ],
}

FILES = [
    'gentelella/base.html',
    'gentelella/blocks/modal_template.html',
    'gentelella/blocks/modal_template_delete.html',
    'gentelella/blocks/modal_template_detail.html',
    'gentelella/css/flow_kanban.css',
    'gentelella/css/tree_timeline_metrics.css',
    'gentelella/js/designs/data_components.js',
    'gentelella/js/designs/flow_kanban.js',
    'gentelella/js/designs/interactive_grid.js',
    'gentelella/js/designs/regions.js',
    'gentelella/js/designs/tree_timeline_metrics.js',
    'gentelella/widgets/chartjs.html',
    'gtdesigns/components/calendar.html',
    'gtdesigns/components/cards.html',
    'gtdesigns/components/chart.html',
    'gtdesigns/components/facets.html',
    'gtdesigns/components/flow_kanban.html',
    'gtdesigns/components/interactive_grid.html',
    'gtdesigns/components/map.html',
    'gtdesigns/components/metrics.html',
    'gtdesigns/components/no_permission.html',
    'gtdesigns/components/object_management.html',
    'gtdesigns/components/timeline.html',
    'gtdesigns/components/tree.html',
    'gentelella/js/designs/refresh.js',
    'gtdesigns/components/stat.html',
]

#: model: fields written by the seed migrations of generated projects.
MODEL_FIELDS = {
    MenuItem: ['category', 'parent', 'title', 'url_name', 'reversed_kwargs',
               'reversed_args', 'icon', 'position', 'is_reversed', 'is_widget',
               'only_icon', 'permission', 'translations'],
    Help: ['id_view', 'question_name', 'help_title', 'help_text'],
    EmailTemplate: ['code', 'subject', 'message', 'context_code'],
}

#: javascript the generated pages call or configure.
JS = ['ObjectCRUD', 'gt_print_list_object', 'selectobjprint',
      'gtdesign_follow_facets', 'gtdesign_master_detail',
      'gtdesign_pipeline_events', 'list_url', 'destroy_url', 'detail_url',
      'detail_template_url',
      'get_values_for_update_url', 'datatable_element', 'modal_ids',
      'table_actions', 'object_actions', 'datatable_inits', 'addfilter',
      'add_filter', 'gt_form_modals', 'relation_render', 'delete_display',
      'gtdesign_redirect', 'data-gt-refresh', 'data-gt-refresh-rules']


def resolve(name):
    """The object at ``name``: a module, or something in one."""
    path = 'djgentelella.' + name
    try:
        return import_module(path)
    except ModuleNotFoundError:
        module, attribute = path.rsplit('.', 1)
        return getattr(import_module(module), attribute)


class GeneratedCodeNamesTests(SimpleTestCase):
    def test_names(self):
        for name in NAMES:
            with self.subTest(name):
                resolve(name)

    def test_calls(self):
        for name, (positional, keywords) in CALLS.items():
            with self.subTest(name):
                try:
                    inspect.signature(resolve(name)).bind(
                        *[None] * positional, **dict.fromkeys(keywords))
                except TypeError as error:
                    self.fail('%s: %s' % (name, error))

    def test_the_builds_are_dataclasses(self):
        for name in CALLS:
            if name.endswith('Build') or name.endswith('RowLink'):
                with self.subTest(name):
                    self.assertTrue(dataclasses.is_dataclass(resolve(name)))

    def test_methods(self):
        for bases, methods in METHODS.items():
            classes = [resolve(base) for base in bases]
            for method in methods:
                with self.subTest('%s.%s' % (bases[-1], method)):
                    self.assertTrue(any(hasattr(c, method) for c in classes))

    def test_the_bases_combine_in_that_order(self):
        for bases in METHODS:
            with self.subTest(bases[-1]):
                classes = tuple(resolve(base) for base in bases)
                if any(type(c) is not type for c in classes):
                    continue  # a metaclass of its own (a form, a flow)
                type('Generated', classes, {})

    def test_templates_and_static_files(self):
        for name in FILES:
            with self.subTest(name):
                if name.endswith('.html'):
                    try:
                        get_template(name)
                    except TemplateDoesNotExist as error:
                        self.fail('template %s' % error)
                else:
                    self.assertIsNotNone(finders.find(name), name)

    def test_the_blocks_of_the_base_template(self):
        source = Path(get_template('gentelella/base.html').origin.name).read_text()
        for block in ('title', 'content', 'extra_css', 'js'):
            self.assertRegex(source, r'{%% block %s\b' % block)

    def test_model_fields(self):
        for model, fields in MODEL_FIELDS.items():
            for field in fields:
                with self.subTest('%s.%s' % (model.__name__, field)):
                    model._meta.get_field(field)

    def test_urls_and_dotted_paths(self):
        for name in ('flow_inbox', 'flow_detail', 'flow_transition'):
            with self.subTest(name):
                self.assertTrue(get_resolver().reverse_dict.getlist(name))
        self.assertTrue(inspect.isclass(PalleteWidget))

    def test_the_widgets_of_the_model_fields(self):
        for name, path in WIDGETS.items():
            with self.subTest(name):
                self.assertTrue(callable(import_string(path)))

    def test_javascript(self):
        root = Path(__file__).parents[1]
        source = '\n'.join(
            path.read_text() for folder, pattern in (
                ('static/gentelella/js', '*.js'), ('templates', '*.html'))
            for path in (root / folder).rglob(pattern)
            if path.name != 'base.js' and not path.name.endswith('.min.js'))
        for name in JS:
            with self.subTest(name):
                self.assertTrue(re.search(r'(?<![\w-])%s(?![\w-])' % name, source))
