"""System checks of djgentelella."""

from django.apps import apps
from django.conf import settings
from django.core import checks
from django.urls import get_resolver

from djgentelella.objectexport import ExportMixin


@checks.register(checks.Tags.compatibility)
def check_sites_installed(app_configs=None, **kwargs):
    """``django.contrib.sites`` is required since migration 0022_site_scoping.

    Menu items and settings have an optional foreign key to ``sites.Site``.
    Without the app, Django only reports an unknown related model; this says
    what to do.
    """
    if apps.is_installed('django.contrib.sites'):
        return []
    return [checks.Error(
        'djgentelella requires django.contrib.sites.',
        hint="Add 'django.contrib.sites' to INSTALLED_APPS and set SITE_ID; "
             'menus and settings are global unless a Site is given '
             '(see the djgentelella docs, sites).',
        id='djgentelella.E001',
    )]


def _permission_classes(view):
    """The permission classes of a DRF view: those inside ``A & B`` too, and
    instances as they are."""
    pending, found = list(getattr(view, 'permission_classes', None) or []), []
    while pending:
        item = pending.pop()
        operands = [getattr(item, name) for name in ('op1_class', 'op2_class')
                    if hasattr(item, name)]
        if operands:
            pending.extend(operands)
        else:
            found.append(item)
    return found


def _routed_views(patterns):
    """``(view class, actions)`` of the DRF views of the URLconf."""
    for pattern in patterns:
        if hasattr(pattern, 'url_patterns'):
            yield from _routed_views(pattern.url_patterns)
            continue
        callback = getattr(pattern, 'callback', None)
        view = getattr(callback, 'cls', None)
        if isinstance(view, type) and hasattr(view, 'permission_classes'):
            initkwargs = getattr(callback, 'initkwargs', None) or {}
            actions = getattr(callback, 'actions', None) or {}
            yield view, initkwargs, set(actions.values())


def _declares(perms):
    return any(perms.values()) if isinstance(perms, dict) else bool(perms)


@checks.register(checks.Tags.urls)
def check_view_perms(app_configs=None, **kwargs):
    """``perms`` that nothing reads protect nothing.

    A view with ``perms`` whose ``permission_classes`` do not read them (no
    ``reads_perms = True``) is W001; an ``@action`` of the project without an
    entry in ``perms``, which :class:`AllPermissionByAction` always refuses,
    is W002. An ``ExportMixin`` whose ``list()`` the project wrote, without its
    ``get_export_queryset()``, may export rows the list does not show: W005."""
    if not getattr(settings, 'ROOT_URLCONF', None):
        return []
    try:
        views = list(_routed_views(get_resolver().url_patterns))
    except Exception:  # noqa: BLE001 -- Django's own check says what is wrong
        return []
    found, routed = {}, {}
    for view, initkwargs, actions in views:
        classes = initkwargs.get('permission_classes', None)
        if classes is None:
            readers = _permission_classes(view)
        else:
            readers = _permission_classes(type('', (), {'permission_classes': classes}))
        perms = initkwargs.get('perms', getattr(view, 'perms', None))
        name = '%s.%s' % (view.__module__, view.__qualname__)
        if getattr(view, 'export_formats', ()) and 'export_filtered' in actions \
                and not view.list.__module__.startswith(('djgentelella.', 'rest_')) \
                and view.get_export_queryset is ExportMixin.get_export_queryset:
            found[name + ':export'] = checks.Warning(
                '%s writes its list(): the export does not call it.' % name,
                hint='Write get_export_queryset() with the same rows.',
                obj=view, id='djgentelella.W005')
        if not any(getattr(item, 'reads_perms', False) for item in readers):
            if _declares(perms):
                found[name] = checks.Warning(
                    '%s has perms that no permission class reads.' % name,
                    hint='Add AllPermissionByAction to permission_classes, or set '
                         'reads_perms = True on the class that reads them.',
                    obj=view, id='djgentelella.W001')
        elif isinstance(perms, dict) and not name.startswith('djgentelella.'):
            routed.setdefault(name, (view, set(), perms))[1].update(actions)
    for name, (view, actions, perms) in routed.items():
        extra = {item.__name__ for item in view.get_extra_actions()
                 if not item.__module__.startswith('djgentelella.')} \
            if hasattr(view, 'get_extra_actions') else set()
        missing = sorted((extra & actions) - set(perms))
        if missing:
            found[name + ':actions'] = checks.Warning(
                '%s has no perms for: %s. They are always refused.'
                % (name, ', '.join(missing)),
                hint='Add each action to perms.', obj=view, id='djgentelella.W002')
    return [found[key] for key in sorted(found)]


@checks.register(checks.Tags.security)
def check_scoped_permissions(app_configs=None, **kwargs):
    """``GT_PERMISSION_PROVIDERS`` (:mod:`djgentelella.scoped`) asked by a backend
    that goes first, in requests the middleware opens the context of."""
    if not getattr(settings, 'GT_PERMISSION_PROVIDERS', None):
        return []
    # It imports the auth backends.
    from djgentelella import scoped  # noqa: PLC0415 -- app registry
    found = []
    backends = list(settings.AUTHENTICATION_BACKENDS)
    if not backends or not scoped._is_backend(backends[0]):
        found.append(checks.Error(
            'ScopePermissionBackend is not the first of AUTHENTICATION_BACKENDS: '
            'another backend would grant what GT_PERMISSION_PROVIDERS deny.',
            id='djgentelella.E002'))
    middleware = list(settings.MIDDLEWARE)
    if scoped.MIDDLEWARE not in middleware:
        found.append(checks.Warning(
            'GT_PERMISSION_PROVIDERS without %s: no request has a context.'
            % scoped.MIDDLEWARE, id='djgentelella.W003'))
        return found
    position = middleware.index(scoped.MIDDLEWARE)
    late = [name for name in (
        'django.contrib.auth.middleware.AuthenticationMiddleware',
        'django.contrib.sites.middleware.CurrentSiteMiddleware')
        if name in middleware and middleware.index(name) > position]
    if late:
        found.append(checks.Warning(
            '%s goes after %s.' % (scoped.MIDDLEWARE, ', '.join(late)),
            hint='Put it after whatever sets request.user and request.site.',
            id='djgentelella.W004'))
    for name in ('GT_PERMISSION_PROVIDERS',):
        try:
            scoped.permission_providers()
        except ImportError as error:
            found.append(checks.Error('%s: %s' % (name, error),
                                      id='djgentelella.E003'))
    return found
