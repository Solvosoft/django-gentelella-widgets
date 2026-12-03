"""The look of a flow and what a project may change of it
(djgentelella.flows.appearance)."""

import re

from django.contrib.auth.models import Group, User
from django.core.exceptions import ImproperlyConfigured
from django.template import Context, Engine, Template
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from demoapp.models import Country, SupportTicket
from djgentelella.flows import Flow, State, Transition, get_flow
from djgentelella.flows.appearance import (
    DIAGRAM_DEFAULTS,
    diagram_options,
    template_names,
)
from djgentelella.flows.definitions import build_flow
from djgentelella.flows.diagram import render_svg

__all__ = ['FlowAppearanceOptionsTests', 'FlowAppearanceDiagramTests',
           'FlowAppearancePagesTests']


def make_flow(**attributes):
    values = {'name': 'tests.look', 'model': Country, 'initial': 'a',
              'states': [State('a', 'One', icon='fa fa-star', css_class='mine'),
                         ('b', 'Two'), ('c', 'Three')],
              'transitions': [Transition('go', 'a', 'b'), Transition('end', 'b', 'c'),
                              Transition('back', 'c', 'a')]}
    values.update(attributes)
    return Flow(**values)


def document(**state):
    return {'schema_version': 2, 'name': 'tests.look_json',
            'model': 'demoapp.Country', 'initial': 'a',
            'states': [{'id': 'a', **state}, {'id': 'b'}],
            'transitions': [{'name': 'go', 'source': 'a', 'target': 'b'}]}


class FlowAppearanceOptionsTests(SimpleTestCase):
    def test_a_class_that_is_not_one_is_refused(self):
        for text in ('x"><script>', "a' onload=x", 'a;b', 'a{b}', '<i>'):
            with self.assertRaises(ImproperlyConfigured, msg=text):
                State('a', icon=text)
            with self.assertRaises(ImproperlyConfigured, msg=text):
                State('a', css_class=text)
            with self.assertRaises(ImproperlyConfigured, msg=text):
                build_flow(document(css_class=text))

    def test_a_json_flow_takes_them_and_an_old_one_does_not_change(self):
        flow = build_flow(document(icon='fa fa-star', css_class='mine'))
        self.assertEqual(flow.state_badge('a')['icon'], 'fa fa-star')
        self.assertEqual(flow.state_badge('a')['css_class'], 'mine')
        old = build_flow(document())
        self.assertEqual(old.state_badge('a')['icon'], '')
        self.assertEqual(set(old.as_graph()['nodes'][0]),
                         {'id', 'label', 'type', 'initial', 'final'})

    def test_the_options_of_the_diagram(self):
        self.assertEqual(diagram_options(), DIAGRAM_DEFAULTS)
        self.assertEqual(diagram_options({'node_width': 200})['node_width'], 200)
        for wrong in ({'nope': 1}, {'direction': 'up'}, {'node_width': 'x'},
                      {'node_width': 1}, {'legend': 1}, {'row_gap': True}):
            with self.assertRaises(ImproperlyConfigured, msg=wrong):
                make_flow(diagram_options=wrong)

    def test_the_templates_of_a_flow(self):
        self.assertEqual(template_names(make_flow(), 'detail.html'), [
            'gentelella/flows/tests.look/detail.html',
            'gentelella/flows/detail.html'])
        for name in ('../x', 'a/b', 'tasks', '.x', 'a..b'):
            self.assertEqual(template_names(make_flow(name=name), 'detail.html'),
                             ['gentelella/flows/detail.html'])


class FlowAppearanceDiagramTests(SimpleTestCase):
    def test_two_diagrams_do_not_share_ids(self):
        graph = make_flow().as_graph()
        ids = re.findall(r' id="([^"]+)"', render_svg(graph) + render_svg(graph))
        self.assertEqual(len(ids), len(set(ids)))

    def test_every_colour_is_a_variable(self):
        svg = render_svg(make_flow().as_graph())
        body = svg.replace(svg[svg.index('<style>'):svg.index('</style>')], '')
        self.assertIsNone(re.search(r'#[0-9a-f]{6}\b', body))
        self.assertIn('--gt-flow-current', svg)

    def test_the_icon_and_the_classes_of_a_state(self):
        svg = render_svg(make_flow().as_graph(), name='tests.look')
        self.assertIn('class="gt-flow-node initial mine" data-state="a"', svg)
        self.assertIn('<i class="fa fa-star" aria-hidden="true"></i>', svg)
        self.assertIn('data-flow="tests.look"', svg)

    def test_a_graph_from_elsewhere_is_escaped(self):
        graph = make_flow().as_graph()
        graph['nodes'][0].update(icon='"><script>', css_class='"><script>',
                                 label='<b>')
        self.assertNotIn('<script>', render_svg(graph, name='"><script>'))

    def test_a_vertical_diagram_grows_downwards(self):
        def size(**options):
            box = re.search(r'viewBox="0 0 (\d+) (\d+)"', render_svg(
                make_flow().as_graph(), options=options)).groups()
            return int(box[0]), int(box[1])
        self.assertGreater(size()[0], size()[1])
        self.assertGreater(size(direction='vertical')[1], size()[1])
        self.assertLess(size(direction='vertical')[0], size()[0])

    def test_the_legend_is_off_by_default(self):
        graph = make_flow().as_graph()
        self.assertNotIn('<g class="gt-flow-legend"', render_svg(graph))
        self.assertIn('<g class="gt-flow-legend"',
                      render_svg(graph, options={'legend': True}))

    def test_the_title_and_description_stay(self):
        svg = render_svg(make_flow().as_graph(), title='Look')
        self.assertRegex(svg, r'<title id="[^"]+-title">Look</title><desc id=')
        self.assertIn('role="img"', svg)


@override_settings(LANGUAGE_CODE='en')
class FlowAppearancePagesTests(TestCase):
    def setUp(self):
        self.user = User.objects.create(username='x', is_superuser=True)
        self.client.force_login(self.user)
        Group.objects.create(name='Support')
        self.ticket = SupportTicket.objects.create(subject='s', reporter=self.user)
        self.flow = get_flow('demoapp.TicketFlow')
        self.flow.start(self.ticket, self.user)

    def test_the_pages_show_the_badge_of_the_state(self):
        for url in (reverse('flow_detail', args=[self.flow.name, self.ticket.pk]),
                    reverse('flow_demo_list', args=['tickets'])):
            self.assertContains(self.client.get(url), 'fa fa-inbox')

    def test_the_hooks_of_the_pages_stay(self):
        page = self.client.get(
            reverse('flow_detail', args=[self.flow.name, self.ticket.pk]))
        for text in ('gt-flow-instance-status', 'gt-flow-control',
                     'gt-flow-diagram-wrapper', 'data-flow="demoapp.TicketFlow"',
                     'gentelella/css/flows.css?v='):
            self.assertContains(page, text)
        for name in ('flow_header', 'flow_actions', 'flow_diagram', 'flow_tasks',
                     'flow_assignment', 'flow_history', 'flow_footer'):
            with open(Engine.get_default().get_template(
                    'gentelella/flows/detail.html').origin.name) as source:
                self.assertIn('{%% block %s %%}' % name, source.read())

    def test_the_demo_index_has_no_repeated_ids(self):
        html = self.client.get(reverse('flow_demo_index')).content.decode()
        ids = re.findall(r' id="(gt-flow-[^"]+)"', html)
        self.assertTrue(ids)
        self.assertEqual(len(ids), len(set(ids)))

    def test_the_template_of_one_flow_wins(self):
        loaders = [('django.template.loaders.locmem.Loader', {
            'gentelella/flows/demoapp.TicketFlow/status.html': 'own {{ badge.label }}',
            'gentelella/flows/status.html': 'common'})]
        engine = Engine(loaders=loaders, libraries={
            'gtflows': 'djgentelella.flows.templatetags.gtflows'})
        request = RequestFactory().get('/')
        request.user = self.user
        source = '{% load gtflows %}{% flow_status object name %}'
        for name, expected in (('demoapp.TicketFlow', 'own In the queue'),
                               ('demoapp.CountryApprovalFlow', 'common')):
            obj = self.ticket if 'Ticket' in name else Country.objects.create(name='c')
            self.assertEqual(Template(source, engine=engine).render(Context({
                'object': obj, 'name': name, 'request': request})), expected)
