"""Reading the body of a request."""

from decimal import InvalidOperation

from django.db import DataError
from django.utils.translation import gettext as _
from rest_framework.exceptions import ParseError, ValidationError
from rest_framework.parsers import JSONParser
from rest_framework.permissions import SAFE_METHODS


class SafeJSONParser(JSONParser):
    """DRF's ``JSONParser`` with a body nested too deep to read as a 400, as
    any other that is not valid: it lets the ``RecursionError`` out (a 500)."""

    def parse(self, stream, media_type=None, parser_context=None):
        try:
            return super().parse(stream, media_type, parser_context)
        except RecursionError:
            raise ParseError(_('The JSON is nested too deep.')) from None


class SafeParsersMixin:
    """A DRF view whose ``JSONParser`` -- the project's default or its own --
    is the :class:`SafeJSONParser`. Any other parser is left as it is."""

    def get_parsers(self):
        return [SafeJSONParser() if type(parser) is JSONParser else parser
                for parser in super().get_parsers()]

    def handle_exception(self, exc):
        if self.request.method in SAFE_METHODS and isinstance(
                exc, (DataError, OverflowError, InvalidOperation)):
            # A computed number the database cannot hold.
            exc = ValidationError({'detail': _('A value is out of range.')})
        return super().handle_exception(exc)
