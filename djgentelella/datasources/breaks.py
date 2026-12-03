"""Control breaks: the rows in groups, each with its own subtotals.

    {"break": [{"column": "category",
                "aggregates": [{"column": "total", "fn": "sum"}]},
               {"column": "date", "period": "month"}]}

The rows come ordered by the breaks first (``query.apply_params``). The
subtotals are of the **whole group** -- every row that the filters and the
search leave, not those of the page -- so a group cut by a page shows the same
in both. They cost one query per level and one for the total.
"""

import datetime
import unicodedata

from django.core.exceptions import ValidationError
from django.db import connections
from django.db.models import Count, Q
from django.utils import timezone
from django.utils.translation import gettext as _

from .computed import with_computed
from .query import (
    _period_start,
    apply_params,
    check_break,
    max_groups,
    parse_params,
    period_label,
    value_labels,
)

#: Keys of one query: SQLite takes no deeper conditions.
CHUNK = 100


def comparable(key, vendor):
    """``key`` as the database compares it: the collations of MySQL tell apart
    neither case nor accents, and group such texts together."""
    if vendor != 'mysql':
        return key
    return tuple(''.join(
        char for char in unicodedata.normalize('NFKD', value.casefold())
        if not unicodedata.combining(char)).rstrip() if isinstance(value, str)
        else value for value in key)


def _raw(value):
    """A cell of :func:`~.query.serialize_rows` as the database has it."""
    return value.get('id') if isinstance(value, dict) else value


def row_key(levels, row):
    """The key of ``row`` -- one of ``serialize_rows`` or of ``values()`` --
    in the groups ``levels`` (:func:`group_expr`)."""
    key = []
    for _alias, name, _expr, _column, period in levels:
        value = _raw(row[name])
        if period is not None and value is not None:
            if isinstance(value, datetime.datetime):
                if timezone.is_aware(value):
                    value = timezone.localtime(value)
                value = value.date()
            value = _period_start(value, period)
        key.append(value)
    return tuple(key)


def _as_date(value):
    return value.date() if isinstance(value, datetime.datetime) else value


def _groups(queryset, levels, specs, keys):
    """``{key: (count, {output: value})}`` of the groups ``keys``."""
    annotations = {alias: expr for alias, _n, expr, _c, _p in levels if expr}
    aliases = [alias for alias, *_rest in levels]
    rows = queryset.order_by()
    if annotations:
        rows = rows.annotate(**annotations)
    aggregates = {'_gt_n': Count('pk')}
    outputs = []
    for index, spec in enumerate(specs):
        key, expr = spec
        aggregates['_gt_b%d' % index] = expr
        outputs.append(('_gt_b%d' % index, key))
    found = {}
    keys = list(keys)
    for start in range(0, len(keys), CHUNK):
        condition = Q(pk__in=[])
        for key in keys[start:start + CHUNK]:
            one = Q()
            for alias, value in zip(aliases, key, strict=True):
                one &= Q(**{alias + '__isnull': True}) if value is None \
                    else Q(**{alias: value})
            condition |= one
        for row in rows.filter(condition).values(*aliases).annotate(**aggregates) \
                .order_by():
            key = tuple(_as_date(row[alias]) if period else row[alias]
                        for alias, _n, _e, _c, period in levels)
            found[key] = (row['_gt_n'],
                          {output: row[alias] for alias, output in outputs})
    return found


def break_columns(source, request, params):
    """The columns the breaks of ``params`` group by, each once."""
    breaks = parse_params(params).get('break') or []
    if not breaks:
        return []
    colmap = with_computed(source, parse_params(params)).column_map(request)
    found = [check_break(colmap, item, index)[0][3]
             for index, item in enumerate(breaks)]
    return list({column.name: column for column in found}.values())


def break_groups(source, request, params, rows, *, queryset=None):
    """``{"levels", "groups", "rows", "total"}`` of the breaks of ``params`` for
    ``rows``, the page (``serialize_rows``) or every row of an export, that have
    the columns of the breaks; ``None`` without breaks.

    ``levels``: ``[{"column", "label", "period"}]``. ``groups``: ``[{"level",
    "key", "display", "count", "aggregates": {"total__sum": value}}]``, only
    those of ``rows``. ``rows``: for each row, the index in ``groups`` of its
    group in every level. ``total``: the same of every row. The aggregates of a
    ``m2m`` column are refused, as more than ``GT_DATASOURCE_MAX_GROUPS`` groups.
    ``queryset``: the rows counted, instead of ``apply_params``.
    """
    params = parse_params(params)
    breaks = params.get('break')
    if not breaks:
        return None
    source = with_computed(source, params)
    colmap = source.column_map(request)
    levels, specs = [], []
    for index, item in enumerate(breaks):
        group, found = check_break(colmap, item, index)
        levels.append(group)
        specs.append(found)
    if queryset is None:
        queryset = apply_params(source, request, params)
    groups, positions, of_rows = [], {}, []
    vendor = connections[queryset.db].vendor
    by_level = []
    for depth in range(len(levels)):
        wanted = dict.fromkeys(row_key(levels[:depth + 1], row) for row in rows)
        if len(wanted) > max_groups():
            raise ValidationError(
                _('More than %(limit)d %(what)s: add a filter, or group by a column '
                  'with fewer values.') % {'limit': max_groups(), 'what': _('groups')})
        by_level.append({comparable(key, vendor): found for key, found in _groups(
            queryset, levels[:depth + 1], specs[depth], wanted).items()})
    labels = []
    for depth, (_alias, _name, _expr, column, period) in enumerate(levels):
        values = {row_key(levels, row)[depth] for row in rows}
        labels.append({} if period else value_labels(
            source, request, column, list(values), queryset.model))
    for row in rows:
        indexes = []
        for depth, level in enumerate(levels):
            key = row_key(levels[:depth + 1], row)
            same = comparable(key, vendor)
            if (depth, same) not in positions:
                count, values = by_level[depth].get(same, (0, {}))
                value, period = key[depth], level[4]
                positions[depth, same] = len(groups)
                if value is None:
                    display = _('Empty')
                elif period:
                    display = period_label(period, value)
                else:
                    display = str(labels[depth].get(value, value))
                groups.append({'level': depth, 'key': list(key), 'display': display,
                               'count': count, 'aggregates': values})
            indexes.append(positions[depth, same])
        of_rows.append(indexes)
    total = {}
    for found in specs:
        total.update(dict(found))
    values = queryset.order_by().aggregate(
        _gt_n=Count('pk'), **{'_gt_t%d' % index: expr
                              for index, expr in enumerate(total.values())})
    return {
        'levels': [{'column': name, 'label': str(column.label), 'period': period}
                   for _a, name, _e, column, period in levels],
        'groups': groups,
        'rows': of_rows,
        'total': {'count': values['_gt_n'],
                  'aggregates': {key: values['_gt_t%d' % index]
                                 for index, key in enumerate(total)}},
    }
