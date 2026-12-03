from django.core.exceptions import PermissionDenied
from rest_framework.permissions import BasePermission


def any_permission(user, perms, raise_exception=False):
    for perm in perms:
        # First check if the user has the permission (even anon users)
        if user.has_perm(perm):
            return True
    if raise_exception:
        raise PermissionDenied
    return False


def all_permission(user, perms, raise_exception=False):
    # First check if the user has the permission (even anon users)
    if perms and user.has_perms(perms):
        return True
    # In case the 403 handler should be called raise the exception
    if raise_exception:
        raise PermissionDenied
    # As the last resort, show the login form
    return False


class AllPermission(BasePermission):
    def __init__(self, perms):
        self.perms = perms
        super().__init__()

    def has_permission(self, request, view):
        return super().has_permission(request, view) and \
            all_permission(request.user, self.perms)


class AnyPermission(BasePermission):
    def __init__(self, perms):
        self.perms = perms
        super().__init__()

    def has_permission(self, request, view):
        return super().has_permission(request, view) and \
            any_permission(request.user, self.perms)


class AllPermissionByAction(BasePermission):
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
    actions = {}
    for action, perms in actions_list.items():
        actions[action] = all_permission(user, perms)
    return actions
