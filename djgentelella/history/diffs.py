"""What changed in a row, for its history (``BaseViewSetWithLogs.log_diffs``)."""

import datetime
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import FieldDoesNotExist
from django.db import models

from djgentelella.fields.secure import ENCRYPTED_FIELDS
from djgentelella.scoped import has_object_perm

#: Parts of the name of a field, or of a key inside a JSON, never kept.
SENSITIVE = ('password', 'passwd', 'token', 'secret', 'api_key', 'apikey',
             'authorization', 'credential', 'private_key')
REDACTED = '***'
MAX_TEXT = 2000
#: Keys of ``extra`` with the values of the row.
DIFFS_KEY, JUSTIFICATION_KEY = 'diffs', 'justification'
#: What the body of a change carries, and never reaches the model.
JUSTIFICATION_FIELD = '_justification'
MIN_JUSTIFICATION, MAX_JUSTIFICATION = 10, 1000


def sensitive_names():
    """``GT_HISTORY_SENSITIVE``, besides :data:`SENSITIVE`."""
    extra = getattr(settings, 'GT_HISTORY_SENSITIVE', None) or ()
    return tuple(SENSITIVE) + tuple(str(item).lower() for item in extra)


def is_sensitive(name):
    """Whether the name of a field says its value is a secret."""
    name = str(name).lower().replace('-', '_')
    return any(part in name for part in sensitive_names())


def redact(value):
    """``value`` without what its keys say is sensitive, at any level."""
    if isinstance(value, dict):
        return {key: REDACTED if is_sensitive(key) else redact(item)
                for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact(item) for item in value]
    return value


def diff_field(model, name, wanted):
    """The model field ``name`` when its values may be kept, or ``None``: never an
    encrypted one, one whose name is sensitive or a binary one; a JSON only when it
    is named in ``wanted``."""
    if is_sensitive(name):
        return None
    try:
        field = model._meta.get_field(name)
    except FieldDoesNotExist:
        return None
    if isinstance(field, (ENCRYPTED_FIELDS, models.BinaryField)):
        return None
    if isinstance(field, models.JSONField) and name not in wanted:
        return None
    if not (field.concrete or field.many_to_many):
        return None
    return field


def _text(value):
    text = str(value)
    if len(text) <= MAX_TEXT:
        return text
    found = _Cut(text[:MAX_TEXT] + '…')
    found.full = hash(text)
    return found


def plain(field, value):
    """``value`` of ``field`` as the history keeps it."""
    if value is None:
        return None
    if isinstance(value, models.Model):
        return {'id': _key(value.pk), 'text': _text(value)}
    if isinstance(field, models.FileField):
        return _text(getattr(value, 'name', value) or '')
    if isinstance(field, models.JSONField):
        return redact(value)
    if isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, (datetime.datetime, datetime.date, datetime.time)):
        return value.isoformat()
    if isinstance(value, (Decimal, datetime.timedelta)):
        return str(value)
    return _text(value)


def _key(pk):
    return pk if isinstance(pk, int) else str(pk)


class _Many(dict):
    """``{pk: text}`` of a many-to-many."""


def snapshot(instance, names, wanted=()):
    """``{name: value}`` of the fields of ``instance`` that may be kept."""
    found = {}
    for name in names:
        field = diff_field(type(instance), name, wanted)
        if field is None:
            continue
        if field.many_to_many:
            found[name] = _Many((obj.pk, _text(obj))
                                for obj in getattr(instance, name).all())
        else:
            found[name] = plain(field, getattr(instance, name))
    return found


class _Cut(str):
    """A text that was cut: what is not kept may be what changed."""


def diff(before, after):
    """``{name: {'old', 'new'}}`` of what changed between two snapshots
    (:func:`snapshot`); a many-to-many, ``{'added', 'removed'}``; with
    ``'truncated': True`` when a text was cut."""
    diffs = {}
    for name, old in before.items():
        new = after.get(name)
        if isinstance(old, _Many) and isinstance(new, _Many):
            if set(old) != set(new):
                diffs[name] = {
                    'added': [{'id': _key(pk), 'text': new[pk]}
                              for pk in new if pk not in old],
                    'removed': [{'id': _key(pk), 'text': old[pk]}
                                for pk in old if pk not in new]}
            continue
        cut = isinstance(old, _Cut) or isinstance(new, _Cut)
        if old == new and getattr(old, 'full', None) == getattr(new, 'full', None):
            continue
        diffs[name] = {'old': old, 'new': new}
        if cut:
            diffs[name]['truncated'] = True
    return diffs


def visible_diff_fields(request, entry):
    """The fields of ``entry`` whose values who reads the history may see: ``None``
    for all, or a set. By default all with the ``view`` of its object, and none of
    one that is gone."""
    user = getattr(request, 'user', None)
    model = entry.content_type.model_class() if entry.content_type_id else None
    if user is None or model is None:
        return set()
    try:
        obj = model._base_manager.filter(pk=entry.object_id).first()
    except (ValueError, TypeError):
        obj = None
    if obj is None or getattr(obj, 'is_deleted', False):
        return set()
    perm = '%s.view_%s' % (model._meta.app_label, model._meta.model_name)
    return None if has_object_perm(user, perm, obj) else set()


def public_extra(extra, fields):
    """``extra`` with the values of ``fields`` only (``None``: all), and the
    justification when some is seen."""
    if fields is None or not isinstance(extra, dict):
        return extra
    found = {key: value for key, value in extra.items()
             if key not in (DIFFS_KEY, JUSTIFICATION_KEY)}
    if fields:
        if JUSTIFICATION_KEY in extra:
            found[JUSTIFICATION_KEY] = extra[JUSTIFICATION_KEY]
        seen = {name: value for name, value in (extra.get(DIFFS_KEY) or {}).items()
                if name in fields}
        if seen:
            found[DIFFS_KEY] = seen
    return found
