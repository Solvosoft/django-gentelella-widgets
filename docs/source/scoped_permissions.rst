===========================================
Permissions on a context object
===========================================

A role often counts somewhere: in a Site, an application, an organization, a
laboratory. ``djgentelella.scoped`` asks the project what a user may do *there* in
every ``has_perm`` -- those of djgentelella, of Django and of the project --, without
a model of its own: the roles stay in the models the project has.

.. code:: python

    # settings.py
    AUTHENTICATION_BACKENDS = [
        'djgentelella.scoped.ScopePermissionBackend',   # the first
        'django.contrib.auth.backends.ModelBackend']
    MIDDLEWARE = [
        ...,
        'django.contrib.auth.middleware.AuthenticationMiddleware',
        ...,                                            # whatever sets request.site
        'djgentelella.scoped.ScopeMiddleware']
    GT_PERMISSION_PROVIDERS = ['lab.roles.provider']
    GT_SCOPE_RESOLVER = 'lab.roles.scope_of'            # the Site by default
    GT_SCOPE_PARENTS = 'lab.roles.containers'           # none by default

    # lab/roles.py
    def provider(user, perm, scope, *, obj=None, request=None):
        """True grants, False denies, None says nothing."""

    def scope_of(request):
        return laboratory_of(request)                   # or None

    def containers(obj, *, request=None, within=None):
        """A list (empty: a root), or None when it does not know."""

Without ``GT_PERMISSION_PROVIDERS`` nothing changes. The system checks
``djgentelella.E002``, ``E003``, ``W003`` and ``W004`` say when the backend is not the
first, a provider cannot be imported, or the middleware is missing or too early.

The order
---------

1. An active superuser may. An inactive or anonymous user is not asked about.
2. The scope and then its containers, level by level and each once. In one scope a
   provider that denies wins. Among the containers of a level it is enough that one
   grants: the roles of two branches add up. The nearest level that says something
   decides. More than ``GT_SCOPE_MAX_DEPTH`` (20) levels denies; a diamond or an
   object that contains itself does not.
3. A provider, resolver or containers function that raises, or answers anything else,
   **denies**, and is logged.
4. Nobody said anything. An object that does not know where it is (``None``) is asked
   about in the context of the request, so it does not escape its restrictions. Then
   the providers with ``global_scope = True`` get ``scope=None``, also without a
   context. Then the other backends -- unless ``GT_SCOPE_FALLBACK = False`` and the
   question is about an object that knows where it is: then it is denied, and
   ``global_scope`` does not count there either. A project whose own middleware
   fills ``user._perm_cache`` with the roles of the URL needs it: ``ModelBackend``
   would grant them on an object of another context.

A ``False`` also takes away what groups and direct permissions give: a provider that
inherits by set (the nearest role, whole) counts them before denying.

Asking
------

``user.has_perm(perm)`` is asked in the context of the request: entering a screen.
``has_object_perm(user, perm, obj)`` is about an object, in **its** scope; use it and
not ``has_perm(p) or has_perm(p, obj)``, whose first half asks about the request. The
provider gets ``obj`` in that case, so it tells "on the object" from "entering".
``within`` is the context of the request, for a permission that depends on the path.

Without a request -- Celery, a command, a timer -- there is no context and only the
global permissions count. Code that acts **for a user** opens one:

.. code:: python

    with using_scope(laboratory):          # an object, or a site_request()
        export(user)

With ``DEBUG`` a question without a context is logged. A streamed response is read in
the context of its request. Many rows at once: ``with prefetch_scopes(user, perms,
rows):``, with ``provider.prefetch(user, perms, scopes) -> {(scope, perm): answer}``
and ``containers.prefetch(objects, request=, within=) -> {object: containers}``.
djgentelella opens one for ``row_actions``, ``row_buttons`` and the row links of each
page of a table, the cards and the boards of a flow; the permissions an authorization
(``{"auth"}``) or a callable asks for on its own are not known beforehand, nor are
those of ``action_conditions``, and are asked one by one.

What djgentelella asks in which context
---------------------------------------

* About the object: conditions (``{"perm"}``) with one, ``parent_perms``,
  ``row_actions``, ``row_buttons``, attachments, the digital signature, and the
  transitions of a flow (in the Site of the instance when there is no request).
* In the Site named: ``evaluate_condition`` with a ``ConditionRequest`` or a
  ``site_request``, the permission of a data source and of a list of values asked with
  one, the checks of ``import_lovs(user=)``, and the trust of who published a design
  (the Site of the page).
* In the one of the request: everything else.

The inbox of the flows and its tasks use ``GT_SITE_GROUPS_RESOLVER(user, site)``, and
``GT_SCOPE_GROUPS_RESOLVER(user, scope)`` when it is set; with the second the inbox
lists by every group of the user, and each task is checked when it is opened.

Not covered: ``get_all_permissions()``, ``user_permissions`` and the permissions
screen show what is global; filtering a queryset is the project's.

The rows of every Site
----------------------

A row with no Site is of every one. With a permission of a scope it is read, and not
changed: the tables, the grids, the row buttons and the wizards of a design with a
``site_field`` answer 403 without the permission everywhere (``has_global_perm(user,
perm)``). The same for the global pages and menu items of the translations, the global
theme (or the one of another Site), the feedback of no Site, the tasks of no Site and the
permissions screen. The history and the trash, which are of every Site, show nothing to a
role of a scope: a project narrows them in ``scope_queryset()``. ``global_row_denied(user,
perms, obj, site_field)`` is for code of your own. Without providers nothing changes.
