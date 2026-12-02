"""A flow drawn as SVG on the server: no JavaScript, no dependency.

States are laid out in columns by their distance from ``initial`` (breadth
first), and within a column ordered after the states that lead to them, to
cross fewer edges. A forward transition is a curve from the right of its
source to the left of its target; one between two states of a column is a
straight line; one that goes back curves under the boxes. The transitions of
a ``'*'`` source come from a single "any state" node instead of from every
state. Activities other than states are drawn by their type (a switch as a
diamond-cornered box, a wait or a task with a mark) and the routes they
take are dashed, like automatic transitions.

With the runtime of an instance (:meth:`Flow.runtime`), the activities under
way, already done and failed are coloured, the transitions the instance
already took are drawn thicker, and those the user may run now are marked:
that is the instance's diagram (:meth:`Flow.instance_diagram`). The SVG
carries a ``<title>`` and a ``<desc>`` that say it in words -- the current
state, the way taken and what can be done -- for a screen reader. The JSON it
is drawn from is :meth:`Flow.as_graph`, which a client-side library can use as
well.
"""

import uuid
from collections import deque

from django.utils.html import escape
from django.utils.safestring import mark_safe
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _lazy

from djgentelella.flows.appearance import VERTICAL, diagram_options

LINE = 14
#: The id of the node that stands for ``'*'``.
ANY = '*'

#: Every colour is a ``--gt-flow-*`` variable a project sets in its CSS (on
#: ``:root``, or on ``[data-flow="app.Flow"]`` for one flow), then Bootstrap's,
#: which follow the Site's theme. The same names are used by flows.css.
STYLE = """
.gt-flow-diagram{font-family:var(--gt-flow-font,inherit)}
.gt-flow-node rect{fill:var(--gt-flow-node,var(--bs-body-bg,#fff));
stroke:var(--gt-flow-line,var(--bs-secondary,#6c757d));stroke-width:1.5}
.gt-flow-node.initial rect{stroke-width:3}
.gt-flow-node.final rect{fill:var(--gt-flow-final-bg,var(--bs-secondary-bg,#e9ecef))}
.gt-flow-node.any rect{stroke-dasharray:2 3;fill:none}
.gt-flow-node.human_task rect{stroke:var(--gt-flow-task,var(--bs-primary,#0d6efd))}
.gt-flow-node.wait rect,.gt-flow-node.subflow rect{
stroke:var(--gt-flow-wait,#b07400)}
.gt-flow-node.switch rect,.gt-flow-node.parallel rect,.gt-flow-node.join rect{
fill:var(--gt-flow-gateway-bg,var(--bs-tertiary-bg,#f8f9fa));stroke-dasharray:8 3}
.gt-flow-node.completed rect{
fill:var(--gt-flow-done-bg,var(--bs-success-bg-subtle,#d1e7dd));
stroke:var(--gt-flow-done,var(--bs-success,#198754))}
.gt-flow-node.current rect,.gt-flow-node.active rect{
fill:var(--gt-flow-current-bg,var(--bs-primary-bg-subtle,#cfe2ff));
stroke:var(--gt-flow-current,var(--bs-primary,#0d6efd));stroke-width:3}
.gt-flow-node.error rect{
fill:var(--gt-flow-error-bg,var(--bs-danger-bg-subtle,#f8d7da));
stroke:var(--gt-flow-error,var(--bs-danger,#dc3545));stroke-width:3}
.gt-flow-node .gt-flow-type{font-size:10px;
fill:var(--gt-flow-muted,var(--bs-secondary,#6c757d))}
.gt-flow-node .gt-flow-icon{font-size:13px;line-height:1;text-align:center;
color:var(--gt-flow-muted,var(--bs-secondary,#6c757d))}
.gt-flow-node text,.gt-flow-edge text,.gt-flow-legend text{font-size:12px;
fill:var(--gt-flow-text,var(--bs-body-color,#212529))}
.gt-flow-node.current text,.gt-flow-node.active text{font-weight:bold}
.gt-flow-edge text{paint-order:stroke;
stroke:var(--gt-flow-background,var(--bs-body-bg,#fff));stroke-width:4px;
stroke-linejoin:round}
.gt-flow-edge path{fill:none;stroke:var(--gt-flow-line,var(--bs-secondary,#6c757d));
stroke-width:1.2}
.gt-flow-edge.auto path{stroke-dasharray:5 3}
.gt-flow-edge.timeout path{stroke:var(--gt-flow-error,var(--bs-danger,#dc3545))}
.gt-flow-edge.taken path{stroke:var(--gt-flow-done,var(--bs-success,#198754));
stroke-width:2.4}
.gt-flow-edge.available path{stroke:var(--gt-flow-available,var(--bs-primary,#0d6efd));
stroke-width:2.4;stroke-dasharray:7 3}
.gt-flow-edge.available text{font-weight:bold;
fill:var(--gt-flow-available,var(--bs-primary,#0d6efd))}
.gt-flow-arrow path{fill:var(--gt-flow-line,var(--bs-secondary,#6c757d));
fill:context-stroke}
.gt-flow-legend line{stroke:var(--gt-flow-line,var(--bs-secondary,#6c757d));
stroke-width:2}
.gt-flow-legend .auto{stroke-dasharray:5 3}
.gt-flow-legend .timeout{stroke:var(--gt-flow-error,var(--bs-danger,#dc3545))}
.gt-flow-legend .taken{stroke:var(--gt-flow-done,var(--bs-success,#198754))}
.gt-flow-legend .available{stroke:var(--gt-flow-available,var(--bs-primary,#0d6efd));
stroke-dasharray:7 3}
"""


def collapse_any(graph):
    """The graph with the edges a ``'*'`` source expands to replaced by one
    edge per transition, from an "any state" node."""
    edges, seen = [], set()
    for edge in graph['edges']:
        if not edge.get('any'):
            edges.append(edge)
        elif edge['name'] not in seen:
            seen.add(edge['name'])
            edges.append({**edge, 'source': ANY})
    nodes = list(graph['nodes'])
    if seen:
        nodes.append({'id': ANY, 'label': _('Any state'), 'initial': False,
                      'final': False, 'any': True})
    return {'nodes': nodes, 'edges': edges}


def layers(graph):
    """``{state: column}``: the breadth-first distance from the initial
    state; states it never reaches go in a column after the rest, and the
    "any state" node just before the first of its targets."""
    ids = [node['id'] for node in graph['nodes'] if node['id'] != ANY]
    initial = next((node['id'] for node in graph['nodes'] if node['initial']), ids[0])
    column = {initial: 0}
    queue = deque([initial])
    while queue:
        state = queue.popleft()
        for edge in graph['edges']:
            if edge['source'] == state and edge['target'] not in column:
                column[edge['target']] = column[state] + 1
                queue.append(edge['target'])
    last = max(column.values()) + 1
    found = {state: column.get(state, last) for state in ids}
    targets = [found[edge['target']] for edge in graph['edges']
               if edge['source'] == ANY]
    if targets:
        found[ANY] = max(min(targets) - 1, 0)
    return found


def rows(graph, column):
    """``{state: row}``: in each column, states ordered by the mean row of
    the states before them that lead there (the barycenter heuristic); the
    "any state" node goes last."""
    row = {}
    for index in range(max(column.values()) + 1):
        states = [node['id'] for node in graph['nodes']
                  if column[node['id']] == index]

        def weight(state, position):
            before = [row[edge['source']] for edge in graph['edges']
                      if edge['target'] == state and edge['source'] in row]
            if state == ANY:
                return (1, 0)
            return (0, sum(before) / len(before) if before else position)
        ordered = sorted(states, key=lambda state: weight(state, states.index(state)))
        row.update({state: position for position, state in enumerate(ordered)})
    return row


def edge_label(edge):
    """The text of an edge. The case of a switch is named by its condition,
    a dotted function: only its last part, in words."""
    text = edge['label']
    if edge.get('kind') == 'case':
        return _('otherwise') if text == 'default' else \
            text.rsplit('.', 1)[-1].replace('_', ' ')
    return text


def _edges(graph):
    """Edges merged by (source, target), with all their labels."""
    merged = {}
    for edge in graph['edges']:
        key = (edge['source'], edge['target'])
        if key in merged:
            merged[key]['labels'].append(edge_label(edge))
            merged[key]['auto'] &= edge['auto']
            merged[key]['timeout'] |= edge['timeout']
        else:
            merged[key] = {**edge, 'labels': [edge_label(edge)]}
    return merged.values()


def _curve(*points):
    return 'M%d,%d C%d,%d %d,%d %d,%d' % points


#: The mark drawn on the corner of each kind of activity.
TYPE_MARKS = {'switch': '\u25c7', 'wait': '\u23f1', 'parallel': '\u2016',
              'join': '\u2016', 'subflow': '\u21aa', 'human_task': '\u263a',
              'action': '\u2699'}


#: How the ``<title>`` of a node names its status.
STATUS_LABELS = {'active': _lazy('current'), 'completed': _lazy('done'),
                 'error': _lazy('failed')}

#: The kinds of :class:`~djgentelella.flows.models.FlowTransitionLog` rows
#: that move an instance from one activity to another.
MOVES = ('transition', 'auto', 'timeout', 'activity', 'signal', 'task')


def taken_edges(graph, taken):
    """``{(source, target)}`` of the edges of ``graph`` (after
    :func:`collapse_any`) that ``taken`` -- ``[source, target, name]``
    triples, :meth:`Flow.runtime`'s -- went along. A loop on one state only
    counts with its own transition name, so a claim or a change of variables
    (logged from a state to itself) does not light it up."""
    pairs, names = set(), set()
    for source, target, name in taken or ():
        names.add(name)
        if source != target:
            pairs.add((source, target))
        else:
            pairs.add((source, target, name))
    found = set()
    for edge in graph['edges']:
        key = (edge['source'], edge['target'])
        if edge['source'] == ANY:
            if edge['name'] in names:
                found.add(key)
        elif edge['source'] == edge['target']:
            if key + (edge['name'],) in pairs:
                found.add(key)
        elif key in pairs:
            found.add(key)
    return found


def available_edges(graph, available, active):
    """``{(source, target): [names]}`` of the edges of the transitions
    ``available`` (names) that leave the activities ``active``."""
    found = {}
    for edge in graph['edges']:
        if edge['name'] not in available:
            continue
        if edge['source'] == ANY or edge['source'] in active:
            found.setdefault((edge['source'], edge['target']), []).append(edge['name'])
    return found


def describe(graph, runtime=None, available=(), title=''):
    """``(title, description)``: the diagram in words, for its ``<title>``
    and ``<desc>``. The title names the flow and the current state; the
    description, the way the instance took and the transitions the user may
    run now."""
    labels = {node['id']: node['label'] for node in graph['nodes']}
    runtime = runtime or {}
    active = [labels.get(state, state) for state in runtime.get('active', ())]
    if active:
        heading = _('%(flow)s: current state %(state)s') % {
            'flow': title or _('Flow'), 'state': ', '.join(active)}
    else:
        heading = str(title or _('Flow'))
    sentences = []
    path = [labels.get(state, state) for state in runtime.get('path', ())]
    if len(path) > 1:
        sentences.append(_('Way taken: %s.') % ' \u2192 '.join(path))
    errors = [labels.get(state, state) for state in runtime.get('error', ())]
    if errors:
        sentences.append(_('Failed: %s.') % ', '.join(errors))
    if available:
        sentences.append(_('You can run: %s.') % ', '.join(available))
    elif runtime:
        sentences.append(_('You cannot run any transition now.'))
    return heading, ' '.join(sentences)


class Layout:
    """Where the nodes and the edges of a diagram go. Columns are the steps
    from the initial state; a vertical diagram draws them downwards."""

    def __init__(self, graph, options):
        self.vertical = options['direction'] == VERTICAL
        self.width, self.height = options['node_width'], options['node_height']
        self.column = layers(graph)
        self.row = rows(graph, self.column)
        along, across = options['column_gap'], options['row_gap']
        if self.vertical:
            # The gaps are measured along and across the flow: a node is wide.
            along, across = (max(options['row_gap'], self.height + 50),
                             max(options['column_gap'] * 3 // 4, self.width + 80))
        self.across = across
        margin = options['margin']
        # A loop on a node of the first row needs room over it.
        loops = any(edge['source'] == edge['target'] and not self.row[edge['source']]
                    for edge in graph['edges'])
        start = margin + (LINE * 2 if loops else 0)
        self.position = {}
        for state, column in self.column.items():
            x, y = margin + column * along, start + self.row[state] * across
            self.position[state] = (y, x) if self.vertical else (x, y)
        self.backs = {}
        self.right = max(x for x, _y in self.position.values()) + self.width
        self.bottom = max(y for _x, y in self.position.values()) + self.height
        self.left = self.top = 0
        self.margin = margin

    def reach(self, x, y):
        self.right, self.bottom = max(self.right, x), max(self.bottom, y)

    def between(self, source, target):
        """Whether a node sits between two of the same column."""
        low, high = sorted((self.row[source], self.row[target]))
        return any(low < self.row[state] < high for state, column
                   in self.column.items() if column == self.column[source])

    def flip(self, x, y):
        return (y, x) if self.vertical else (x, y)

    def edge(self, source, target):
        """``(path, label x, label y, anchor)`` of the edge."""
        # Worked out as a horizontal diagram; a vertical one swaps the axes.
        sx, sy = self.flip(*self.position[source])
        tx, ty = self.flip(*self.position[target])
        length, breadth = self.flip(self.width, self.height)
        anchor = 'middle'
        if source == target:
            rise = 35
            points = [(sx + length * .6, sy), (sx + length * .6, sy - rise),
                      (sx + length * .9, sy - rise), (sx + length * .9, sy)]
            label = (sx + length * .75, sy - 30)
        elif self.column[target] > self.column[source]:
            x1, y1 = sx + length, sy + breadth / 2
            x2, y2 = tx, ty + breadth / 2
            middle = (x1 + x2) / 2
            points = [(x1, y1), (middle, y1), (middle, y2), (x2, y2)]
            label = (middle, (y1 + y2) / 2 - (0 if self.vertical else 6))
        elif self.column[target] == self.column[source] and not self.between(
                source, target):
            x = sx + length / 2
            y1, y2 = (sy + breadth, ty) if ty > sy else (sy, ty + breadth)
            points = [(x, y1), (x, y2)]
            # (Flipped for a vertical diagram: over the middle of the line.)
            label = (x - 10 if self.vertical else x + 6,
                     (y1 + y2) / 2 + (0 if self.vertical else 4))
            if not self.vertical:
                anchor = 'start'
        else:
            # Back, or past a node of its column: under (beside) the boxes,
            # each one a little further out so their texts do not meet.
            x1, y1 = sx + length / 2, sy + breadth
            x2, y2 = tx + length / 2, ty + breadth
            level = (max(y1, y2), 'x')
            turn = self.backs.get(level, 0)
            self.backs[level] = turn + 1
            low = max(y1, y2) + self.across / 2 + turn * LINE * 1.4
            if x1 == x2:
                x1 += length * .3
                x2 += length * .3
                points = [(x1, y1), (x1 + length, low), (x2 + length, low), (x2, y2)]
                label = (x1 + length * .7, low - self.across / 4)
            else:
                below = [self.flip(*self.position[state])[1] + breadth
                         for state, column in self.column.items()
                         if column == self.column[source]
                         and self.row[state] > self.row[source]]
                if below:
                    # Out by the side, around the nodes under it.
                    low = max(low, max(below) + self.across * .7)
                    x1, y1 = sx + length, sy + breadth * .75
                    points = [(x1, y1), (x1 + length * 1.1, low + breadth),
                              (x2, low + breadth / 2), (x2, y2)]
                    self.reach(*self.flip(x1 + length * .45, 0))
                else:
                    points = [(x1, y1), (x1, low), (x2, low), (x2, y2)]
                label = ((x1 + x2) / 2, low - self.across / 8)
            self.reach(*self.flip(0, low))
        points = [self.flip(*point) for point in points]
        label = self.flip(*label)
        if len(points) == 2:
            path = 'M%d,%d L%d,%d' % (points[0] + points[1])
        else:
            path = _curve(*(value for point in points for value in point))
        return path, label[0], label[1], anchor


def legend(x, y, with_runtime):
    """``(svg, width)`` of the legend, in one line from ``(x, y)``."""
    items = [('', _('transition')), ('auto', _('automatic')),
             ('timeout', _('on a deadline'))]
    if with_runtime:
        items += [('taken', _('way taken')), ('available', _('you can run it'))]
    parts, at = [], x
    for name, text in items:
        parts.append('<line class="%s" x1="%d" y1="%d" x2="%d" y2="%d"/>'
                     '<text x="%d" y="%d">%s</text>' % (
                         name, at, y, at + 28, y, at + 34, y + 4, escape(text)))
        at += 34 + 7 * len(text) + 24
    return '<g class="gt-flow-legend">%s</g>' % ''.join(parts), at


def render_svg(graph, current=None, runtime=None, available=None, title='',
               available_labels=None, name='', options=None):
    """The SVG of ``graph``. ``current`` highlights one state; ``runtime``
    (``{'active': [...], 'completed': [...], 'error': [...]}``, and
    optionally ``'taken'`` and ``'path'``) the activities of an instance and
    the transitions it took; ``available`` -- transition names -- those the
    user may run now from its active activities. ``title`` (the flow) and
    ``available_labels`` go into the ``<title>``/``<desc>`` of the image.

    ``name`` (the flow's) is its ``data-flow``, to style one flow, and
    ``options`` those of :mod:`djgentelella.flows.appearance`."""
    options = diagram_options(options, name or 'options')
    graph = collapse_any(graph)
    taken = taken_edges(graph, (runtime or {}).get('taken'))
    offered = available_edges(graph, set(available or ()),
                              set((runtime or {}).get('active', ())))
    marks = {}
    for flag in ('completed', 'active', 'error'):  # the later wins
        for state in (runtime or {}).get(flag, ()):
            marks[state] = flag
    layout = Layout(graph, options)
    ident = 'gt-flow-%s' % uuid.uuid4().hex[:8]
    heading, description = describe(graph, runtime, available_labels or (), title)
    parts, labels = [], []
    for edge in _edges(graph):
        key = (edge['source'], edge['target'])
        flags = [flag for flag in ('auto', 'timeout') if edge[flag]]
        if key in taken:
            flags.append('taken')
        if key in offered:
            flags.append('available')
        classes = ' '.join(['gt-flow-edge'] + flags)
        data = (' data-transition="%s"' % escape(' '.join(offered[key]))
                if key in offered else '')
        lines = [escape(text) for text in edge['labels']]
        path, lx, ly, anchor = layout.edge(*key)
        parts.append('<g class="%s"%s><path d="%s" marker-end="url(#%s-arrow)"/>'
                     '</g>' % (classes, data, path, ident))
        # Labels after every path, so no line crosses over a text; one line
        # per transition, the block ending where a single label would sit.
        ly -= LINE * (len(lines) - 1)
        spans = ''.join(
            '<tspan x="%d" dy="%d">%s</tspan>' % (lx, LINE if index else 0, text)
            for index, text in enumerate(lines))
        labels.append('<g class="%s"><text x="%d" y="%d" text-anchor="%s">%s</text>'
                      '</g>' % (classes, lx, ly, anchor, spans))
    parts += labels
    for node in graph['nodes']:
        parts.append(_node(node, layout, marks.get(node['id']), node['id'] == current))
    width, height = layout.right + layout.margin, layout.bottom + layout.margin
    if options['legend']:
        text, end = legend(layout.margin, height, runtime is not None)
        parts.append(text)
        width, height = max(width, end), height + 24
    top = ''.join([
        '<svg xmlns="http://www.w3.org/2000/svg" class="gt-flow-diagram"',
        ' data-flow="%s"' % escape(name) if name else '',
        ' viewBox="0 0 %d %d" width="%d" style="--gt-flow-width:%dpx;'
        'max-width:100%%;height:auto" role="img" '
        'aria-labelledby="%s-title %s-desc">' % (
            width, height, width, width, ident, ident),
        '<title id="%s-title">%s</title><desc id="%s-desc">%s</desc>' % (
            ident, escape(heading), ident, escape(description)),
        '<defs><marker id="%s-arrow" class="gt-flow-arrow" viewBox="0 0 10 10" '
        'refX="10" refY="5" markerWidth="8" markerHeight="8" '
        'markerUnits="userSpaceOnUse" orient="auto">'
        '<path d="M0,0L10,5L0,10z"/></marker></defs>' % ident,
        '<style>%s</style>' % STYLE])
    return mark_safe(top + ''.join(parts) + '</svg>')


def _node(node, layout, mark, is_current):
    x, y = layout.position[node['id']]
    flags = [name for name in ('initial', 'final', 'any') if node.get(name)]
    kind = node.get('type', 'state')
    if kind != 'state':
        flags.append(kind)
    if is_current:
        flags.append('current')
    if mark:
        flags.append(mark)
    if node.get('css_class'):
        flags.append(escape(node['css_class']))
    classes = ' '.join(['gt-flow-node'] + flags)
    sign = TYPE_MARKS.get(kind)
    sign = ('<text class="gt-flow-type" x="%d" y="%d">%s</text>' % (
        x + 6, y + 12, sign) if sign else '')
    middle = x + layout.width / 2
    if node.get('icon'):
        sign += ('<foreignObject x="%d" y="%d" width="20" height="16">'
                 '<div xmlns="http://www.w3.org/1999/xhtml" class="gt-flow-icon">'
                 '<i class="%s" aria-hidden="true"></i></div></foreignObject>' % (
                     x + 8, y + layout.height / 2 - 7, escape(node['icon'])))
        middle += 10
    status = STATUS_LABELS.get(mark)
    tip = ('%s (%s)' % (node['label'], status)) if status else node['label']
    return ('<g class="%s" data-state="%s" data-type="%s"%s><title>%s</title>'
            '<rect x="%d" '
            'y="%d" width="%d" height="%d" rx="%d"/>%s<text x="%d" y="%d" '
            'text-anchor="middle">%s</text></g>' % (
                classes, escape(node['id']), escape(kind),
                ' data-status="%s"' % mark if mark else '', escape(tip),
                x, y, layout.width, layout.height, 2 if kind == 'switch' else 8, sign,
                middle, y + layout.height / 2 + 4, escape(node['label'])))
