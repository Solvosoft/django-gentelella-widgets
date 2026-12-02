"""How a flow looks, and what a project may change of it.

* The icon and the CSS classes of an activity (:func:`clean_classes`).
* The templates of one flow (:func:`template_names`): those under
  ``gentelella/flows/<flow name>/`` before the common ones.
* The options of its diagram (:func:`diagram_options`).

The colours are CSS variables (``--gt-flow-*``, ``static/gentelella/css/
flows.css``), see ``docs/source/flows.rst`` ("Appearance").
"""

import re

from django.core.exceptions import ImproperlyConfigured
from django.utils.translation import gettext as _

#: Class names and nothing else: a JSON flow is data.
CLASSES = re.compile(r'^[A-Za-z0-9_-]+( [A-Za-z0-9_-]+)*\Z')
#: A flow name that may be a folder: no slash, and no dot at either end.
FOLDER = re.compile(r'^[A-Za-z0-9_-]+(\.[A-Za-z0-9_-]+)*\Z')
#: The folders of ``gentelella/flows/`` that are not a flow.
RESERVED_FOLDERS = ('tasks',)

HORIZONTAL, VERTICAL = 'horizontal', 'vertical'
#: The options of a diagram. Sizes are in SVG units (pixels at full size).
DIAGRAM_DEFAULTS = {
    'direction': HORIZONTAL,
    'node_width': 150, 'node_height': 40,
    #: From the start of one column (row) to the start of the next.
    'column_gap': 270, 'row_gap': 90,
    'margin': 30,
    #: The meaning of the lines and colours, under the diagram.
    'legend': False,
}
SIZES = {'node_width': (40, 600), 'node_height': (20, 300),
         'column_gap': (60, 1000), 'row_gap': (40, 600), 'margin': (0, 200)}


def clean_classes(text, where):
    """``text`` if it is a list of CSS class names (or empty)."""
    text = ' '.join(str(text or '').split())
    if text and not CLASSES.match(text):
        raise ImproperlyConfigured(
            _('%(where)s: %(text)r is not a list of CSS class names') % {
                'where': where, 'text': text})
    return text


def diagram_options(options=None, where='diagram_options'):
    """:data:`DIAGRAM_DEFAULTS` with ``options`` applied; ImproperlyConfigured
    for an option that does not exist or a value out of range."""
    result = dict(DIAGRAM_DEFAULTS)
    for name, value in (options or {}).items():
        valid = name in result
        if name == 'direction':
            valid = value in (HORIZONTAL, VERTICAL)
        elif name == 'legend':
            valid = isinstance(value, bool)
        elif name in SIZES:
            low, high = SIZES[name]
            valid = isinstance(value, int) and not isinstance(value, bool) \
                and low <= value <= high
        if not valid:
            raise ImproperlyConfigured(
                _('%(where)s: %(name)s = %(value)r is not valid') % {
                    'where': where, 'name': name, 'value': value})
        result[name] = value
    return result


def template_names(flow, name):
    """The templates of the page ``name`` (``'detail.html'``) of ``flow``:
    its own (``gentelella/flows/<flow name>/detail.html``), then the common
    one."""
    names = ['gentelella/flows/' + name]
    folder = str(getattr(flow, 'name', '') or '')
    if FOLDER.match(folder) and folder.lower() not in RESERVED_FOLDERS:
        names.insert(0, 'gentelella/flows/%s/%s' % (folder, name))
    return names
