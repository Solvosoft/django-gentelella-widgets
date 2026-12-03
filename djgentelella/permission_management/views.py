from django.contrib.auth.decorators import permission_required, user_passes_test
from django.http import Http404, JsonResponse
from django.template.loader import render_to_string

from djgentelella.permission_management.forms import (
    FilterPermCategoryForm,
    PermCategoryManagementForm,
)
from djgentelella.permission_management.objinterface import ObjManager
from djgentelella.scoped import has_global_perm
from djgentelella.settings import Group, User

MANAGE = 'djgentelella.can_manage_permissions'


def manages_permissions(view):
    """What these pages give counts everywhere: the permission of a scope is not
    enough (:mod:`djgentelella.scoped`)."""
    return permission_required(MANAGE)(user_passes_test(
        lambda user: has_global_perm(user, MANAGE))(view))


@manages_permissions
def get_permission_list(request):
    """The permissions the pages of the request offer, as HTML."""
    response = {}
    form = FilterPermCategoryForm(request.GET)
    if form.is_valid():
        instance = ObjManager.get_class(request, form)
        categories = instance.get_permission_list()
        response['result'] = render_to_string(
            'gentelella/permission_management/permissionmanagement_list.html',
            {'categories': categories})
        return JsonResponse(response)
    else:
        response['message'] = 'Form data has errors, please try again'
        response['errors'] = form.errors
    return JsonResponse(response)


@manages_permissions
def save_permcategorymanagement(request):
    """Save the permissions of a user or a group."""
    response = {'result': 'error'}
    form = PermCategoryManagementForm(request.POST)
    if form.is_valid():
        instance = ObjManager.get_class(request, form)
        instance.update_permission()
        response['result'] = 'ok'
    else:
        response['message'] = 'Form data has errors, please try again'
        response['errors'] = form.errors
    return JsonResponse(response)


@manages_permissions
def get_permissions(request, pk):
    """The permissions the user or the group ``pk`` has."""
    form = FilterPermCategoryForm(request.GET)
    response = {}
    if form.is_valid():

        instance = ObjManager.get_class(request, form)
        try:
            response = {'result': instance.get_django_permissions(pk=pk)}
        except (User.DoesNotExist, Group.DoesNotExist) as exc:
            raise Http404 from exc
    else:
        response['message'] = 'Form data has errors, please try again'
        response['errors'] = form.errors
    return JsonResponse(response)
