from django.core.exceptions import PermissionDenied
from rest_framework.permissions import BasePermission


def any_permission(user, perms, raise_exception=False):
    """Whether ``user`` has at least one of ``perms``."""
    for perm in perms:
        # First check if the user has the permission (even anon users)
        if user.has_perm(perm):
            return True
    if raise_exception:
        raise PermissionDenied
    return False


def all_permission(user, perms, raise_exception=False):
    """Whether ``user`` has all of ``perms``; ``False`` when there are none."""
    # First check if the user has the permission (even anon users)
    if perms and user.has_perms(perms):
        return True
    # In case the 403 handler should be called raise the exception
    if raise_exception:
        raise PermissionDenied
    # As the last resort, show the login form
    return False


class AllPermission(BasePermission):
    """DRF permission: all of ``perms``."""

    def __init__(self, perms):
        self.perms = perms
        super().__init__()

    def has_permission(self, request, view):
        return super().has_permission(request, view) and \
            all_permission(request.user, self.perms)


class AnyPermission(BasePermission):
    """DRF permission: at least one of ``perms``."""

    def __init__(self, perms):
        self.perms = perms
        super().__init__()

    def has_permission(self, request, view):
        return super().has_permission(request, view) and \
            any_permission(request.user, self.perms)


class AllPermissionByAction(BasePermission):
    """DRF permission: all those ``perms`` of the view names for the action."""

    #: It reads the ``perms`` of the view (system check djgentelella.W001).
    reads_perms = True

    def has_permission(self, request, view):
        action = getattr(view, 'action', None)
        perms_map = getattr(view, 'perms', {}) or {}

        if action is None:
            return False  # Generate error >= 403 instead of 500

        perms = perms_map.get(action)
        if perms is None:
            return False  # unmapped action => 403

        return super().has_permission(request, view) and \
            all_permission(request.user, perms)


class AnyPermissionByAction(BasePermission):
    """DRF permission: one of those ``perms`` of the view names for the action."""

    #: It reads the ``perms`` of the view (system check djgentelella.W001).
    reads_perms = True

    def has_permission(self, request, view):
        action = getattr(view, 'action', None)
        perms_map = getattr(view, 'perms', {}) or {}

        if action is None:
            return False

        perms = perms_map.get(action)
        if perms is None:
            return False

        return super().has_permission(request, view) and \
            any_permission(request.user, perms)


def get_actions_by_perms(user, actions_list):
    """Which of the actions ``user`` may run."""
    actions = {}
    for action, perms in actions_list.items():
        actions[action] = all_permission(user, perms)
    return actions
