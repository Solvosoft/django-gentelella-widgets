"""Form fields that validate on the server what the widgets of
:mod:`djgentelella.widgets.extras` draw in the browser."""

import logging
from collections import namedtuple
from decimal import Decimal

from django import forms
from django.core.exceptions import ValidationError
from django.utils.choices import flatten_choices
from django.utils.translation import gettext_lazy as _

from djgentelella.widgets.extras import (
    QuantityUnitInput,
    RangePairInput,
    StarRatingInput,
)

logger = logging.getLogger(__name__)

#: What :class:`QuantityUnitField` cleans to: ``base`` is what ``to_base`` gave.
Quantity = namedtuple('Quantity', ['amount', 'unit', 'base'])


class RatingField(forms.IntegerField):
    """An integer from 0 to ``stars`` (``StarRatingInput``). Empty is
    ``None``, or 0 with ``empty_value=0``."""

    def __init__(self, *, stars=5, readonly=False, empty_value=None, **kwargs):
        self.stars = int(stars)
        self.empty_value = empty_value
        kwargs.setdefault('widget', StarRatingInput(stars=self.stars,
                                                    readonly=readonly))
        kwargs['min_value'] = 0
        kwargs['max_value'] = self.stars
        super().__init__(**kwargs)

    def clean(self, value):
        # After validation: a required field must not take 0 for empty.
        value = super().clean(value)
        return self.empty_value if value is None else value


class RangePairField(forms.MultiValueField):
    """A ``(low, high)`` pair within ``min_value``..``max_value``
    (``RangePairInput``), where ``low <= high``.

    The values are integers, or decimals when ``decimal_places`` is given.
    """

    default_error_messages = {
        'order': _('The minimum cannot be greater than the maximum.'),
    }

    def __init__(self, *, min_value, max_value, step=None, decimal_places=None,
                 suffix='', **kwargs):
        if decimal_places is None:
            def make():
                return forms.IntegerField(min_value=min_value, max_value=max_value)
        else:
            def make():
                return forms.DecimalField(min_value=min_value, max_value=max_value,
                                          decimal_places=decimal_places)
        if step is None and decimal_places is not None:
            step = '0.' + '0' * (decimal_places - 1) + '1' if decimal_places else 1
        kwargs.setdefault('widget', RangePairInput(
            min_value=min_value, max_value=max_value, step=step, suffix=suffix))
        super().__init__(fields=(make(), make()), require_all_fields=True,
                         **kwargs)

    def compress(self, data_list):
        if not data_list or all(value is None for value in data_list):
            return None
        low, high = data_list
        if low is not None and high is not None and low > high:
            raise ValidationError(self.error_messages['order'], code='order')
        return (low, high)


class QuantityUnitField(forms.MultiValueField):
    """An amount and its unit (``QuantityUnitInput``): :class:`Quantity`, or ``None``.

    ``units`` are ``[(value, label)]`` or a callable that gives them, read by each
    form; a form sets its own (``self.fields['x'].units = ...``), and its limits too.
    A unit is compared as text and cleans to the value of the list. An amount with more
    decimals than ``decimal_places`` is an error: it is not rounded.
    ``to_base(amount, unit)`` converts to the unit everything is kept in:
    ``min_value`` and ``max_value`` limit what it gives -- without it, the amount --,
    and one that raises, or gives ``None``, is an error of the field.
    """

    default_error_messages = {
        'half': _('Write the quantity and its unit.'),
        'convert': _('This quantity cannot be converted.'),
        'min_value': _('It must be at least %(limit)s.'),
        'max_value': _('It must be at most %(limit)s.'),
    }

    def __init__(self, *, units, min_value=None, max_value=None, max_digits=None,
                 decimal_places=None, to_base=None, **kwargs):
        self.min_value, self.max_value, self.to_base = min_value, max_value, to_base
        amount = forms.DecimalField(max_digits=max_digits or 30,
                                    decimal_places=decimal_places, required=False)
        self._units = units
        unit = forms.ChoiceField(choices=self.with_empty(units), required=False)
        step = 'any' if decimal_places is None else str(Decimal(1).scaleb(
            -decimal_places))
        kwargs.setdefault('widget', QuantityUnitInput(
            step=step, min_value=min_value if to_base is None else None))
        super().__init__(fields=(amount, unit), require_all_fields=False, **kwargs)
        self.widget.choices = unit.choices

    @staticmethod
    def with_empty(units):
        def choices():
            found = list(units() if callable(units) else units)
            return found if len(found) == 1 else [('', '---------')] + found
        return choices

    @property
    def units(self):
        return self._units

    @units.setter
    def units(self, value):
        self._units = value
        self.fields[1].choices = self.with_empty(value)
        self.widget.choices = self.fields[1].choices

    def clean(self, value):
        found = super().clean(value)
        if found is None and self.required and not self.disabled:
            raise ValidationError(self.error_messages['required'], code='required')
        return found

    def compress(self, data_list):
        amount, unit = (list(data_list) + [None, None])[:2]
        if amount is None:
            # A list with only one unit always posts it.
            if unit and len(list(self.fields[1].choices)) > 1:
                raise ValidationError(self.error_messages['half'], code='half')
            return None
        if not unit:
            raise ValidationError(self.error_messages['half'], code='half')
        unit = next((value for value, _label in flatten_choices(self.fields[1].choices)
                     if str(value) == unit), unit)
        base = None
        if self.to_base is not None:
            try:
                base = self.to_base(amount, unit)
            except ValidationError:
                raise
            except Exception:
                logger.exception('to_base failed')
                base = None
            if base is None:
                raise ValidationError(self.error_messages['convert'], code='convert')
        compared = amount if base is None else base
        for code, limit, wrong in (
                ('min_value', self.min_value, lambda limit: compared < limit),
                ('max_value', self.max_value, lambda limit: compared > limit)):
            if limit is not None and wrong(limit):
                raise ValidationError(self.error_messages[code], code=code,
                                      params={'limit': limit})
        return Quantity(amount, unit, base)

    def has_changed(self, initial, data):
        if self.disabled:
            return False
        before = self.widget.decompress(initial)
        after = list(data or []) or [None, None]
        if before[0] is None and after[0] in (None, ''):
            return False
        return any(field.has_changed(old, new) for field, old, new
                   in zip(self.fields, before, after, strict=False))
