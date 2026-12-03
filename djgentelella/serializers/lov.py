"""A list of values in an API (:mod:`djgentelella.lov`)."""

from django.utils.translation import gettext_lazy as _
from rest_framework import serializers

from djgentelella.lov import INVALID_VALUE_ERRORS, MissingLOV, get_lov
from djgentelella.sites import get_current_site


def resolve_lov(name, request, site=None):
    """The LOV ``name`` for ``request`` (its Site), or a
    :class:`~djgentelella.lov.MissingLOV`."""
    if request is not None:
        request = getattr(request, '_request', request)
        site = get_current_site(request)
    try:
        return get_lov(name, site, request)
    except LookupError:
        return MissingLOV(name)


class LOVSerializerField(serializers.Field):
    """A value of the LOV ``lov``, checked against the LOV computed with the
    parent values of the same data -- or of the instance, those a PATCH leaves
    out -- and written as it is; read as ``{"id", "text"}``.

    ``parents`` maps a parameter of the LOV to the field that holds it when the
    names differ; ``coerce`` converts the value (``int``). Who may not see the
    LOV may not change the value. With ``keep_current``, the value the instance
    has already is accepted even when the LOV has it no more.

    The labels of a page are read together when the context has its objects
    (``gt_page``, which ``BaseObjectManagement.list`` sets).
    """

    default_error_messages = {
        'invalid_choice': _('Select a valid choice. %(value)s is not one of the '
                            'available choices.'),
    }

    def __init__(self, lov, *, parents=None, coerce=None, keep_current=True,
                 site=None, allow_blank=False, **kwargs):
        self.lov_name = lov
        self.lov_parents = dict(parents or {})
        self.coerce = coerce
        self.keep_current = keep_current
        self.site = site
        self.allow_blank = allow_blank
        super().__init__(**kwargs)

    def get_lov(self):
        return resolve_lov(self.lov_name, self.context.get('request'), self.site)

    # -- reading ---------------------------------------------------------------------

    def get_attribute(self, instance):
        self._gt_instance = instance
        return super().get_attribute(instance)

    def _parents_of(self, lov, instance):
        return {param: _plain(getattr(instance, self.lov_parents.get(param, param),
                                      None)) for param in lov.depends_on}

    def _labels(self):
        """``{(parents, value): label}`` of the page, kept in the context."""
        cache = self.context.setdefault('_gt_lov_labels', {})
        key = (self.lov_name, self.field_name)
        if key not in cache:
            lov = self.get_lov()
            request = self.context.get('request')
            groups = {}
            if request is None or lov.has_permission(request):
                for instance in self.context.get('gt_page') or [self._gt_instance]:
                    value = getattr(instance, self.source, None)
                    if value not in (None, ''):
                        parents = self._parents_of(lov, instance)
                        groups.setdefault(tuple(sorted(
                            (k, str(v)) for k, v in parents.items())),
                            (parents, set()))[1].add(str(value))
            labels = {}
            for parents, (values, wanted) in groups.items():
                for value, label in lov.labels(wanted, values, request).items():
                    labels[parents, value] = label
            cache[key] = (lov, labels)
        return cache[key]

    def to_representation(self, value):
        if value in (None, ''):
            return None
        lov, labels = self._labels()
        parents = tuple(sorted((k, str(v)) for k, v in self._parents_of(
            lov, self._gt_instance).items()))
        return {'id': value, 'text': labels.get((parents, str(value)), str(value))}

    # -- writing ---------------------------------------------------------------------

    def run_validation(self, data=serializers.empty):
        if data == '' and (self.allow_blank or self.allow_null):
            return '' if self.allow_blank else None
        return super().run_validation(data)

    def validate_empty_values(self, data):
        # A PATCH that changes a parent alone: what it leaves has to be of it.
        if data is serializers.empty and getattr(self.root, 'partial', False):
            instance = self._instance()
            current = getattr(instance, self.source, None) \
                if instance is not None else None
            if current not in (None, ''):
                lov = self.get_lov()
                parents = self._parents_sent(lov, instance)
                if self._parents_changed(lov, instance, parents):
                    self.to_internal_value(current)
        return super().validate_empty_values(data)

    def _parents_sent(self, lov, instance):
        """``{parameter: value}`` the row will have."""
        sent = getattr(self.parent, 'initial_data', None) or {}
        kept = getattr(self.parent, '_gt_effective', None) or {}
        parents = {}
        for param in lov.depends_on:
            name = self.lov_parents.get(param, param)
            if name in kept:  # a rule does not take what was sent
                parents[param] = kept[name]
            elif hasattr(sent, 'get') and name in sent and not self._keeps(
                    instance, name):
                parents[param] = _plain(sent.get(name))
            else:
                parents[param] = _plain(getattr(instance, name, None))
        return parents

    def _keeps(self, instance, name):
        """Whether ``instance`` keeps its ``name`` whatever is sent: the serializer
        does not write it (a hidden or a read only field)."""
        field = self.parent.fields.get(name)
        return instance is not None and hasattr(instance, name) and (
            field is None or field.read_only)

    def _parents_changed(self, lov, instance, parents):
        return any(_text(value) != _text(self._parents_of(lov, instance)[param])
                   for param, value in parents.items())

    def _instance(self):
        instance = getattr(self.parent, 'instance', None)
        return None if hasattr(instance, '__iter__') and not hasattr(
            instance, '_meta') else instance

    def to_internal_value(self, data):
        if isinstance(data, dict):
            data = data.get('id')
        if isinstance(data, (dict, list, bool)) or data is None or data == '':
            self.refuse(data)
        instance = self._instance()
        current = getattr(instance, self.source, None) if instance is not None else None
        lov = self.get_lov()
        request = self.context.get('request')
        parents = self._parents_sent(lov, instance)
        if self.keep_current and current not in (None, '') and \
                str(current) == str(data) and \
                not self._parents_changed(lov, instance, parents):
            return current
        try:
            allowed = (request is None or lov.has_permission(request)) and \
                lov.contains(data, parents, request)
        except LookupError:  # the data source of the LOV is not there
            allowed = False
        if not allowed:
            self.refuse(data)
        if self.coerce is None:
            return str(data)
        try:
            return self.coerce(data)
        except INVALID_VALUE_ERRORS:
            self.refuse(data)

    def refuse(self, value):
        raise serializers.ValidationError(
            self.error_messages['invalid_choice'] % {'value': value}, 'invalid_choice')


def _text(value):
    return '' if value is None else str(value)


def _plain(value):
    """A parent's value as the LOV takes it: the pk of a relation."""
    if hasattr(value, 'pk'):
        return value.pk
    if isinstance(value, dict):
        return value.get('id')
    if isinstance(value, (list, tuple)):
        return ','.join(str(_plain(item)) for item in value)
    return value
