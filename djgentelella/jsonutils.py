"""Reading JSON that somebody else wrote."""

import json
import math
from decimal import Decimal


def _refuse(text):
    raise ValueError('%s is not a JSON number.' % text)


def _finite(text):
    number = float(text)
    if not math.isfinite(number):
        _refuse(text)
    return number


def _text(value):
    if isinstance(value, Decimal) and not value.is_finite():
        _refuse(value)
    return str(value)


def loads(text):
    """``json.loads`` of what is JSON: ``NaN``, ``Infinity`` and a number out of
    range (``1e400``) are the ``ValueError`` of any other document that is not
    valid, and so is one nested too deep to read: it is a ``RecursionError`` from
    a depth that depends on the Python version."""
    try:
        return json.loads(text, parse_constant=_refuse, parse_float=_finite)
    except RecursionError:
        raise ValueError('The JSON is nested too deep.') from None


def encodable(data):
    """Whether ``data`` can be written as JSON in UTF-8: without lone surrogates
    nor numbers that are not finite, which a database or a file refuses."""
    try:
        json.dumps(data, default=_text, skipkeys=True, ensure_ascii=False,
                   allow_nan=False).encode()
    except (ValueError, RecursionError):  # UnicodeEncodeError is one
        return False
    return True
