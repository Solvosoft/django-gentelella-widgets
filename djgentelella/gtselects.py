from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from rest_framework.authentication import SessionAuthentication

from djgentelella.groute import register_lookups
from djgentelella.permission_management import AnyPermissionByAction
from djgentelella.views.select2autocomplete import BaseSelect2View

User = get_user_model()


class PermissionManagerLookup(BaseSelect2View):
    """The users and groups of the permissions modal: for who manages
    permissions, or may change them."""

    authentication_classes = (SessionAuthentication,)
    permission_classes = (AnyPermissionByAction,)


@register_lookups(prefix='userbase', basename='userbase')
class User(PermissionManagerLookup):
    """Lookup of users, for those who may manage permissions."""

    model = User
    fields = ['username']
    perms = {'list': ['auth.change_user', 'djgentelella.can_manage_permissions']}


@register_lookups(prefix='groupbase', basename='groupbase')
class Group(PermissionManagerLookup):
    """Lookup of groups, for those who may manage permissions."""

    model = Group
    fields = ['name']
    perms = {'list': ['auth.change_group', 'djgentelella.can_manage_permissions']}
