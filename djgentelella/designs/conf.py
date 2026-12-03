"""Settings of djgentelella.designs, read on each use so tests can override them.

``GT_DESIGN_COMPONENTS``
    Dotted paths of :class:`~djgentelella.designs.components.RuntimeComponent`
    subclasses, registered after the ``gtdesigns.py`` modules: a ``type`` here
    replaces the one registered before.
``GT_DESIGNS_ALLOW_TEMPLATES`` (``False``)
    Lets the ``html`` component be a Django template, when the page was
    published by a user with ``gtdesigns.publish_template``.
``GT_DESIGNS_ALLOW_JS`` (``False``)
    Lets ``assets.js`` reach the page, when the page was published by a user
    with ``gtdesigns.publish_js``.
``GT_DESIGNS_LOGIN_REQUIRED`` (``True``)
    Whether a page without permissions still needs a signed-in user.
``GT_DESIGNS_CACHE_SIZE`` (``128``)
    How many resolved pages each process keeps, by ``Page.hash``.
``GT_DESIGNS_TRUST_TTL`` (``60``)
    Seconds each process keeps the trust of a page's publisher (whether they
    still hold ``gtdesigns.publish_template`` / ``publish_js``): a permission
    taken away from them reaches the pages already served within this time.
    ``0`` checks it on every request.
``GT_DESIGNS_RESOLVE_TTL`` (300)
    How many seconds a process keeps a resolved page: a flow or a page it
    names and that was taken away is noticed within this time.
``GT_DESIGNS_BASE_TEMPLATE`` (``'gentelella/base.html'``)
    The template ``gtdesigns/page.html`` extends.
``GT_DESIGNS_PAGE_CONTEXT`` (``None``)
    A callable ``(request, page) -> dict``, or its dotted path, whose result
    is added to the context of every design page served: the theme and the
    breadcrumbs of whatever mounts the pages (an application, a site), or a
    ``base_template`` of its own.
``GT_DESIGNS_RESOLVE_CONTEXT`` (``None``)
    A :class:`~djgentelella.designs.components.ResolveContext` subclass, or
    its dotted path, that every design is resolved with when the caller does
    not give a ``context`` of its own: publishing (``gtdesigns_publish``,
    the admin, :func:`~djgentelella.designs.publishing.publish` and
    ``import_page``), serving a page (``resolve_page``),
    :func:`~djgentelella.designs.pipeline.build_pipeline` and
    ``region_page_context``. The project's rules -- which pipeline steps a
    page of a Site may name, which models it may use -- then hold wherever a
    page is published. ``None``: ``ResolveContext`` itself.
"""

from django.conf import settings
from django.utils.module_loading import import_string


def components():
    """``GT_DESIGN_COMPONENTS``: the dotted paths of the project's components."""
    return list(getattr(settings, 'GT_DESIGN_COMPONENTS', []))


def allow_templates():
    """``GT_DESIGNS_ALLOW_TEMPLATES``."""
    return bool(getattr(settings, 'GT_DESIGNS_ALLOW_TEMPLATES', False))


def allow_js():
    """``GT_DESIGNS_ALLOW_JS``."""
    return bool(getattr(settings, 'GT_DESIGNS_ALLOW_JS', False))


def login_required():
    """``GT_DESIGNS_LOGIN_REQUIRED``."""
    return bool(getattr(settings, 'GT_DESIGNS_LOGIN_REQUIRED', True))


def cache_size():
    """``GT_DESIGNS_CACHE_SIZE``: how many resolved pages are kept."""
    return int(getattr(settings, 'GT_DESIGNS_CACHE_SIZE', 128))


def resolve_ttl():
    """``GT_DESIGNS_RESOLVE_TTL``: the seconds a resolved page is kept."""
    return float(getattr(settings, 'GT_DESIGNS_RESOLVE_TTL', 300))


def trust_ttl():
    """``GT_DESIGNS_TRUST_TTL``: the seconds the trust in a publisher is kept."""
    return float(getattr(settings, 'GT_DESIGNS_TRUST_TTL', 60))


def base_template():
    """``GT_DESIGNS_BASE_TEMPLATE``: the template the pages extend."""
    return getattr(settings, 'GT_DESIGNS_BASE_TEMPLATE', None) or 'gentelella/base.html'


def page_context_hook():
    """The ``GT_DESIGNS_PAGE_CONTEXT`` callable, or ``None``."""
    hook = getattr(settings, 'GT_DESIGNS_PAGE_CONTEXT', None)
    if isinstance(hook, str):
        hook = import_string(hook)
    return hook


def resolve_context_class():
    """The ``GT_DESIGNS_RESOLVE_CONTEXT`` class (imported when it is a dotted
    path), or ``None`` when the project does not set one. Whether it is a
    ``ResolveContext`` subclass is checked by whoever uses it
    (:func:`djgentelella.designs.engine.make_context`)."""
    context = getattr(settings, 'GT_DESIGNS_RESOLVE_CONTEXT', None)
    if isinstance(context, str):
        context = import_string(context)
    return context or None
