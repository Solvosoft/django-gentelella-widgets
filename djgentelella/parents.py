"""Views about the rows of one parent object, named in the URL."""

from django.core.exceptions import (
    ImproperlyConfigured,
    PermissionDenied,
    ValidationError,
)
from django.http import Http404
from django.utils.translation import gettext as _

from djgentelella.scoped import has_object_perms, scopes_enabled
from djgentelella.sites import get_current_site, site_q


def find_parent(user, queryset, pk, perms=(), denied_404=False):
    """The object ``pk`` of ``queryset``, for a ``user`` with ``perms``.

    Who lacks the permissions gets a 403 whether or not the object exists (or
    a 404 with ``denied_404``), so the answer does not tell which pks do; with
    them, an object that is not in ``queryset`` is a 404.
    """
    try:
        obj = queryset.filter(pk=pk).first()
    except (ValueError, TypeError, OverflowError, ValidationError):
        obj = None  # a pk the primary key cannot read
    perms = list(perms)
    if not perms:
        allowed = True
    elif obj is None:
        allowed = user.has_perms(perms)
    else:
        allowed = has_object_perms(user, perms, obj)
    if not allowed:
        # One of another scope, for who has them here: as one that is not there.
        if denied_404 or (obj is not None and scopes_enabled()
                          and user.has_perms(perms)):
            raise Http404(_('No such parent'))
        raise PermissionDenied
    if obj is None:
        raise Http404(_('No such parent'))
    return obj


class ParentObjectMixin:
    """The parent of the rows a view (or viewset) is about.

    ``parent_model`` is its model, read from the URL kwarg
    ``parent_url_kwarg``. ``parent_perms`` are the permissions it takes -- a
    list, or ``{action: list}`` (the action of a viewset, the HTTP method in
    lower case of a view; an action that is not there is refused) -- and
    ``parent_site_field`` the field that says its Site: a parent of another
    Site is not found. ``parent_denied_404`` answers 404 instead of 403.

    Neither rule depends on :meth:`get_parent_queryset`: overriding it narrows
    the parents and skips nothing.
    """

    parent_model = None
    parent_perms = ()
    parent_site_field = ''
    parent_denied_404 = False
    parent_url_kwarg = 'parent_pk'

    def get_parent_pk(self):
        return self.kwargs.get(self.parent_url_kwarg)

    def get_parent_perms(self):
        perms = self.parent_perms
        if not isinstance(perms, dict):
            return perms
        name = getattr(self, 'action', None) or self.request.method.lower()
        if name in ('run_row_button', 'export_filtered') and name not in perms:
            # A button, or an export, takes what listing the rows takes (and its own
            # perms).
            name = 'list'
        if name not in perms:
            raise PermissionDenied
        return perms[name]

    def get_parent_queryset(self):
        return self.parent_model._default_manager.all()

    def has_parent_permission(self, parent):
        """One more rule about ``parent``, for a subclass: 403 (or 404) when
        it is false."""
        return True

    def get_parent_object(self):
        if not hasattr(self, '_parent_object'):
            if self.parent_model is None:
                raise ImproperlyConfigured('%s must define parent_model'
                                           % self.__class__.__name__)
            pk = self.get_parent_pk()
            if pk is None:
                raise Http404(_('No %(parameter)s given for the inline objects')
                              % {'parameter': self.parent_url_kwarg})
            perms = self.get_parent_perms()
            queryset = self.get_parent_queryset()
            if self.parent_site_field:
                queryset = queryset.filter(site_q(get_current_site(self.request),
                                                  field=self.parent_site_field))
            parent = find_parent(self.request.user, queryset, pk, perms,
                                 self.parent_denied_404)
            if not self.has_parent_permission(parent):
                if self.parent_denied_404:
                    raise Http404(_('No such parent'))
                raise PermissionDenied
            self._parent_object = parent
        return self._parent_object
