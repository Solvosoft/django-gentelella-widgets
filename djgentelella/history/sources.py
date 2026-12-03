"""The history of one object as a data source (for a ``timeline``)."""

import logging

from django.contrib.admin.models import LogEntry
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.utils.translation import gettext_lazy as _

from djgentelella.datasources.base import Column, ModelDataSource
from djgentelella.history.utils import ACTIONS
from djgentelella.scoped import has_object_perm

logger = logging.getLogger(__name__)


class ObjectHistorySource(ModelDataSource):
    """The entries of the object ``get_object(request)`` gives, for who may ``view``
    it and has the ``perms`` (``admin.view_logentry``), both asked about the object.
    Without one -- ``None``, a 404, an exception -- there are no rows. The ``extra``
    of the entries is not a column."""

    def __init__(self, name, model, get_object, *, label=None, perms=None):
        self.object_model, self.get_object = model, get_object
        super().__init__(
            LogEntry, name=name, label=label or _('History'),
            fields=['action_time', 'user', 'action_flag', 'change_message',
                    'object_repr'],
            perms=['admin.view_logentry'] if perms is None else perms)
        self.extra_columns['action_flag'] = Column(
            'action_flag', label=_('Action'), kind='choices',
            choices=list(ACTIONS.items()))

    def has_permission(self, request):
        # The permissions are of the object: without them there are no rows.
        return getattr(getattr(request, 'user', None), 'is_authenticated', False)

    def may_export(self, request):
        return self.current_object(request) is not None

    def current_object(self, request):
        try:
            obj = self.get_object(request)
        except (Http404, PermissionDenied):
            return None
        except Exception:
            logger.exception('The object of %s failed', self.name)
            return None
        if not isinstance(obj, self.object_model) or obj.pk is None:
            return None
        opts = self.object_model._meta
        perms = ['%s.view_%s' % (opts.app_label, opts.model_name), *self.perms]
        user = getattr(request, 'user', None)
        if user is None or not all(has_object_perm(user, perm, obj)
                                   for perm in perms):
            return None
        return obj

    def get_queryset(self, request):
        obj = self.current_object(request)
        if obj is None:
            return LogEntry.objects.none()
        return super().get_queryset(request).filter(
            content_type=ContentType.objects.get_for_model(obj),
            object_id=str(obj.pk)).select_related('user')
