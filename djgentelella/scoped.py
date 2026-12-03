"""Permissions on a context object: a Site, an application, an organization, a
laboratory... Any object of the project.

djgentelella has no model of roles: the project says what a user may do where with
*providers*, and a backend asks them in every ``has_perm``::

    # settings.py
    AUTHENTICATION_BACKENDS = [
        'djgentelella.scoped.ScopePermissionBackend',      # the first
        'django.contrib.auth.backends.ModelBackend']
    MIDDLEWARE = [..., 'django.contrib.auth.middleware.AuthenticationMiddleware',
                  ..., 'djgentelella.scoped.ScopeMiddleware']
    GT_PERMISSION_PROVIDERS = ['shop.roles.provider']

    # shop/roles.py
    def provider(user, perm, scope, *, obj=None, request=None):
        \"\"\"True grants, False denies, None says nothing.\"\"\"

``GT_SCOPE_RESOLVER(request)`` is the context of a request (by default its Site)
and ``GT_SCOPE_PARENTS(obj, *, request=None, within=None)`` the containers of an
object: a list -- empty for a root -- or ``None`` when it does not know where it is
(by default, always). Without providers nothing changes.

The order:

1. An active superuser may; an inactive or anonymous user is not asked about.
2. The scope and its containers, level by level and each once. In one scope a
   provider that denies wins; among the containers of a level it is enough that one
   grants. The nearest level that says something decides. More than
   ``GT_SCOPE_MAX_DEPTH`` levels denies.
3. A provider, resolver or parents function that raises, or answers anything else,
   denies, and is logged.
4. Nobody said anything: an object that does not know where it is is asked about in
   the context of the request. Then the providers with ``global_scope = True`` are
   asked with ``scope=None``, also without a context, and the other
   backends, unless the question is about
   an object that knows and ``GT_SCOPE_FALLBACK`` is False.

``has_perm(perm)`` is asked in the context of the request and ``has_perm(perm, obj)``
in the one of the object. Ask about an object with :func:`has_object_perm`:
``ModelBackend`` says no to any permission with an object. Without a request --
Celery, a command -- there is no context: the global permissions count, so code that
acts for a user opens one with :func:`using_scope`.
"""

import logging
from contextlib import contextmanager
from contextvars import ContextVar

from asgiref.sync import iscoroutinefunction, markcoroutinefunction
from django.conf import settings
from django.http import HttpRequest
from django.utils.module_loading import import_string

from djgentelella import sites

logger = logging.getLogger(__name__)

BACKEND = 'djgentelella.scoped.ScopePermissionBackend'
MIDDLEWARE = 'djgentelella.scoped.ScopeMiddleware'
DEFAULT_MAX_DEPTH = 20

_UNSET = object()
#: The scope of a request whose resolver failed: everything is denied.
_BROKEN = object()
_CACHE_ATTR = '_gt_scope'


class _Frame:
    """What is asked now: in ``scope`` (or the one of ``request``), about
    ``obj``. ``outer`` is the context it was opened in."""

    __slots__ = ('request', 'scope', 'obj', 'outer')

    def __init__(self, request=None, scope=_UNSET, obj=None, outer=None):
        self.request = request
        self.scope = scope
        self.obj = obj
        self.outer = outer


_frame = ContextVar('djgentelella_scope', default=None)
_prefetched = ContextVar('djgentelella_scope_prefetch', default=None)


# -- settings ------------------------------------------------------------------------

def _callable(value):
    return import_string(value) if isinstance(value, str) else value


def permission_providers():
    """The providers of ``GT_PERMISSION_PROVIDERS``."""
    return [_callable(item) for item in
            getattr(settings, 'GT_PERMISSION_PROVIDERS', None) or ()]


def scopes_enabled():
    """Whether permissions depend on the context: there are providers and the
    backend that asks them."""
    return bool(getattr(settings, 'GT_PERMISSION_PROVIDERS', None)) and any(
        _is_backend(path) for path in settings.AUTHENTICATION_BACKENDS)


def _is_backend(path):
    if path == BACKEND:
        return True
    # It imports the models.
    from djgentelella.scoped_backend import (  # noqa: PLC0415 -- app registry
        ScopePermissionBackend,
    )
    try:
        return issubclass(import_string(path), ScopePermissionBackend)
    except (ImportError, TypeError):
        return False


def _max_depth():
    return int(getattr(settings, 'GT_SCOPE_MAX_DEPTH', DEFAULT_MAX_DEPTH))


# -- the context ---------------------------------------------------------------------

def _default_scope(request):
    # It imports the models.
    from django.contrib.sites.models import Site  # noqa: PLC0415 -- app registry
    if not sites.sites_installed():
        return None
    site = getattr(request, 'site', None)
    if isinstance(site, Site) or hasattr(request, 'site'):
        return site if isinstance(site, Site) else None
    # Not kept on the request: a middleware may still set request.site.
    kept = hasattr(request, sites._REQUEST_ATTR)
    found = sites.get_current_site(request)
    if not kept and hasattr(request, sites._REQUEST_ATTR):
        delattr(request, sites._REQUEST_ATTR)
    return found


def request_scope(request):
    """The scope of ``request`` (``GT_SCOPE_RESOLVER``), kept while its
    ``request.site`` and its resolved URL are the same; ``_BROKEN`` when the
    resolver fails."""
    if request is None:
        return None
    request = getattr(request, '_request', request)
    site = getattr(request, 'site', None)
    # A scope of the URL is not known until it is resolved.
    match = getattr(request, 'resolver_match', None)
    cached = getattr(request, _CACHE_ATTR, None)
    if cached is not None and cached[0] is site and cached[1] is match:
        return cached[2]
    resolver = _callable(getattr(settings, 'GT_SCOPE_RESOLVER', None)) \
        or _default_scope
    try:
        scope = resolver(request)
    except Exception:
        logger.exception('GT_SCOPE_RESOLVER failed; everything is denied.')
        return _BROKEN
    setattr(request, _CACHE_ATTR, (site, match, scope))
    return scope


def scope_of(request):
    """The scope ``request`` reads rows in: the one of a :func:`using_scope` opened
    inside it, else its own; ``None`` without one, or when its resolver fails."""
    request = getattr(request, '_request', request)
    frame = _origin()
    if frame is not None and frame.scope is not _UNSET:
        outer = frame.outer
        while outer is not None:
            if outer.request is request:
                return frame.scope
            outer = outer.outer
    scope = request_scope(request)
    return None if scope is _BROKEN else scope


def _open_scope(frame):
    return request_scope(frame.request) if frame.scope is _UNSET else frame.scope


def _origin():
    """The innermost context that is not about one object, or None."""
    frame = _frame.get()
    while frame is not None and frame.obj is not None:
        frame = frame.outer
    return frame


def current_scope():
    """The scope a ``has_perm(perm)`` is asked in now, or ``None``."""
    frame = _frame.get()
    if frame is None:
        return None
    scope = frame.obj if frame.obj is not None else _open_scope(frame)
    return None if scope is _BROKEN else scope


@contextmanager
def _pushed(frame):
    frame.outer = _frame.get()
    token = _frame.set(frame)
    try:
        yield
    finally:
        _frame.reset(token)


def using_scope(scope, request=None):
    """Ask the permissions in ``scope`` -- an object, ``None`` for no context, or
    a request (:func:`djgentelella.sites.site_request`), whose own scope it is --
    inside a ``with``. For code without a request that acts for a user."""
    if isinstance(scope, HttpRequest) or hasattr(scope, '_request') or \
            getattr(scope, 'gt_is_request', False):
        return _pushed(_Frame(request=getattr(scope, '_request', scope)))
    return _pushed(_Frame(request=request, scope=scope))


@contextmanager
def object_scope(obj, default=None):
    """Ask the permissions about ``obj`` inside a ``with``: each ``has_perm(perm)``
    is asked in its scope, and the providers get ``obj``. ``default`` is the context
    when there is none (a timer, a job)."""
    if obj is None or not scopes_enabled():
        yield
        return
    if _frame.get() is None and default is not None:
        with using_scope(default), _pushed(_Frame(obj=obj)):
            yield
        return
    with _pushed(_Frame(obj=obj)):
        yield


@contextmanager
def for_request(request):
    """Ask in the context of ``request`` inside a ``with``, when it is not the one
    being answered: a :func:`~djgentelella.sites.site_request`, or a
    ``ConditionRequest``, of another Site."""
    request = getattr(request, '_request', request)
    if request is None or not scopes_enabled():
        yield
        return
    frame = _frame.get()
    while frame is not None:
        if frame.request is request:
            yield
            return
        frame = frame.outer
    with using_scope(request):
        yield


# -- the decision --------------------------------------------------------------------

def scope_key(scope):
    """What says two scopes are the same one."""
    meta = getattr(scope, '_meta', None)
    if meta is not None and getattr(scope, 'pk', None) is not None:
        return meta.concrete_model._meta.label_lower, scope.pk
    # Only while the object lives: whoever keeps the key keeps the object.
    return id(scope)


def _parents(scope, request, within):
    """The containers of ``scope``; ``None`` when it does not know."""
    cache = _prefetched.get()
    if cache is not None and cache['within'] is within and \
            scope_key(scope) in cache['parents']:
        found = cache['parents'][scope_key(scope)]
    else:
        function = _callable(getattr(settings, 'GT_SCOPE_PARENTS', None))
        if function is None:
            return None
        found = function(scope, request=request, within=within)
    if found is None:
        return None
    if not isinstance(found, (list, tuple)):
        raise TypeError('GT_SCOPE_PARENTS answers a list or None, not %r' % (found,))
    return [item for item in found if item is not None]


def _answer(providers, user, perm, scope, obj, request, within):
    """What the providers say in one scope: one that denies wins."""
    cache = _prefetched.get() if obj is not None else None
    if cache is not None and cache['within'] is not within:
        cache = None
    granted = None
    for index, provider in providers:
        key = (index, user.pk, scope_key(scope), perm)
        if cache is not None and key in cache['answers']:
            found = cache['answers'][key]
        else:
            try:
                found = provider(user, perm, scope, obj=obj, request=request)
            except Exception:
                logger.exception('The permission provider %r failed on %s; it is '
                                 'denied.', provider, perm)
                return False
        if found not in (True, False, None) or isinstance(found, int) and \
                not isinstance(found, bool):
            logger.error('The permission provider %r answered %r for %s; it is '
                         'denied.', provider, found, perm)
            return False
        if found is False:
            return False
        if found is True:
            granted = True
    return granted


def _walk(providers, user, perm, start, obj, request, within, seen):
    """``(decision, whether start knows where it is)`` of ``start`` and its
    containers."""
    level, depth, located = [start], 0, True
    while level:
        if depth > _max_depth():
            logger.error('More than %d levels of containers above %r; %s is denied.',
                         _max_depth(), start, perm)
            return False, True
        answers, following = [], []
        for scope in level:
            key = scope_key(scope)
            if key in seen:
                continue
            # With the scope: the id of one that is gone is used again.
            seen[key] = scope
            answers.append(_answer(providers, user, perm, scope, obj, request,
                                   within))
        if True in answers:
            return True, located
        if False in answers:
            return False, located
        for scope in level:
            try:
                found = _parents(scope, request, within)
            except Exception:
                logger.exception('GT_SCOPE_PARENTS failed on %r; %s is denied.',
                                 scope, perm)
                return False, True
            if depth == 0:
                located = found is not None
            following.extend(item for item in found or ()
                             if scope_key(item) not in seen)
        level, depth = following, depth + 1
    return None, located


def decide(user, perm, obj=None):
    """``True``, ``False`` or ``None`` (nobody says) for ``perm`` of ``user`` on
    ``obj``, or in the current context."""
    providers = list(enumerate(permission_providers()))
    if not providers:
        return None
    frame, origin = _frame.get(), _origin()
    request = origin.request if origin is not None else None
    asked = obj if obj is not None else frame.obj if frame is not None else None
    within = _open_scope(origin) if origin is not None else None
    if within is _BROKEN:
        return False
    seen = {}
    if asked is not None:
        found, located = _walk(providers, user, perm, asked, asked, request, within,
                               seen)
        if found is not None:
            return found
        if located:
            if not getattr(settings, 'GT_SCOPE_FALLBACK', True):
                return False
            return _global_answer(providers, user, perm, asked, request, within)
    if within is not None:
        found = _walk(providers, user, perm, within, asked, request, within, seen)[0]
        if found is not None:
            return found
    elif origin is None and asked is None and settings.DEBUG:
        logger.warning('%s of %s was asked without a context: only the global '
                       'permissions count (djgentelella.scoped.using_scope).',
                       perm, user)
    return _global_answer(providers, user, perm, asked, request, within)


def _global_answer(providers, user, perm, obj, request, within):
    """What the providers with ``global_scope`` say with ``scope=None``: the last
    level, whether there was a context or not."""
    chosen = [item for item in providers if getattr(item[1], 'global_scope', False)]
    return _answer(chosen, user, perm, None, obj, request, within) \
        if chosen else None


def __getattr__(name):
    # The backend imports the models of django.contrib.auth, and this module is
    # imported before the registry is ready (an AppConfig that registers sources).
    if name == 'ScopePermissionBackend':
        from djgentelella.scoped_backend import (  # noqa: PLC0415 -- app registry
            ScopePermissionBackend,
        )
        return ScopePermissionBackend
    raise AttributeError(name)


# -- asking about an object ----------------------------------------------------------

def has_object_perm(user, perm, obj):
    """Whether ``user`` has ``perm`` on ``obj``: everywhere, or on that object.

    ``ModelBackend`` says no to any permission asked with an object, so both
    questions are asked -- and both about the object: in its scope, not in the one
    of the request.
    """
    with object_scope(obj):
        return user.has_perm(perm) or user.has_perm(perm, obj)


def has_global_perm(user, perm):
    """Whether ``user`` has ``perm`` without a context: what the rows of no Site --
    of every one -- take. A permission of a scope is not one of them."""
    if not scopes_enabled():
        return user.has_perm(perm)
    if not getattr(settings, 'GT_SCOPE_FALLBACK', True):
        # The caches of the user hold the roles of the URL: only a provider knows.
        if not user.is_active or user.is_superuser:
            return user.is_active
        return _global_answer(list(enumerate(permission_providers())), user, perm,
                              None, None, None) is True
    with using_scope(None):
        return user.has_perm(perm)


def global_row_denied(user, perms, obj, site_field):
    """Whether changing ``obj`` is refused because it is of no Site -- of every one --
    by its ``site_field`` (a path) and ``user`` has not ``perms`` everywhere: those of
    a scope reach its own rows."""
    if not site_field or obj is None or not scopes_enabled():
        return False
    owner = obj
    *parts, last = site_field.split('__')
    for part in parts:
        owner = getattr(owner, part, None)
    if owner is not None:
        # Whether there is one: the Site is not read.
        owner = getattr(owner, last + '_id') if hasattr(owner, last + '_id') \
            else getattr(owner, last, None)
    return owner is None and not all(has_global_perm(user, perm) for perm in perms)


def has_object_perms(user, perms, obj):
    """:func:`has_object_perm` for each of ``perms``."""
    return all(has_object_perm(user, perm, obj) for perm in perms)


@contextmanager
def prefetch_scopes(user, perms, objects):
    """Answer the questions about ``objects`` together, inside a ``with``: the
    containers with ``GT_SCOPE_PARENTS.prefetch(objects, request=, within=)`` (a
    ``{object: containers}``) and the permissions with ``provider.prefetch(user,
    perms, scopes)`` (a ``{(scope, perm): answer}``, by the scope alone; ``None`` among
    them for one with ``global_scope``), those that have it. What they leave out, or
    what is asked in another context, is asked one by one."""
    providers = permission_providers() if scopes_enabled() else []
    perms, objects = list(perms), list(objects)
    # Nobody is asked about a superuser, nor about who is not active.
    if not providers or not perms or not objects or not user.is_active \
            or user.is_superuser:
        yield
        return
    origin = _origin()
    request = origin.request if origin is not None else None
    within = _open_scope(origin) if origin is not None else None
    if within is _BROKEN:
        yield  # everything is denied
        return
    cache = {'parents': {}, 'answers': {}, 'kept': [], 'within': within}
    function = _callable(getattr(settings, 'GT_SCOPE_PARENTS', None))
    scopes, level = {}, {scope_key(obj): obj for obj in objects}
    try:
        for _depth in range(_max_depth() + 1):
            scopes.update(level)
            cache['kept'].extend(level.values())  # their ids are keys
            if not level or not hasattr(function, 'prefetch'):
                break
            found = function.prefetch(list(level.values()), request=request,
                                      within=within)
            following = {}
            for scope, parents in found.items():
                cache['parents'][scope_key(scope)] = parents
                following.update({scope_key(item): item for item in parents or ()})
            level = {key: item for key, item in following.items()
                     if key not in scopes}
        for index, provider in enumerate(providers):
            if hasattr(provider, 'prefetch'):
                asked = list(scopes.values())
                if getattr(provider, 'global_scope', False):
                    asked.append(None)
                for (scope, perm), answer in provider.prefetch(
                        user, perms, asked).items():
                    cache['answers'][index, user.pk, scope_key(scope), perm] = answer
    except Exception:
        # Asked one by one, where a failure denies.
        logger.exception('Prefetching the permissions failed.')
        cache = {'parents': {}, 'answers': {}, 'within': within}
    token = _prefetched.set(cache)
    try:
        yield
    finally:
        _prefetched.reset(token)


# -- groups --------------------------------------------------------------------------

def groups_depend_on_scope():
    """Whether the groups of a user are not simply ``user.groups``."""
    return bool(getattr(settings, 'GT_SCOPE_GROUPS_RESOLVER', None)
                or getattr(settings, 'GT_SITE_GROUPS_RESOLVER', None))


def scope_groups(user, obj=None, site=None):
    """The groups of ``user`` that count on ``obj`` (in ``site``):
    ``GT_SCOPE_GROUPS_RESOLVER(user, obj or site)``, else those of the Site
    (``GT_SITE_GROUPS_RESOLVER``), else ``user.groups``."""
    resolver = _callable(getattr(settings, 'GT_SCOPE_GROUPS_RESOLVER', None))
    if resolver is not None:
        return resolver(user, obj if obj is not None else site)
    # It imports this module.
    from djgentelella.authorization import site_groups  # noqa: PLC0415 -- circular
    return site_groups(user, site)


def scope_group_pks(user, obj=None, site=None):
    """The primary keys of :func:`scope_groups`."""
    return {group.pk for group in scope_groups(user, obj, site)}


# -- the middleware ------------------------------------------------------------------

class ScopeMiddleware:
    """Opens the context of each request, also while a streamed response is read.
    After the authentication and whatever sets ``request.site``."""

    sync_capable = True
    async_capable = True

    def __init__(self, get_response):
        self.get_response = get_response
        self.is_async = iscoroutinefunction(get_response)
        if self.is_async:
            markcoroutinefunction(self)

    def __call__(self, request):
        if self.is_async:
            return self.__acall__(request)
        with using_scope(request):
            response = self.get_response(request)
        return self.wrap(request, response)

    async def __acall__(self, request):
        with using_scope(request):
            response = await self.get_response(request)
        return self.wrap(request, response)

    def wrap(self, request, response):
        """``response`` with its streaming content inside the scope too."""
        if getattr(response, 'streaming', False):
            content = response.streaming_content
            response.streaming_content = _within_async(request, content) \
                if response.is_async else _within(request, content)
        return response


def _within(request, content):
    """``content`` with each chunk made in the scope of ``request``."""
    iterator = iter(content)
    try:
        while True:
            with using_scope(request):
                try:
                    chunk = next(iterator)
                except StopIteration:
                    return
            yield chunk
    finally:
        if hasattr(iterator, 'close'):
            iterator.close()


async def _within_async(request, content):
    iterator = content.__aiter__()
    try:
        while True:
            with using_scope(request):
                try:
                    chunk = await iterator.__anext__()
                except StopAsyncIteration:
                    return
            yield chunk
    finally:
        if hasattr(iterator, 'aclose'):
            await iterator.aclose()
