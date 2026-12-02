"""Reading JSON that somebody else wrote."""

import json


def loads(text):
    """``json.loads``, with a document nested too deep to read as the
    ``ValueError`` of any other that is not valid: it is a ``RecursionError``
    from a depth that depends on the Python version."""
    try:
        return json.loads(text)
    except RecursionError:
        raise ValueError('The JSON is nested too deep.') from None
