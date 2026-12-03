from django import template
from django.contrib.auth.models import Permission
from django.urls import reverse
from django.utils.http import urlencode

from djgentelella.models import PermissionsCategoryManagement

register = template.Library()


@register.simple_tag
def get_page_name(val):
    """The URL that lists the permissions of the page ``val``."""
    url = reverse('permissionsmanagement-list')
    parameters = {
        'urlname': val,
        'option': 1
    }
    p = urlencode(parameters)
    return url + '?' + p


@register.simple_tag
def validate_context(val):
    """The permissions registered for the URL names of ``val``, separated by commas."""
    perms = PermissionsCategoryManagement.objects.filter(url_name__in=val.split(','))
    return perms


@register.simple_tag
def get_or_create_permission_context(val, app, perms_code, names, category):
    """Register, if they are not, the permissions of the URL names given. The three
    lists are separated by commas and go in step."""
    permissions = []
    for urlname, codename, name in zip(val.split(','), perms_code.split(','),
                                       names.split(','), strict=False):
        permissions.append(
            {'urlname': urlname, 'app': app, 'codename': codename, 'name': name})
    for instance in permissions:
        pk_perm = Permission.objects.filter(
            codename=instance['codename'],
            content_type__app_label=app)
        if pk_perm.exists():
            PermissionsCategoryManagement.objects.get_or_create(
                url_name=instance['urlname'], permission=pk_perm.first(),
                defaults={
                    'name': instance['name'],
                    'category': category,
                })
    return ''


@register.simple_tag(takes_context=True)
def define_urlname_action(context, val):
    """Add a URL name to those whose permissions the page manages."""
    if not hasattr(context['request'], 'urlnamecontext'):
        context['request'].urlnamecontext = []
    context['request'].urlnamecontext.append(val)
    return ''


@register.simple_tag(takes_context=True)
def get_urlname_action(context):
    """The URL names of :func:`define_urlname_action`, separated by commas."""
    value = getattr(context['request'], 'urlnamecontext', [])
    result = ''
    if value:
        result = ','.join(value)

    return result
