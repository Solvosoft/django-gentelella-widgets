"""The authentication backend of :mod:`djgentelella.scoped`, apart because it imports
the models of ``django.contrib.auth``."""

from asgiref.sync import sync_to_async
from django.contrib.auth.backends import BaseBackend, ModelBackend
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied

from djgentelella.scoped import decide, permission_providers


class ScopePermissionBackend(BaseBackend):
    """Asks the providers; goes first in ``AUTHENTICATION_BACKENDS``. It
    authenticates nobody, but a session may name it (``force_login``)."""

    def get_user(self, user_id):
        return ModelBackend().get_user(user_id)

    def has_perm(self, user_obj, perm, obj=None):
        if not user_obj.is_active or user_obj.is_anonymous:
            return False
        found = decide(user_obj, perm, obj)
        if found is False:
            raise PermissionDenied  # Django does not ask the other backends
        return bool(found)

    def has_module_perms(self, user_obj, app_label):
        """Some permission of the app, as each is decided: the menu of the admin."""
        if not user_obj.is_active or user_obj.is_anonymous or \
                not permission_providers():
            return False
        codenames = Permission.objects.filter(
            content_type__app_label=app_label).values_list('codename', flat=True)
        if any(user_obj.has_perm('%s.%s' % (app_label, codename))
               for codename in codenames):
            return True
        raise PermissionDenied

    # BaseBackend's read the permissions of the user and no has_perm().
    async def ahas_perm(self, user_obj, perm, obj=None):
        return await sync_to_async(self.has_perm)(user_obj, perm, obj)

    async def ahas_module_perms(self, user_obj, app_label):
        return await sync_to_async(self.has_module_perms)(user_obj, app_label)
