"""Lists of values kept in the database (:class:`~djgentelella.models.ListOfValues`).

A ``static`` list has its ``entries``::

    [{"value": "sj", "label": "San José", "parents": {"pais": "cr"},
      "enabled": true}]

and a ``datasource`` one names columns of a data source::

    {"datasource": "ventas.clientes", "value": "pk", "label": "nombre",
     "parents": {"pais": "pais"}, "search": ["nombre"],
     "filters": [{"column": "activo", "value": true}]}

A source is read as whoever asks: its ``has_permission`` is required besides
the ``perms`` of the list, and a column that the request does not see leaves it
without the list (:class:`LOVUnavailable`, a 404). Nothing in them is code.

:func:`export_lovs`, :func:`validate_lovs` and :func:`import_lovs` move them
between Sites and databases, with the translations of their labels.
"""

import json
import re

from django.contrib.auth.models import Permission
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils.translation import gettext as _

from djgentelella.designs.jsonschema import Error, validate
from djgentelella.jsonutils import encodable
from djgentelella.lov import LOV, code_lov
from djgentelella.models import ListOfValues, LOVTranslation
from djgentelella.scoped import using_scope
from djgentelella.sites import resolve_site, site_pk, site_request
from djgentelella.translations import validate_language

MAX_ENTRIES = 2000
MAX_LOVS = 500
NAME = re.compile(r'^[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}$')
PARAM = re.compile(r'^[a-z_][a-z0-9_]{0,49}$')
#: The arguments of every LOV.
RESERVED_PARAMS = frozenset(('request', 'q', 'page', 'term', 'site', 'self'))
_CACHE = '_gt_lovs'

TEXT = {'type': 'string', 'minLength': 1, 'maxLength': 255}
SCHEMA = {
    'type': 'object',
    'required': ['name'],
    'additionalProperties': False,
    'properties': {
        'name': {'type': 'string'},
        'label': {'type': 'string', 'maxLength': 255},
        'owner': {'type': 'string', 'maxLength': 100},
        'kind': {'enum': [ListOfValues.STATIC, ListOfValues.DATASOURCE]},
        'entries': {'type': 'array', 'maxItems': MAX_ENTRIES, 'items': {
            'type': 'object', 'required': ['value', 'label'],
            'additionalProperties': False,
            'properties': {
                'value': TEXT,
                'label': {'type': 'string', 'minLength': 1, 'maxLength': 1000},
                'parents': {'type': 'object',
                            'additionalProperties': {'type': 'string'}},
                'enabled': {'type': 'boolean'},
            }}},
        'source': {
            'type': 'object', 'additionalProperties': False,
            'properties': {
                'datasource': TEXT, 'value': TEXT, 'label': TEXT,
                'filters': {'type': 'array', 'maxItems': 20,
                            'items': {'type': 'object'}},
                'parents': {'type': 'object', 'additionalProperties': TEXT},
                'search': {'type': 'array', 'items': TEXT, 'maxItems': 10},
            }},
        'depends_on': {'type': 'array', 'items': {'type': 'string'}, 'maxItems': 10},
        'perms': {'type': 'array', 'items': {'type': 'string'}, 'maxItems': 20},
        'login_required': {'type': 'boolean'},
        'page_size': {'type': 'integer', 'minimum': 1, 'maximum': 200},
        'enabled': {'type': 'boolean'},
        'translations': {'type': 'object', 'additionalProperties': {
            'type': 'object', 'additionalProperties': {
                'type': 'string', 'maxLength': 1000}}},
    },
}


#: The columns of ``LOVTranslation``.
MAX_KEY, MAX_VALUE = 100, 255


def translation_key(name, site_id):
    """The key of the translations of a list. No name has a "/": the list of a
    Site never shares those of another."""
    return name if site_id is None else '%d/%s' % (site_id, name)


class LOVUnavailable(LookupError):
    """The data source of a list, or one of its columns, is not there for the
    request."""


# -- reading -------------------------------------------------------------------------

class DBLOV(LOV):
    """The LOV of a row of ``ListOfValues``."""

    def __init__(self, row):
        self.row = row
        super().__init__(row.name, self._options, depends_on=row.depends_on,
                         perms=row.perms, login_required=row.login_required,
                         page_size=row.page_size, all_values=self._all_values,
                         owner=row.owner)

    @property
    def label_text(self):
        return self.row.label or self.row.name

    @property
    def translation_key(self):
        return translation_key(self.name, self.row.site_id)

    def _options(self, request, q='', **parents):
        if self.row.kind == ListOfValues.DATASOURCE:
            return self._rows(request, q, parents)
        text = (q or '').strip().casefold()
        found = []
        for entry in self.row.entries or []:
            if not entry.get('enabled', True):
                continue
            if any(str(parents.get(name)) != value or parents.get(name) is None
                   for name, value in (entry.get('parents') or {}).items()):
                continue
            if text and text not in entry['label'].casefold():
                continue
            found.append((entry['value'], entry['label']))
        return found

    def _all_values(self, request):
        if self.row.kind == ListOfValues.DATASOURCE:
            return self._rows(request, '', {}, all_rows=True)
        return [(entry['value'], entry['label']) for entry in self.row.entries or []]

    def _request(self, request):
        return request if request is not None else site_request(self.row.site)

    def get_source(self, request):
        # Optional app: only importable when it is installed.
        from djgentelella.datasources.base import (  # noqa: PLC0415 -- optional app
            get_datasource,
        )
        try:
            return get_datasource((self.row.source or {}).get('datasource'),
                                  self._request(request))
        except LookupError:
            raise LOVUnavailable(self.name) from None

    def has_permission(self, request):
        if not super().has_permission(request):
            return False
        if self.row.kind != ListOfValues.DATASOURCE:
            return True
        try:
            return self.get_source(request).has_permission(request)
        except LOVUnavailable:
            return False

    def _rows(self, request, q, parents, all_rows=False):
        from djgentelella.datasources import query  # noqa: PLC0415 -- optional app
        request = self._request(request)
        source, spec = self.get_source(request), self.row.source
        if not source.has_permission(request):
            raise LOVUnavailable(self.name)
        colmap = source.column_map(request)
        links = spec.get('parents') or {}
        for name in [spec['value'], spec['label'], *links.values()]:
            if name != 'pk' and name not in colmap:
                raise LOVUnavailable(self.name)
        filters = list(spec.get('filters') or [])
        for param, column in links.items():
            if all_rows:
                break
            if parents.get(param) is None:
                return []
            filters.append({'column': column, 'op': 'eq', 'value': parents[param]})
        params = {'search': q or '', 'filters': filters}
        if spec['label'] in colmap and colmap[spec['label']].sortable:
            params['ordering'] = [spec['label']]
        searched = {name: colmap[name] for name in
                    spec.get('search') or [spec['label']] if name in colmap}
        if q and not searched:
            return []
        rows = query.apply_params_over(source, request, params, colmap,
                                       searched=searched)
        return rows.values_list(spec['value'], spec['label'])


def _scope(site):
    return [None] if site_pk(site) is None else [site_pk(site), None]


def _resolve(rows):
    """``(hidden, DBLOV)`` of the rows of one name, the Site's first."""
    for row in sorted(rows, key=lambda row: row.site_id is None):
        return not row.enabled, DBLOV(row) if row.enabled else None
    return False, None


def stored_lov(name, site, request=None):
    """``(hidden, DBLOV or None)`` of the list ``name`` of ``site`` (``None``:
    global), kept on ``request``."""
    key = (name, site_pk(site))
    request = getattr(request, '_request', request)
    cache = None
    if request is not None:
        cache = getattr(request, _CACHE, None)
        if cache is None:
            cache = {}
            setattr(request, _CACHE, cache)
        if key in cache:
            return cache[key]
    found = _resolve(_rows_of(site).filter(name=name))
    if cache is not None:
        cache[key] = found
    return found


def stored_lovs(site):
    """``{name: (hidden, DBLOV or None)}`` of ``site`` and the global ones."""
    by_name = {}
    for row in _rows_of(site):
        by_name.setdefault(row.name, []).append(row)
    return {name: _resolve(rows) for name, rows in by_name.items()}


def _rows_of(site):
    rows = ListOfValues.objects.select_related('site')
    if site_pk(site) is None:
        return rows.filter(site__isnull=True)
    return rows.filter(site__isnull=True) | rows.filter(site_id=site_pk(site))


# -- checking ------------------------------------------------------------------------

def _source_errors(data, path, site, user):
    spec = data.get('source') or {}
    errors = [Error('%s.source.%s' % (path, name), _('required'))
              for name in ('datasource', 'value', 'label') if not spec.get(name)]
    if errors:
        return errors
    try:
        # Optional app: only importable when it is installed.
        from djgentelella.datasources.base import (  # noqa: PLC0415 -- optional app
            get_datasource,
        )
        from djgentelella.datasources.query import (  # noqa: PLC0415 -- optional app
            validate_params,
        )
    except (ImportError, RuntimeError):
        return [Error(path + '.source', _('data sources are not installed'))]
    request = site_request(site, user)
    try:
        source = get_datasource(spec['datasource'], request)
    except LookupError:
        source = None
    if source is None or user is not None and not source.has_permission(request):
        return [Error(path + '.source.datasource', _('unknown data source %r')
                      % (spec['datasource'],))]
    try:
        colmap = source.column_map(request)
    except Exception:  # noqa: BLE001 -- a source that needs more than this
        return [Error(path + '.source.datasource',
                      _('the columns of data source %r cannot be read')
                      % (spec['datasource'],))]
    links = spec.get('parents') or {}
    for name, where in [(spec['value'], 'value'), (spec['label'], 'label')] + [
            (column, 'parents.' + param) for param, column in links.items()] + [
            (column, 'search') for column in spec.get('search') or []]:
        if name not in colmap and not (name == 'pk' and where == 'value'):
            errors.append(Error('%s.source.%s' % (path, where),
                                _('Unknown column: %s') % name))
        elif name in colmap and colmap[name].kind in ('m2m', 'json'):
            errors.append(Error('%s.source.%s' % (path, where),
                                _('Column %s cannot be used here.') % name))
    for param in set(links) ^ set(data.get('depends_on') or []):
        errors.append(Error(path + '.source.parents',
                            _('%r is not in "depends_on" and "parents" both')
                            % (param,)))
    _clean, problems = validate_params(source, request, {
        'filters': spec.get('filters') or []}, build=False)
    errors.extend(Error(path + '.source' + problem.path[1:], problem.message)
                  for problem in problems)
    return errors


def _perm_errors(data, path, user):
    errors = []
    for index, perm in enumerate(data.get('perms') or []):
        app_label, _dot, codename = perm.partition('.')
        if not Permission.objects.filter(content_type__app_label=app_label,
                                         codename=codename).exists() or (
                user is not None and not user.has_perm(perm)):
            errors.append(Error('%s.perms[%d]' % (path, index),
                                _('no permission %s') % perm))
    return errors


def lov_errors(data, path='$', site=None, user=None):
    """The :class:`~djgentelella.designs.jsonschema.Error` list of one list as
    data. With ``user``, its data source and its permissions are ones that user
    may use."""
    errors = list(validate(data, SCHEMA, path))
    if not errors and '\\u0000' in json.dumps(data, default=str):
        errors.append(Error(path, _('a text has a null character')))
    if not errors and not encodable(data):
        errors.append(Error(path, _('a text has characters that are not valid')))
    if errors:
        return errors
    # What that user may do there, not in the Site of the request.
    with using_scope(site_request(site, user)):
        return _lov_errors(data, path, site, user)


def _lov_errors(data, path, site, user):
    errors = []
    name = data['name']
    if not NAME.match(name):
        errors.append(Error(path + '.name', _('%r is not a name for a list') % (name,)))
    params = data.get('depends_on') or []
    for index, param in enumerate(params):
        if not PARAM.match(param) or param in RESERVED_PARAMS or \
                param in params[:index]:
            errors.append(Error('%s.depends_on[%d]' % (path, index),
                                _('%r is not a parameter name') % (param,)))
    found = code_lov(name)
    if found is not None:
        if not found.overridable:
            errors.append(Error(path + '.name', _('the list %r is of the code and '
                                                  'cannot be replaced') % (name,)))
        elif data.get('enabled', True) and list(found.depends_on) != list(params):
            errors.append(Error(path + '.depends_on', _(
                'the list in code depends on %s') % (', '.join(found.depends_on)
                                                     or '-')))
    if data.get('kind') == ListOfValues.DATASOURCE:
        errors.extend(_source_errors(data, path, site, user))
        if data.get('entries'):
            errors.append(Error(path + '.entries', _('a list over a data source has '
                                                     'no values of its own')))
    else:
        if data.get('source'):
            errors.append(Error(path + '.source', _('a list of values has no data '
                                                    'source')))
        seen = set()
        for index, entry in enumerate(data.get('entries') or []):
            where = '%s.entries[%d]' % (path, index)
            if entry['value'] in seen:
                errors.append(Error(where + '.value', _('%r is repeated')
                                    % (entry['value'],)))
            seen.add(entry['value'])
            if '\0' in entry['value'] + entry['label']:
                errors.append(Error(where, _('wrong type')))
            for param in entry.get('parents') or {}:
                if param not in params:
                    errors.append(Error(where + '.parents', _(
                        '%r is not in "depends_on"') % (param,)))
    for language in data.get('translations') or {}:
        errors.extend(validate_language(language, path + '.translations'))
        for value in data['translations'][language]:
            if len(value) > MAX_VALUE:
                errors.append(Error('%s.translations.%s' % (path, language), _(
                    'a value has more than %d characters') % MAX_VALUE))
    if len(translation_key(name, site_pk(site))) > MAX_KEY:
        errors.append(Error(path + '.name', _('%r is not a name for a list') % (name,)))
    errors.extend(_perm_errors(data, path, user))
    return errors


def clean_lov(row, user=None):
    """``ValidationError`` when ``row`` is not a list that can be served."""
    errors = lov_errors(row.as_data(), site=row.site, user=user)
    if errors:
        raise ValidationError(['%s: %s' % (error.path, error.message)
                               for error in errors])


# -- moving --------------------------------------------------------------------------

def _translations(key):
    found = {}
    for value, language, label in LOVTranslation.objects.filter(
            lov=key).order_by('language', 'value').values_list(
                'value', 'language', 'label'):
        found.setdefault(language, {})[value] = label
    return found


def export_lovs(site=None, names=None):
    """The lists of ``site`` (``None``: the global ones) as a list of dicts,
    without pk nor Site, with their ``translations``: what
    :func:`import_lovs` takes."""
    rows = ListOfValues.objects.filter(site_id=site_pk(site)).order_by('name')
    if names is not None:
        rows = rows.filter(name__in=list(names))
    result = []
    for row in rows:
        data = row.as_data()
        translations = _translations(DBLOV(row).translation_key)
        if translations:
            data['translations'] = translations
        result.append(data)
    return result


def validate_lovs(data, site=None, user=None):
    """The errors of an export, with their path (``$[0].entries[3]``); nothing
    is written."""
    if not isinstance(data, list) or len(data) > MAX_LOVS:
        return [Error('$', _('must be a list of at most %d lists') % MAX_LOVS)]
    errors, seen = [], set()
    for index, item in enumerate(data):
        path = '$[%d]' % index
        errors.extend(lov_errors(item, path, resolve_site(site), user))
        name = item.get('name') if isinstance(item, dict) else None
        if isinstance(name, str):
            if name in seen:
                errors.append(Error(path + '.name', _('%r is repeated') % (name,)))
            seen.add(name)
    return errors


_DEFAULTS = {'label': '', 'owner': '', 'kind': ListOfValues.STATIC, 'entries': [],
             'source': {}, 'depends_on': [], 'perms': [], 'login_required': True,
             'page_size': 20, 'enabled': True}


def import_lovs(data, site=None, user=None, replace=False):
    """``({'created', 'updated', 'deleted'}, errors)``: the lists of ``data``
    written in ``site`` (``None``: global) by name, all or none. With
    ``replace`` the lists of that scope that are not in it are deleted. The
    translations of each list become those of ``data``."""
    site = resolve_site(site)
    errors = validate_lovs(data, site, user)
    summary = {'created': 0, 'updated': 0, 'deleted': 0}
    if errors:
        return summary, errors
    with transaction.atomic():
        rows = {row.name: row for row in ListOfValues.objects.select_for_update()
                .filter(site_id=site_pk(site))}
        for item in data:
            row = rows.pop(item['name'], None)
            summary['updated' if row is not None else 'created'] += 1
            row = row or ListOfValues(site=site, name=item['name'])
            for name, default in _DEFAULTS.items():
                setattr(row, name, item.get(name, default))
            row.updated_by = user if user is not None and user.pk else None
            row.save()
            save_translations(row, item.get('translations') or {})
        if replace:
            for row in rows.values():
                delete_lov(row)
                summary['deleted'] += 1
    return summary, []


def save_translations(row, translations):
    """The ``LOVTranslation`` rows of ``row`` become ``translations``
    (``{language: {value: label}}``)."""
    key = DBLOV(row).translation_key
    LOVTranslation.objects.filter(lov=key).delete()
    LOVTranslation.objects.bulk_create([
        LOVTranslation(lov=key, value=value, language=language, label=label)
        for language, labels in translations.items()
        for value, label in labels.items() if label])


def delete_lov(row):
    """Delete ``row`` and, for a Site's, the translations only it has."""
    if row.site_id is not None or code_lov(row.name) is None:
        LOVTranslation.objects.filter(lov=DBLOV(row).translation_key).delete()
    row.delete()
