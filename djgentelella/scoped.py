"""Permissions asked about one object."""


def has_object_perm(user, perm, obj):
    """Whether ``user`` has ``perm`` on ``obj``: everywhere, or on that object.

    ``ModelBackend`` says no to any permission asked with an object, so both
    questions are asked: object permission backends only add.
    """
    return user.has_perm(perm) or user.has_perm(perm, obj)


def has_object_perms(user, perms, obj):
    """:func:`has_object_perm` for each of ``perms``."""
    return all(has_object_perm(user, perm, obj) for perm in perms)
