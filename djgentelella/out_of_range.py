"""Whether a query failed for a number the database or its driver cannot hold."""

from decimal import InvalidOperation

from django.db import DataError, IntegrityError

#: MySQL/MariaDB 1690: Django makes it an IntegrityError.
MYSQL_OUT_OF_RANGE = 1690


def is_out_of_range(error):
    """Whether ``error`` is a value out of range, in any database. Any other
    ``IntegrityError`` is not."""
    if isinstance(error, IntegrityError):
        return bool(error.args) and error.args[0] == MYSQL_OUT_OF_RANGE
    return isinstance(error, (DataError, OverflowError, InvalidOperation))
