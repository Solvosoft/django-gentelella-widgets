from django import template

from djgentelella.widgets.core import DateFormatConverter

register = template.Library()


class DateConverter(DateFormatConverter):
    """The date format of the active language, for JavaScript."""

    format_key = 'DATE_INPUT_FORMATS'


class DateTimeConverter(DateFormatConverter):
    """The date and time format of the active language, for JavaScript."""

    format_key = 'DATETIME_INPUT_FORMATS'


@register.simple_tag
def get_date_format():
    """The date format of the active language, as moment.js writes it."""
    return DateConverter().get_format_js()


@register.simple_tag
def get_datetime_format():
    """The date and time format of the active language, as moment.js writes it."""
    return DateTimeConverter().get_format_js()
