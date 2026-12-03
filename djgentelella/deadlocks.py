"""Try a write again when the database chose it as the victim of a deadlock."""

import functools

from django.db import OperationalError, connection

#: MySQL/MariaDB 1213 and PostgreSQL 40P01: nothing was written, try again.
MYSQL_DEADLOCK, POSTGRES_DEADLOCK = 1213, '40P01'
ATTEMPTS = 4


def is_deadlock(error):
    """Whether a database error is a deadlock (MySQL or PostgreSQL)."""
    cause = error.__cause__
    return (bool(error.args) and error.args[0] == MYSQL_DEADLOCK) or \
        POSTGRES_DEADLOCK in (getattr(cause, 'sqlstate', None),
                              getattr(cause, 'pgcode', None))


def retry_on_deadlock(function):
    """A decorator: the function runs again, :data:`ATTEMPTS` times at most.
    Inside a transaction the deadlock rolled all of it back, so it is raised
    for whoever opened it."""

    @functools.wraps(function)
    def wrapper(*args, **kwargs):
        for attempt in range(1, ATTEMPTS + 1):
            try:
                return function(*args, **kwargs)
            except OperationalError as error:
                if attempt == ATTEMPTS or connection.in_atomic_block \
                        or not is_deadlock(error):
                    raise
    return wrapper
