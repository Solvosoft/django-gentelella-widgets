"""Computed columns: columns of a query that are an expression over the others.

    {"computed": [{"name": "total", "label": "Total", "type": "decimal",
                   "expr": {"op": "mul", "args": [{"column": "price"},
                                                  {"column": "quantity"}]}}]}

An expression is a tree of data -- a column, a literal or an operator -- that
is compiled to expressions of the ORM, over the columns the source exposes to
the request and no others. :class:`ComputedDataSource` wraps a source with
them, so they are filtered, ordered, grouped, aggregated and exported as any
other column; they are not searched.

Numbers are ``Decimal`` with :data:`DECIMAL_PLACES` places, the same in
SQLite, PostgreSQL and MySQL. A null makes ``add``, ``sub``, ``mul``, ``div``
and ``round`` null; a division by zero is null; ``concat`` takes a null as an
empty text.
"""

import re
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db.models import (
    BigIntegerField,
    BooleanField,
    DateField,
    DateTimeField,
    DecimalField,
    ExpressionWrapper,
    F,
    Func,
    TextField,
    Value,
)
from django.db.models.functions import Cast, Coalesce, Concat, NullIf, Round
from django.utils.translation import gettext as _

from djgentelella.jsonutils import encodable

from .base import Column, DataSource, project_model_of, takes_params

MAX_COMPUTED = 20
MAX_NODES = 50
MAX_DEPTH = 8
MAX_DIGITS, DECIMAL_PLACES = 30, 6
#: The most digits of a literal number.
MAX_LITERAL_DIGITS = 18
NAME = re.compile(r'^[a-z][a-z0-9_]{0,39}$')
TYPES = ('string', 'integer', 'decimal', 'boolean', 'date', 'datetime')
#: Keys of the rows the endpoints use.
RESERVED = frozenset(('id', 'pk', 'actions', 'buttons', 'links', 'break', 'count'))
OPS = ('add', 'sub', 'mul', 'div', 'round', 'coalesce', 'concat')
KEYS = ('name', 'label', 'type', 'expr')

#: What the kind of a column is in an expression; the others cannot be used.
_KIND_TYPES = {'string': 'string', 'text': 'string', 'integer': 'integer',
               'decimal': 'decimal', 'boolean': 'boolean', 'date': 'date',
               'datetime': 'datetime'}
_OUTPUTS = {'string': TextField, 'integer': BigIntegerField,
            'boolean': BooleanField, 'date': DateField, 'datetime': DateTimeField}


def decimal_field():
    return DecimalField(max_digits=MAX_DIGITS, decimal_places=DECIMAL_PLACES)


def _output(kind):
    return decimal_field() if kind == 'decimal' else _OUTPUTS[kind]()


def _invalid(message, *args):
    return ValidationError(message % args if args else message)


class Divide(Func):
    """``left / right`` with decimals: SQLite keeps ``CAST(2 AS NUMERIC)`` an
    integer, and divides two of them as integers."""

    template = '(%(expressions)s)'
    arg_joiner = ' / '

    def as_sqlite(self, compiler, connection, **extra):
        return self.as_sql(compiler, connection, template='(1.0 * %(expressions)s)',
                           **extra)


# -- the expression ------------------------------------------------------------------

class _Compiler:
    def __init__(self, colmap):
        self.colmap = colmap
        self.nodes = 0
        #: The columns used.
        self.columns = set()

    def compile(self, node, depth=1):
        """``(type, expression, is it a literal)`` of ``node``."""
        self.nodes += 1
        if self.nodes > MAX_NODES or depth > MAX_DEPTH:
            raise _invalid(_('The expression is too large.'))
        if not isinstance(node, dict):
            return self.literal(node)
        if set(node) == {'column'}:
            return self.column(node['column'])
        if set(node) != {'op', 'args'}:
            raise _invalid(_('An expression is a literal, {"column"} or '
                             '{"op", "args"}.'))
        op, args = node['op'], node['args']
        if not isinstance(op, str) or op not in OPS:
            raise _invalid(_('Unknown operator: %s'), op)
        if not isinstance(args, list) or not args:
            raise _invalid(_('%s takes a list of arguments.'), op)
        if op == 'round':
            return self.round(args, depth)
        parts = [self.compile(arg, depth + 1) for arg in args]
        if op in ('coalesce', 'concat') and len(parts) < 2 or \
                op in ('sub', 'div') and len(parts) != 2 or \
                op in ('add', 'mul') and len(parts) < 2:
            raise _invalid(_('Wrong number of arguments for %s.'), op)
        return getattr(self, '_' + op)(parts)

    def literal(self, value):
        if isinstance(value, bool):
            return 'boolean', Value(value, output_field=BooleanField()), True
        if isinstance(value, str):
            if '\0' in value or len(value) > 500 or not encodable(value):
                raise _invalid(_('Invalid literal in an expression.'))
            return 'string', Value(value, output_field=TextField()), True
        if isinstance(value, (int, float, Decimal)):
            try:
                number = Decimal(str(value))
            except InvalidOperation:
                number = Decimal('NaN')
            if not number.is_finite() or abs(number) >= 10 ** MAX_LITERAL_DIGITS:
                raise _invalid(_('Invalid literal in an expression.'))
            if isinstance(value, int):
                return 'integer', Value(value, output_field=BigIntegerField()), True
            return 'decimal', Value(round(number, DECIMAL_PLACES),
                                    output_field=decimal_field()), True
        raise _invalid(_('Invalid literal in an expression.'))

    def column(self, name):
        if not isinstance(name, str) or name not in self.colmap:
            raise _invalid(_('Unknown column: %s'), name)
        column = self.colmap[name]
        if column.kind not in _KIND_TYPES:
            raise _invalid(_('Column %s cannot be used in an expression.'), name)
        self.columns.add(name)
        return _KIND_TYPES[column.kind], F(name), False

    def numbers(self, parts, op):
        if any(kind not in ('integer', 'decimal') for kind, _e, _l in parts):
            raise _invalid(_('%s takes numbers.'), op)
        return [Cast(expr, decimal_field()) for _k, expr, _l in parts]

    def arithmetic(self, parts, op, combine):
        exprs = self.numbers(parts, op)
        result = exprs[0]
        for expr in exprs[1:]:
            result = ExpressionWrapper(combine(result, expr),
                                       output_field=decimal_field())
        kind = 'integer' if all(k == 'integer' for k, _e, _l in parts) else 'decimal'
        return kind, result, False

    def _add(self, parts):
        return self.arithmetic(parts, 'add', lambda a, b: a + b)

    def _sub(self, parts):
        return self.arithmetic(parts, 'sub', lambda a, b: a - b)

    def _mul(self, parts):
        return self.arithmetic(parts, 'mul', lambda a, b: a * b)

    def _div(self, parts):
        left, right = self.numbers(parts, 'div')
        zero = Value(Decimal(0), output_field=decimal_field())
        return 'decimal', Divide(
            left, NullIf(right, zero, output_field=decimal_field()),
            output_field=decimal_field()), False

    def round(self, args, depth):
        places = args[1] if len(args) == 2 else None
        if isinstance(places, bool) or not isinstance(places, int) or \
                not 0 <= places <= DECIMAL_PLACES:
            raise _invalid(_('round takes a number and 0 to %d decimals.'),
                           DECIMAL_PLACES)
        number, = self.numbers([self.compile(args[0], depth + 1)], 'round')
        return 'decimal', Round(number, precision=places,
                                output_field=decimal_field()), False

    def _coalesce(self, parts):
        kinds = {kind for kind, _e, _l in parts}
        if kinds <= {'integer', 'decimal'}:
            kind = 'integer' if kinds == {'integer'} else 'decimal'
        elif len(kinds) == 1:
            kind = kinds.pop()
        else:
            raise _invalid(_('coalesce takes arguments of one type.'))
        output = _output(kind)
        exprs = [Cast(expr, output) if kind in ('integer', 'decimal', 'string')
                 else expr for _k, expr, _l in parts]
        return kind, Coalesce(*exprs, output_field=output), False

    def _concat(self, parts):
        if any(kind != 'string' for kind, _e, _l in parts):
            raise _invalid(_('concat takes texts.'))
        exprs = [Coalesce(Cast(expr, TextField()), Value('', output_field=TextField()),
                          output_field=TextField()) for _k, expr, _l in parts]
        return 'string', Concat(*exprs, output_field=TextField()), False


def expression_columns(expr):
    """The names of the columns in an expression, whatever it is."""
    if isinstance(expr, dict):
        if set(expr) == {'column'}:
            return {expr['column']} if isinstance(expr['column'], str) else set()
        args = expr.get('args')
        return set().union(*map(expression_columns, args)) \
            if isinstance(args, list) and args else set()
    return set()


# -- the columns ---------------------------------------------------------------------

def _taken_names(model):
    """The names a computed column of ``model`` cannot have: its fields, its
    relations and the attributes of its instances."""
    if model is None:
        return set()
    names = set(dir(model))
    for field in model._meta.get_fields():
        names.update(name for name in (field.name, getattr(field, 'attname', None),
                                       getattr(field, 'related_name', None)) if name)
    return names


def compile_column(spec, colmap, taken=()):
    """``(Column, expression)`` of one entry of ``computed``; ValidationError
    when it cannot be one."""
    if not isinstance(spec, dict):
        raise _invalid(_('Each computed column must be an object.'))
    unknown = sorted(str(key) for key in set(spec) - set(KEYS))
    if unknown:
        raise _invalid(_('unknown keys: %s'), ', '.join(unknown))
    name, kind = spec.get('name'), spec.get('type')
    if not isinstance(name, str) or not NAME.match(name) or '__' in name:
        raise _invalid(_('%r is not a name for a computed column.'), (name,))
    if name in RESERVED or name in colmap or name in taken:
        raise _invalid(_('The name %r is taken.'), (name,))
    if not isinstance(kind, str) or kind not in TYPES:
        raise _invalid(_('Unknown type: %s'), kind)
    label = spec.get('label') or name
    if isinstance(label, (dict, list, bool, int, float)) or len(str(label)) > 255:
        raise _invalid(_('The label of a computed column is a text.'))
    found, expr, literal = _Compiler(colmap).compile(spec.get('expr'))
    if literal:
        raise _invalid(_('A computed column is not a literal.'))
    if kind != found and not (kind == 'decimal' and found == 'integer'):
        raise _invalid(_('The expression is %(found)s, not %(type)s.')
                       % {'found': found, 'type': kind})
    if kind == 'decimal':
        expr = Round(Cast(expr, decimal_field()), precision=DECIMAL_PLACES,
                     output_field=decimal_field())
    elif kind == 'integer':
        expr = Cast(expr, BigIntegerField())
    else:
        expr = ExpressionWrapper(expr, output_field=_output(kind))
    column = Column(name, label, kind, extra={'computed': True},
                    max_digits=MAX_DIGITS if kind == 'decimal' else None,
                    decimal_places=DECIMAL_PLACES if kind == 'decimal' else None)
    return column, expr


def compile_columns(specs, colmap, model=None):
    """``([(Column, expression)], [(index, message)])`` of ``computed``: none
    may use another. The expressions are not run."""
    if not isinstance(specs, list):
        return [], [(None, _('"%s" must be a list.') % 'computed')]
    if len(specs) > MAX_COMPUTED:
        return [], [(None, _('At most %d computed columns.') % MAX_COMPUTED)]
    taken = _taken_names(model)
    found, errors = [], []
    for index, spec in enumerate(specs):
        try:
            column, expr = compile_column(spec, colmap, taken)
        except ValidationError as error:
            errors.extend((index, message) for message in error.messages)
            continue
        taken.add(column.name)
        found.append((column, expr))
    return found, errors


class ComputedDataSource(DataSource):
    """``source`` with computed columns. The rows, the permission, the model,
    the search and the other columns are the source's."""

    def __init__(self, source, specs):
        self.source = source
        self.specs = list(specs)
        self.name = source.name
        self.perms = source.perms
        self.search_mode = getattr(source, 'search_mode', 'auto')
        self.search_config = getattr(source, 'search_config', None)

    def __getattr__(self, name):
        # Only what is not here: what the project added to its own source.
        if name.startswith('__') or name == 'source':
            raise AttributeError(name)
        return getattr(self.source, name)

    @property
    def project_model(self):
        return project_model_of(self.source)

    def _compiled(self, colmap):
        model = project_model_of(self.source)
        if model is None:
            raise _invalid(_('Computed columns need a source over a model.'))
        found, errors = compile_columns(self.specs, colmap, model)
        if errors:
            raise ValidationError([message for _index, message in errors])
        return found

    def columns(self, request):
        columns = list(self.source.columns(request))
        colmap = {column.name: column for column in columns}
        return columns + [column for column, _e in self._compiled(colmap)]

    def columns_for_site(self, site):
        columns = self.source.columns_for_site(site)
        if not columns:
            return columns
        colmap = {column.name: column for column in columns}
        return list(columns) + [column for column, _e in self._compiled(colmap)]

    def row_key(self, row):
        return self.source.row_key(row)

    def get_queryset(self, request, params=None):
        queryset = self.source.get_queryset(request, params=params) \
            if takes_params(self.source) else self.source.get_queryset(request)
        colmap = {column.name: column for column in self.source.columns(request)}
        compiled = self._compiled(colmap)
        if not compiled:
            return queryset
        if queryset.query.combinator or queryset.query.is_sliced or \
                queryset._fields is not None:
            raise _invalid(_('The rows of this source take no computed columns.'))
        try:
            return queryset.annotate(**{column.name: expr
                                        for column, expr in compiled})
        except (ValueError, TypeError) as error:
            raise _invalid(_('The rows of this source take no computed columns.')) \
                from error

    def has_permission(self, request):
        return self.source.has_permission(request)

    def may_export(self, request):
        return self.source.may_export(request)

    def get_label(self):
        return self.source.get_label()


def with_computed(source, params):
    """``source`` with the ``computed`` columns of the parameter document
    ``params`` (already a dict); ``source`` itself without any. A source that
    has them already is left as it is."""
    specs = (params or {}).get('computed') if isinstance(params, dict) else None
    if not specs:
        return source
    if isinstance(source, ComputedDataSource) and source.specs == list(specs):
        return source
    if not isinstance(specs, list):
        raise _invalid(_('"%s" must be a list.'), 'computed')
    return ComputedDataSource(source, specs)


__all__ = ['ComputedDataSource', 'compile_columns', 'expression_columns',
           'with_computed']
