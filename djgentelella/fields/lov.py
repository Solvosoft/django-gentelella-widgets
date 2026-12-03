import weakref

from django import forms
from django.core.exceptions import ValidationError
from django.db.models import Model
from django.utils.translation import gettext_lazy as _

from djgentelella.lov import CODE_ONLY, form_lov
from djgentelella.widgets.lov import LOVSelect, LOVSelectMultiple


def _parent_value(value):
    if isinstance(value, Model):
        return value.pk
    if isinstance(value, (list, tuple)):
        return ','.join(str(_parent_value(item)) for item in value)
    return value


class LOVFieldMixin:
    """What the form fields over a list of values share."""

    default_error_messages = {
        'invalid_choice': _('Select a valid choice. %(value)s is not one of the '
                            'available choices.'),
    }
    widget_class = LOVSelect

    def __init__(self, lov=None, *, parents=None, coerce=None, widget=None,
                 site=CODE_ONLY, keep_current=False, **kwargs):
        """``lov`` is the name of the LOV; ``parents`` maps a parameter of the
        LOV to the form field that holds it when the names differ.

        Without ``lov`` (a class in ``Meta.field_classes``) both are those of
        the ``widget``. The LOV is the one of the Site of ``form.request``, else
        of ``site`` -- by default, only the LOVs in code --; one that is gone
        leaves a Site's field without options. With ``keep_current`` the initial
        value is accepted even when the LOV has it no more."""
        if lov is None:
            if isinstance(widget, type) or not getattr(widget, 'lov', None):
                raise TypeError('%s needs the name of a LOV, or a widget with one'
                                % type(self).__name__)
            lov, parents = widget.lov, parents or widget.parents
        # What a model field gives the form field of its own class.
        for name in ('max_length', 'min_value', 'max_value', 'strip', 'empty_value'):
            kwargs.pop(name, None)
        self.site = site
        self.keep_current = keep_current
        self.name = None
        self.lov_name = lov
        self.parents = dict(parents or {})
        self.coerce = coerce
        if widget is None:
            widget = self.widget_class(lov, parents=self.parents)
        elif isinstance(widget, type):
            widget = widget(lov, parents=self.parents)
        self._form_ref = None
        super().__init__(widget=widget, **kwargs)

    @property
    def lov(self):
        form = self._form()
        return form_lov(self.lov_name, getattr(form, 'request', None),
                        getattr(form, 'gt_site', self.site))

    def get_bound_field(self, form, field_name):
        # Every form deep-copies its fields, so this state is per form.
        self._form_ref = weakref.ref(form)
        self.name = field_name
        self.widget.lov_site = getattr(form, 'gt_site', self.site)
        self.widget.lov_prefix = form.prefix or ''
        self.widget.lov_parent_values = self.parent_values()
        self.widget.lov_request = getattr(form, 'request', None)
        return super().get_bound_field(form, field_name)

    def _form(self):
        return self._form_ref() if self._form_ref is not None else None

    def parent_values(self):
        """``{lov parameter: value}`` from the data (or initial) of the form."""
        form = self._form()
        values = {}
        if form is None:
            return values
        for param in self.lov.depends_on:
            name = self.parents.get(param, param)
            if form.is_bound and name in (getattr(form, '_gt_effective', None) or {}):
                # A rule does not take what was sent.
                value = form._gt_effective[name]
            elif form.is_bound:
                field = form.fields.get(name)
                key = form.add_prefix(name)
                if field is not None:
                    value = field.widget.value_from_datadict(
                        form.data, form.files, key)
                else:
                    row = getattr(form, 'instance', None)
                    # What the form does not write, its row keeps.
                    value = getattr(row, name) if getattr(row, 'pk', None) \
                        is not None and hasattr(row, name) else form.data.get(key)
            else:
                field = form.fields.get(name)
                value = (form.get_initial_for_field(field, name)
                         if field is not None else form.initial.get(name))
            values[param] = _parent_value(value)
        return values

    def parents_changed(self):
        """Whether a parent has another value than the one of the form."""
        form = self._form()
        values = self.parent_values()
        for param, value in values.items():
            name = self.parents.get(param, param)
            if name not in form.fields:
                continue
            before = _parent_value(form.get_initial_for_field(form.fields[name], name))
            if ('' if before is None else str(before)) != (
                    '' if value is None else str(value)):
                return True
        return False

    def valid_value(self, value):
        form = self._form()
        if self.keep_current and form is not None and self.name:
            initial = form.get_initial_for_field(self, self.name)
            if initial not in (None, '') and \
                    str(_parent_value(initial)) == str(value) and \
                    not self.parents_changed():
                return True
        try:
            return self.lov.contains(value, self.parent_values(),
                                     getattr(form, 'request', None))
        except LookupError:  # the data source of the LOV is not there
            return False

    def _coerce(self, value):
        if self.coerce is None or value in ('', None):
            return value
        try:
            return self.coerce(value)
        except (ValueError, TypeError, ValidationError) as exc:
            raise ValidationError(self.error_messages['invalid_choice'],
                                  code='invalid_choice',
                                  params={'value': value}) from exc


class LOVChoiceField(LOVFieldMixin, forms.Field):
    """A value of the LOV ``lov``, checked against the LOV computed with the
    parent values that came with the form: a canton that does not belong to
    the chosen province is rejected."""

    def to_python(self, value):
        if value in self.empty_values:
            return ''
        return str(value)

    def validate(self, value):
        super().validate(value)
        if value and not self.valid_value(value):
            raise ValidationError(self.error_messages['invalid_choice'],
                                  code='invalid_choice', params={'value': value})

    def clean(self, value):
        return self._coerce(super().clean(value))


class LOVIntegerChoiceField(LOVChoiceField):
    """The same for an integer field of a model: the value as an ``int``, and
    ``None`` when it is empty."""

    def __init__(self, *args, **kwargs):
        kwargs.setdefault('coerce', int)
        super().__init__(*args, **kwargs)

    def clean(self, value):
        value = super().clean(value)
        return None if value == '' else value


class LOVMultipleChoiceField(LOVFieldMixin, forms.Field):
    """Several values of a list of values."""

    widget_class = LOVSelectMultiple
    default_error_messages = {
        'invalid_list': _('Enter a list of values.'),
    }

    def to_python(self, value):
        if not value:
            return []
        if not isinstance(value, (list, tuple)):
            raise ValidationError(self.error_messages['invalid_list'],
                                  code='invalid_list')
        return [str(item) for item in value]

    def validate(self, value):
        if self.required and not value:
            raise ValidationError(self.error_messages['required'], code='required')
        for item in value:
            if not self.valid_value(item):
                raise ValidationError(self.error_messages['invalid_choice'],
                                      code='invalid_choice', params={'value': item})

    def clean(self, value):
        return [self._coerce(item) for item in super().clean(value)]

    def has_changed(self, initial, data):
        initial = [str(item) for item in initial or []]
        data = [str(item) for item in data or []]
        return set(initial) != set(data)
