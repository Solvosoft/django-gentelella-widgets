"""``computed`` and ``break`` of a node of a design: the computed columns and
the control breaks of its rows (:mod:`djgentelella.datasources.computed`,
:mod:`djgentelella.datasources.breaks`).

The document defines them and a request cannot: it only names the columns. A
computed column that uses one the request does not see -- hidden by
``column_conditions``, or not exposed to it -- is hidden too, and a break (or
one of its aggregates) over it is left out.
"""

from django.core.exceptions import ValidationError
from django.utils.translation import gettext as _

from djgentelella.datasources.base import project_model_of
from djgentelella.datasources.computed import (
    MAX_COMPUTED,
    OPS,
    TYPES,
    compile_columns,
    expression_columns,
    with_computed,
)
from djgentelella.datasources.query import FUNCTIONS, MAX_BREAKS, PERIODS, check_break

COMPUTED_SCHEMA = {
    'type': 'array', 'maxItems': MAX_COMPUTED, 'x-widget': 'computed-columns',
    'title': 'Computed columns',
    'items': {
        'type': 'object', 'required': ['name', 'type', 'expr'],
        'additionalProperties': False,
        'properties': {
            'name': {'type': 'string', 'pattern': '^[a-z][a-z0-9_]{0,39}$'},
            'label': {'type': 'string'},
            'type': {'enum': list(TYPES)},
            'expr': {'type': 'object', 'x-widget': 'expression',
                     'x-operators': list(OPS)},
        },
    },
}
BREAK_SCHEMA = {
    'type': 'array', 'maxItems': MAX_BREAKS, 'x-widget': 'control-break',
    'title': 'Rows in groups, with their subtotals',
    'items': {
        'type': 'object', 'required': ['column'], 'additionalProperties': False,
        'properties': {
            'column': {'type': 'string', 'minLength': 1},
            'period': {'enum': list(PERIODS)},
            'aggregates': {'type': 'array', 'maxItems': 10, 'items': {
                'type': 'object', 'required': ['fn'], 'additionalProperties': False,
                'properties': {'column': {'type': 'string'},
                               'fn': {'enum': list(FUNCTIONS)}}}},
        },
    },
}


def resolve_computed(rctx, path, props, build, source):
    """``source`` with the computed columns of ``props`` (kept in
    ``build.computed``), each problem reported."""
    specs = props.get('computed') or []
    if not specs:
        return source
    where = path + '.props.computed'
    model = project_model_of(source)
    if model is None:
        rctx.error(where, _('Computed columns need a source over a model.'))
        return source
    columns = rctx.source_columns(source)
    if columns is None:
        return source
    _found, errors = compile_columns(specs, columns, model)
    for index, message in errors:
        rctx.error(where if index is None else '%s[%d]' % (where, index), message)
    if errors:
        return source
    build.computed = [dict(spec) for spec in specs]
    return with_computed(source, {'computed': build.computed})


def resolve_break(rctx, path, props, build, columns):
    """The ``break`` of ``props`` over ``columns``, kept in ``build.break_by``."""
    found = []
    for index, item in enumerate(props.get('break') or []):
        try:
            check_break(columns, item, index)
        except ValidationError as error:
            for message in error.messages:
                rctx.error('%s.props.break[%d]' % (path, index), message)
            continue
        found.append(dict(item))
    build.break_by = found


def omitted_columns(build, colmap, hidden=()):
    """The computed columns of ``build`` that use a column of ``hidden`` or one
    that ``colmap`` -- the columns of the source for the request -- lacks."""
    return {spec['name'] for spec in getattr(build, 'computed', None) or []
            if expression_columns(spec.get('expr')) - (set(colmap) - set(hidden))}


def computed_source(build, source, request, hidden=()):
    """``(source with the computed columns of build, names hidden)``: those the
    request may see, and ``hidden`` plus the ones left out."""
    specs = getattr(build, 'computed', None)
    if not specs:
        return source, set(hidden)
    omitted = omitted_columns(build, source.column_map(request), hidden)
    kept = [spec for spec in specs
            if spec['name'] not in omitted and spec['name'] not in hidden]
    return with_computed(source, {'computed': kept}), set(hidden) | omitted


def visible_breaks(build, columns):
    """The breaks of ``build`` over ``columns`` (``{name: Column}``, those the
    request sees): without a level over another, nor its aggregates."""
    found = []
    for item in getattr(build, 'break_by', None) or []:
        if item.get('column') not in columns:
            continue
        found.append({**item, 'aggregates': [
            spec for spec in item.get('aggregates') or []
            if spec.get('column') in (None, '', '*') or spec['column'] in columns]})
    return found
