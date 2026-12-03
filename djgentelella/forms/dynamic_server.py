"""Dynamic actions on the server (:mod:`djgentelella.forms.dynamic`): what the
rules of a form say of each field with the values sent.

A form that declares ``dynamic_actions_server = True`` -- those of a design
always do -- and a serializer with :class:`DynamicActionsSerializerMixin`:

* take as required what a rule requires;
* drop what was sent for a field that is hidden or disabled, which keeps the
  value of the instance (or the initial one; empty with ``"clear"``) and is not
  asked for even when it is required otherwise.

A condition reads the value a field will have: that of a hidden field is the one
it keeps, so a branch is not forced with a field nobody sees. A rule about a field
the form does not have -- a column hidden from the request -- is left out whole.
It is not authorization: a field someone may not see is not in their form.
"""

from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db.models import BooleanField, Model, QuerySet
from django.utils.translation import gettext as _
from rest_framework import serializers

from djgentelella.forms.dynamic import CONDITIONS, When

#: How many times the rules are run until their states settle.
MAX_PASSES = 10
_INVERSE = {'show': 'hide', 'hide': 'show', 'enable': 'disable', 'disable': 'enable',
            'require': 'unrequire'}


def plain(value):
    """``value`` as the browser has it: a relation is its pk."""
    if isinstance(value, Model):
        return value.pk
    if isinstance(value, dict):
        return value.get('id')
    if isinstance(value, (list, tuple, set, QuerySet)):
        return [plain(item) for item in value]
    return value


def _equals(expected, value):
    if isinstance(value, list):
        return str(expected) in [str(item) for item in value]
    if isinstance(value, bool):
        if isinstance(expected, bool):
            return value is expected
        return str(value).lower() == str(expected).lower()
    if isinstance(expected, bool) and str(value).lower() in ('true', 'false'):
        return str(value).lower() == str(expected).lower()
    if isinstance(value, (Decimal, float)) and not isinstance(expected, bool):
        # 9.00 is 9: the field reads it with its decimals.
        return _number(value) is not None and _number(value) == _number(expected)
    return str('' if value is None else value) == str(
        '' if expected is None else expected)


def _number(value):
    if value in (None, '') or isinstance(value, (bool, list)):
        return None
    text = str(value).strip()
    if '.' not in text:
        text = text.replace(',', '.')
    try:
        number = Decimal(text)
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


def condition_holds(trigger, expected, value):
    """The condition of a rule for one value, as ``dynamic_actions.js``."""
    if trigger == 'equals':
        return _equals(expected, value)
    if trigger == 'not_equals':
        return not _equals(expected, value)
    if trigger == 'in':
        return any(_equals(item, value) for item in expected or [])
    if trigger in ('gt', 'lt'):
        number, limit = _number(value), _number(expected)
        if number is None or limit is None:
            return False
        return number > limit if trigger == 'gt' else number < limit
    if trigger == 'is_empty':
        return value is None or value is False or value == '' or value == []
    if trigger == 'is_checked':
        return value is True or isinstance(value, list) and bool(value)
    return False


def field_states(rules, values, kept, names, every=None):
    """``{field: {'hidden', 'disabled', 'required', 'clear'}}`` of the fields
    the rules -- dicts, as the browser gets them -- say something of.

    ``values`` are what was sent and ``kept`` what each field keeps when it is
    not taken; ``names``, the fields there are (``every``: those of ``"*"``). The
    last rule wins, as in the browser.
    """
    names = list(names)
    states = {}
    for _pass in range(MAX_PASSES):
        found = {}

        def value_of(name):
            state = states.get(name) or {}  # noqa: B023 -- called in this pass
            if state.get('hidden') or state.get('disabled'):
                return None if state.get('clear') else plain(kept.get(name))
            return plain(values.get(name))

        for rule in rules:
            if rule['trigger'] not in CONDITIONS or any(
                    name not in names for name in rule['when']):
                continue
            holds = all(condition_holds(rule['trigger'], rule.get('value'),
                                        value_of(name)) for name in rule['when'])
            actions = [item for item in rule['actions'] if item['action'] in _INVERSE]
            for item in actions if holds else reversed(actions):
                action = item['action'] if holds else _INVERSE[item['action']]
                fields = item.get('fields') or []
                if '*' in fields:
                    fields = [name for name in (names if every is None else every)
                              if name not in rule['when']]
                for name in fields:
                    if name in names:
                        _apply(found.setdefault(name, {}), action,
                               bool(holds and item.get('clear')))
        if found == states:
            break
        states = found
    return states


def _apply(state, action, clear):
    if action in ('show', 'hide'):
        state['hidden'] = action == 'hide'
        state['clear'] = clear and action == 'hide'
    elif action in ('enable', 'disable'):
        state['disabled'] = action == 'disable'
    else:
        state['required'] = action == 'require'


def dropped(state):
    """Whether a field in this state is not taken from what was sent."""
    return bool(state.get('hidden') or state.get('disabled'))


def rules_data(rules, names):
    """The rules as dicts: ``When`` objects or dicts already."""
    return [rule.data() if isinstance(rule, When) else rule for rule in rules or ()]


class DynamicActionsFormMixin:
    """The rules of a form checked when it is validated
    (``dynamic_actions_server``). ``GTForm`` has it."""

    dynamic_actions_server = False

    def full_clean(self):
        self._gt_changed, self._gt_cleared = {}, []
        try:
            return super().full_clean()
        finally:
            # Also after the model was validated: what is not taken is not
            # asked for there either. The form is drawn as it was.
            for name, (disabled, required) in self._gt_changed.items():
                self.fields[name].disabled = disabled
                self.fields[name].required = required

    def _clean_fields(self):
        if not self.dynamic_actions_server:
            return super()._clean_fields()
        rules = rules_data(self.get_dynamic_actions(), self.fields)
        values, kept = {}, {}
        for name, field in self.fields.items():
            kept[name] = self.get_initial_for_field(field, name)
            values[name] = kept[name] if field.disabled else \
                field.widget.value_from_datadict(
                    self.data, self.files, self.add_prefix(name))
        states = field_states(rules, values, kept, self.fields,
                              wild(self.fields, self.fields))
        self._gt_effective = effective(states, kept)
        for name, state in states.items():
            field = self.fields[name]
            self._gt_changed[name] = (field.disabled, field.required)
            if dropped(state):
                field.disabled, field.required = True, False
            elif state.get('required'):
                field.required = True
        super()._clean_fields()
        self._gt_cleared = [name for name, state in states.items()
                            if dropped(state) and state.get('clear')]
        for name, state in states.items():
            if dropped(state):
                self._keep(name, state)

    def _keep(self, name, state):
        field = self.fields[name]
        if state.get('clear'):
            self.errors.pop(name, None)
            try:
                self.cleaned_data[name] = field.clean(
                    [] if isinstance(self.cleaned_data.get(name), (list, QuerySet))
                    else '')
            except ValidationError:
                self.cleaned_data[name] = None
        model = getattr(getattr(self, '_meta', None), 'model', None)
        if state.get('clear') and self.cleaned_data.get(name, '') is None:
            self.cleaned_data[name] = emptied(model, name)
        error = missing_value(model, name, self.cleaned_data.get(name)) \
            if name in self.cleaned_data else None
        if error:
            self.add_error(None, error)

    def _post_clean(self):
        # construct_instance() leaves a field with a default that was not sent as
        # it is: one that was cleared would keep its value.
        options = getattr(self, '_meta', None)
        for name in getattr(self, '_gt_cleared', ()):
            field = model_field(getattr(options, 'model', None), name)
            if field is None or field.many_to_many or not field.has_default() or \
                    name not in self.cleaned_data or \
                    options.fields is not None and name not in options.fields or \
                    options.exclude is not None and name in options.exclude:
                continue
            if self.cleaned_data[name] is not None or field.null:
                field.save_form_data(self.instance, self.cleaned_data[name])
        super()._post_clean()


def model_field(model, name):
    """The concrete field ``name`` of ``model``, or None."""
    try:
        field = model._meta.get_field(name)
    except Exception:  # noqa: BLE001 -- no model, or not a field of it
        return None
    return field if field.concrete else None


def emptied(model, name):
    """What the column has once ``name`` is cleared: its default, when it takes
    neither NULL nor an empty text."""
    field = model_field(model, name)
    if field is None or field.null or field.many_to_many:
        return None
    if field.empty_strings_allowed:
        return ''
    if isinstance(field, BooleanField):
        return False
    return field.get_default() if field.has_default() else None


def missing_value(model, name, value):
    """Why a field that is not taken cannot be left with ``value``, or None."""
    if model is None or value not in (None, ''):
        return None
    try:
        field = model._meta.get_field(name)
    except Exception:  # noqa: BLE001 -- not a field of the model
        return None
    if field.null or field.has_default() or not field.concrete or \
            field.many_to_many or field.empty_strings_allowed and \
            field.blank:
        return None
    return _('%(field)s has no value, and its field is not available.') % {
        'field': field.verbose_name}


class DynamicActionsSerializerMixin:
    """The same for a serializer: ``dynamic_actions`` are the rules, as ``When``
    objects or dicts. Goes before ``ModelSerializer``."""

    dynamic_actions = ()

    def to_internal_value(self, data):
        rules = rules_data(self.dynamic_actions, self.fields)
        names = [name for name, field in self.fields.items() if not field.read_only]
        if not rules or not hasattr(data, 'get'):
            return super().to_internal_value(data)
        instance = self.instance
        kept, sent, values = {}, {}, {}
        for name in names:
            field = self.fields[name]
            if instance is not None:
                current = getattr(instance, field.source, None)
                # A many-to-many: its manager.
                kept[name] = list(current.all()) if hasattr(current, 'all') \
                    else current
            else:
                kept[name] = _default_of(self, field)
            sent[name] = _sent(field, data, name) if name in data else (
                kept.get(name) if self.partial else None)
            values[name] = sent[name]
            if name not in data:
                # A rule sees what it will have: what DRF takes for it in a form
                # (False, an unticked box), or what it keeps.
                found = field.get_value(data)
                values[name] = kept.get(name) if found is serializers.empty else found
        for name in {name for rule in rules for name in rule['when']} & set(names):
            # As the field reads it: "true" and 1 are True.
            values[name] = _read(self.fields[name], values[name])
        states = field_states(rules, values, kept, names, wild(self.fields, names))
        self._gt_effective = effective(states, kept)
        taken = data.copy()
        before, errors = {}, {}
        for name, state in states.items():
            field = self.fields[name]
            before[name] = field.required
            if dropped(state):
                taken.pop(name, None)
                field.required = False
            elif state.get('required'):
                value = plain(_read(field, sent.get(name)))
                if value in (None, '') or value == [] or \
                        isinstance(field, serializers.BooleanField) and not value:
                    errors[name] = [_('This field is required.')]
        if errors:
            raise serializers.ValidationError(errors)
        try:
            found = super().to_internal_value(taken)
        finally:
            for name, required in before.items():
                self.fields[name].required = required
        model = getattr(getattr(self, 'Meta', None), 'model', None)
        for name, state in states.items():
            if not dropped(state):
                continue
            field = self.fields[name]
            if state.get('clear'):
                found[field.source] = _empty(model, field)
            else:
                # Nor what DRF takes for one that was not sent.
                found.pop(field.source, None)
            value = found.get(field.source) if state.get('clear') or instance is None \
                else kept.get(name)
            error = missing_value(model, field.source, plain(value))
            if error:
                raise serializers.ValidationError({'non_field_errors': [error]})
        return found


def _sent(field, data, name):
    """The raw value of ``name``: all of them for a field of many in a form."""
    if hasattr(data, 'getlist') and isinstance(field, (
            serializers.ManyRelatedField, serializers.ListField,
            serializers.MultipleChoiceField)):
        return data.getlist(name)
    return data.get(name)


def _read(field, value):
    """``value`` as ``field`` reads it, or as it is when it does not."""
    if value is None or value == '':
        return value
    if isinstance(field, serializers.CharField) and isinstance(value, str):
        return value.strip() if field.trim_whitespace else value
    if not isinstance(field, (
            serializers.BooleanField, serializers.IntegerField, serializers.FloatField,
            serializers.DecimalField, serializers.ChoiceField,
            serializers.RelatedField)):
        return value
    try:
        return plain(field.to_internal_value(value))
    except Exception:  # noqa: BLE001 -- it is refused where the field is validated
        return value


def _default_of(serializer, field):
    """What a new row has when ``field`` is not taken."""
    if field.default is not serializers.empty:
        return None if callable(field.default) else field.default
    model = getattr(getattr(serializer, 'Meta', None), 'model', None)
    try:
        found = model._meta.get_field(field.source)
        return found.get_default() if found.has_default() else None
    except Exception:  # noqa: BLE001 -- not a field of the model
        return None


def effective(states, kept):
    """``{field: value}`` of what is not taken: what each will have."""
    return {name: None if state.get('clear') else plain(kept.get(name))
            for name, state in states.items() if dropped(state)}


def wild(fields, names):
    """What ``"*"`` is: not the hidden inputs, as in the browser."""
    return [name for name in names
            if not getattr(getattr(fields[name], 'widget', None), 'is_hidden', False)
            and not isinstance(fields[name], serializers.HiddenField)]


def _empty(model, field):
    if isinstance(field, (serializers.ManyRelatedField, serializers.ListSerializer)):
        return []
    return emptied(model, field.source)


# -- rules as data --------------------------------------------------------------------

#: What the rules of a document may do.
DOCUMENT_ACTIONS = ('show', 'hide', 'enable', 'disable', 'require', 'set_value',
                    'refresh')
MAX_RULES, MAX_ACTIONS = 50, 20

_SCALAR = {'type': ['string', 'number', 'boolean', 'null']}
RULES_SCHEMA = {
    'type': 'array', 'maxItems': MAX_RULES, 'x-widget': 'dynamic-actions',
    'items': {
        'type': 'object', 'required': ['when', 'trigger', 'actions'],
        'additionalProperties': False,
        'properties': {
            'when': {'type': 'array', 'maxItems': 10,
                     'items': {'type': 'string', 'minLength': 1}},
            'trigger': {'enum': ['changes', 'on_load', *CONDITIONS]},
            'value': {},
            'actions': {
                'type': 'array', 'minItems': 1, 'maxItems': MAX_ACTIONS,
                'items': {
                    'type': 'object', 'required': ['action', 'fields'],
                    'additionalProperties': False,
                    'properties': {
                        'action': {'enum': list(DOCUMENT_ACTIONS)},
                        'fields': {'type': 'array', 'minItems': 1,
                                   'items': {'type': 'string', 'minLength': 1}},
                        'value': _SCALAR,
                        'from': {'type': 'string', 'minLength': 1},
                        'clear': {'type': 'boolean'},
                    }}},
        },
    },
}


def rule_errors(rules, names, clearable=None):
    """``[(path, message)]`` of rules as data (already of
    :data:`RULES_SCHEMA`) over the fields ``names``. ``clearable(name)`` says
    whether a field may be emptied."""
    errors = []
    edges = {}
    for index, rule in enumerate(rules):
        path = '[%d]' % index
        for name in rule['when']:
            if name not in names:
                errors.append((path + '.when', _('%r is not a field of this form')
                               % (name,)))
        try:
            When.from_data(rule)
        except (TypeError, ValueError) as error:
            errors.append((path, str(error)))
            continue
        hidden = {name for item in rule['actions'] if item['action'] in (
            'hide', 'disable') for name in item['fields']}
        for position, item in enumerate(rule['actions']):
            where = '%s.actions[%d]' % (path, position)
            for name in item['fields'] + ([item['from']] if 'from' in item else []):
                if name != '*' and name not in names:
                    errors.append((where, _('%r is not a field of this form')
                                   % (name,)))
            if item['action'] == 'require' and hidden & set(item['fields']):
                errors.append((where, _('a field the rule hides or disables cannot '
                                        'be required by it')))
            if item.get('clear'):
                if item['action'] != 'hide' or '*' in item['fields']:
                    errors.append((where, _('"clear" goes with "hide" and its '
                                            'fields')))
                elif clearable is not None:
                    errors.extend((where, _('%r cannot be emptied') % (name,))
                                  for name in item['fields']
                                  if name in names and not clearable(name))
            if item['action'] == 'set_value':
                for source in rule['when']:
                    edges.setdefault(source, set()).update(item['fields'])
    if _has_cycle(edges):
        errors.append(('', _('the "set_value" actions make a cycle')))
    return errors


def _has_cycle(edges):
    done, path = set(), []

    def visit(name):
        if name in path:
            return True
        if name in done:
            return False
        path.append(name)
        found = any(visit(other) for other in edges.get(name, ()))
        path.pop()
        done.add(name)
        return found

    return any(visit(name) for name in list(edges))
