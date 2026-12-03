import logging

from django.core.exceptions import ImproperlyConfigured
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import viewsets
from rest_framework.authentication import SessionAuthentication, TokenAuthentication
from rest_framework.decorators import action
from rest_framework.exceptions import MethodNotAllowed, PermissionDenied
from rest_framework.filters import OrderingFilter, SearchFilter
from rest_framework.response import Response

from djgentelella.authorization import condition_perms, evaluate_condition
from djgentelella.pagination import GTLimitOffsetPagination
from djgentelella.parents import ParentObjectMixin
from djgentelella.parsers import SafeParsersMixin
from djgentelella.permission_management import (
    AllPermissionByAction,
    AnyPermissionByAction,
)
from djgentelella.scoped import has_object_perms, prefetch_scopes
from djgentelella.serializers import DataTableSerializer

logger = logging.getLogger(__name__)


class BaseObjectManagement(SafeParsersMixin, viewsets.ModelViewSet):
    """Base of the APIs behind the ObjectCRUD tables; ``serializer_class`` is by
    action."""

    serializer_class = {
        'list': None,
        'create': None,
        'update': None,
        'retrieve': None,
        'get_values_for_update': None
    }

    # The commented lines are the template for the subclass: everything here is
    # inherited as-is unless the child redefines it, and these show the shape
    # each override has to have. Only `queryset` is mandatory.
    # authentication_classes = (TokenAuthentication, SessionAuthentication)
    # queryset =
    pagination_class = GTLimitOffsetPagination
    filter_backends = (DjangoFilterBackend, SearchFilter, OrderingFilter)
    # search_fields = ['name', 'num_children', ]  # for the global search
    # filterset_class = PersonFilterSet
    # ordering_fields = ['name', 'num_children', 'born_date', 'last_time']
    # ordering = ('-num_children',)  # default order
    operation_type = ''

    def get_serializer_class(self):
        if isinstance(self.serializer_class, dict):
            if self.action in self.serializer_class:
                found = self.serializer_class[self.action]
                if found is None:
                    # Declared as not available (a list that only deletes).
                    raise MethodNotAllowed(self.request.method)
                return found
        return super().get_serializer_class()

    def list(self, request, *args, **kwargs):
        base_queryset = self.get_queryset()
        queryset = self.filter_queryset(base_queryset)
        data = self.paginate_queryset(queryset)
        #: The rows of the page, for the fields that read for all of them.
        self._gt_page = data
        response = {'data': data, 'recordsTotal': base_queryset.count(),
                    'recordsFiltered': queryset.count(),
                    'draw': self.request.GET.get('draw', 1)}
        if self._list_is_envelope():
            result = self.get_serializer(response).data
        else:
            response['data'] = self.get_serializer(data, many=True).data
            result = DataTableSerializer(response).data
        self.add_row_actions(result['data'], data)
        return Response(result)

    def get_serializer_context(self):
        context = super().get_serializer_context()
        if getattr(self, '_gt_page', None):
            context['gt_page'] = self._gt_page
        return context

    def _list_is_envelope(self):
        """Whether the serializer of ``list`` is the envelope of the rows, and
        not the one of a row."""
        found = self.get_serializer_class()
        return not isinstance(found, type) or issubclass(
            found, DataTableSerializer) or 'data' in getattr(
                found, '_declared_fields', {})

    # -- actions per row ------------------------------------------------------------

    #: ``{name: rule}``: what may be done on each row. A rule is ``True``, a
    #: condition of :mod:`djgentelella.authorization`, a ``callable(request,
    #: obj)``, or ``{'condition': rule, 'perms': [...]}``.
    row_actions = {}

    #: Actions refused by the rule of another one.
    ROW_ACTION_ALIASES = {
        'partial_update': ('update',),
        'get_values_for_update': ('update',),
        'retrieve': ('detail',),
    }

    def _row_action_perms(self, name, rule):
        if isinstance(rule, dict) and 'perms' in rule:
            return list(rule['perms'])
        perms = getattr(self, 'perms', None)
        if not isinstance(perms, dict):
            return []
        found = perms.get(name)
        if found is None and name == 'detail':
            found = perms.get('retrieve')
        return list(found or [])

    def row_action_allowed(self, name, obj):
        """Whether the rule of ``row_actions[name]`` -- its permissions and its
        condition -- holds for ``obj``. A callable that raises says no (and is
        logged)."""
        rule = self.row_actions[name]
        perms = self._row_action_perms(name, rule)
        if perms and not has_object_perms(self.request.user, perms, obj):
            return False
        if isinstance(rule, dict) and ('perms' in rule or 'condition' in rule):
            rule = rule.get('condition', True)
        if isinstance(rule, bool):
            return rule
        try:
            if callable(rule):
                return bool(rule(self.request, obj))
            return bool(evaluate_condition(rule, self.request, obj))
        except Exception:
            logger.exception('The row action %s of %s failed', name,
                             type(self).__name__)
            return False

    def get_row_actions(self, obj):
        """``{name: bool}`` of every one of :attr:`row_actions` for ``obj``."""
        return {name: self.row_action_allowed(name, obj) for name in self.row_actions}

    def add_row_actions(self, rows, objects):
        """Set ``actions`` on each of ``rows`` (the data of ``objects``, in the
        same order): what :meth:`list` does, for a ``list()`` of your own. A row
        that has ``actions`` already is left as it is."""
        if not self.row_actions:
            return
        pending = [(row, obj) for row, obj in zip(rows, objects or (), strict=False)
                   if isinstance(row, dict) and 'actions' not in row]
        with prefetch_scopes(self.request.user, self._row_actions_perms(),
                             [obj for _row, obj in pending]):
            for row, obj in pending:
                row['actions'] = self.get_row_actions(obj)

    def _row_actions_perms(self):
        """Every permission the rules of :attr:`row_actions` ask for."""
        found = set()
        for name, rule in self.row_actions.items():
            found.update(self._row_action_perms(name, rule))
            if isinstance(rule, dict) and ('perms' in rule or 'condition' in rule):
                rule = rule.get('condition')
            found.update(condition_perms(rule))
        return sorted(found)

    def check_row_action(self, name, obj):
        """403 when ``row_actions`` refuses ``name`` (or the action it is an
        alias of) on ``obj``. :meth:`get_object` calls it with the running
        action; an ``@action`` that reads its row some other way has to."""
        names = (name,) + self.ROW_ACTION_ALIASES.get(name, ())
        if any(item in self.row_actions and not self.row_action_allowed(item, obj)
               for item in names):
            raise PermissionDenied()

    def get_object(self):
        obj = super().get_object()
        if self.row_actions:
            self.check_row_action(getattr(self, 'action', None), obj)
        return obj

    def get_save_kwargs(self, serializer, action):
        """What ``serializer.save()`` gets besides the data sent, in a create
        or an update (``action``): the owner, the tenant... Never from the
        body. A subclass adds to ``super().get_save_kwargs(...)``."""
        return {}

    def perform_create(self, serializer):
        serializer.save(**self.get_save_kwargs(serializer, 'create'))

    def perform_update(self, serializer):
        serializer.save(**self.get_save_kwargs(serializer, 'update'))

    # Declared even though it only delegates: it is the hook a subclass
    # overrides, and keeping it here puts it next to list() where it is looked
    # for.
    def retrieve(self, request, *args, **kwargs):
        return super().retrieve(request, *args, **kwargs)

    @action(detail=True, methods=['get'])
    def get_values_for_update(self, request, *args, **kwargs):
        """The values the update form starts with."""
        instance = self.get_object()
        serializer = self.get_serializer(instance)
        return Response(serializer.data)

    @action(detail=False, methods=['get'])
    def detail_template(self, request, *args, **kwargs):
        """The title and the body of the detail dialog, as doT templates."""
        data = {
            'title': 'Name <% it.name %>',
            'template': 'Description: <% it.description | safe  %>'
        }
        return Response(data)


class BaseInlineObjectManagement(ParentObjectMixin, BaseObjectManagement):
    """CRUDAL viewset for objects that belong to a parent instance.

    This is the replacement for the removed ``InlineAjaxCRUD``: instead of
    server rendered AJAX fragments, the related objects are managed with the
    regular ``ObjectCRUD`` javascript (datatable + modals) over a queryset
    restricted to a single parent object.

    Subclasses must define ``parent_model`` and ``parent_field`` (the foreign
    key on the managed model pointing at ``parent_model``)::

        class TaskManagement(BaseInlineObjectManagement):
            queryset = Task.objects.all()
            parent_model = Project
            parent_field = 'project'

    Register it under a URL carrying the parent pk::

        router.register(r'project/(?P<parent_pk>[^/.]+)/task',
                        TaskManagement, 'api-project-task')

    .. warning::

        The parent is what scopes every query and what new objects are attached
        to, so **who may use which parent is an authorization decision**. DRF's
        ``permission_classes`` are per model, not per object: they cannot tell
        one project from another. Override ``get_parent_queryset()`` to narrow
        the parents this request may address::

            def get_parent_queryset(self):
                return Project.objects.filter(owner=self.request.user)

        Without that, any user allowed to call the viewset can name any parent
        pk and read or write that parent's objects.

    ``parent_perms``, ``parent_site_field`` and ``has_parent_permission()``
    (:class:`~djgentelella.parents.ParentObjectMixin`) are checked besides, in
    every action, whatever ``get_parent_queryset()`` says.

    The parent pk is read from the URL. Accepting it from the query string or
    the request body instead (``accept_parent_pk_from_request = True``) means a
    client picks its own parent on every call, so only turn it on together with
    a ``get_parent_queryset()`` that filters by requester.
    """

    parent_field = None
    accept_parent_pk_from_request = False

    def get_parent_pk(self):
        pk = super().get_parent_pk()
        if pk is not None or not self.accept_parent_pk_from_request:
            return pk
        pk = self.request.query_params.get(self.parent_url_kwarg)
        if pk is None and isinstance(self.request.data, dict):
            pk = self.request.data.get(self.parent_url_kwarg)
        return pk

    def get_parent_object(self):
        if self.parent_model is None or self.parent_field is None:
            raise ImproperlyConfigured(
                '%s must define parent_model and parent_field' %
                self.__class__.__name__)
        return super().get_parent_object()

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        # Also for the actions that read no parent (detail_template). An empty
        # {} by action refuses them all.
        if self.parent_perms or isinstance(self.parent_perms, dict) \
                or self.parent_site_field or \
                type(self).has_parent_permission \
                is not ParentObjectMixin.has_parent_permission:
            self.get_parent_object()

    def get_queryset(self):
        queryset = super().get_queryset()
        return queryset.filter(**{self.parent_field: self.get_parent_object()})

    # Both re-pin the parent from the URL and never from the payload, so an
    # update cannot move a child under a different parent by posting another
    # parent id.
    def get_save_kwargs(self, serializer, action):
        return {**super().get_save_kwargs(serializer, action),
                self.parent_field: self.get_parent_object()}

    def get_serializer_context(self):
        context = super().get_serializer_context()
        context['parent_object'] = self.get_parent_object()
        return context


class AuthAllPermBaseObjectManagement(BaseObjectManagement):
    """An API that asks for all the ``perms`` of each action."""

    authentication_classes = (TokenAuthentication, SessionAuthentication)
    perms = {
        'list': [],
        'create': [],
        'update': [],
        'retrieve': [],
        'get_values_for_update': []
    }
    permission_classes = (AllPermissionByAction,)


class AuthAnyPermBaseObjectManagement(BaseObjectManagement):
    """An API that asks for one of the ``perms`` of each action."""

    authentication_classes = (TokenAuthentication, SessionAuthentication)
    perms = {
        'list': [],
        'create': [],
        'update': [],
        'retrieve': [],
        'get_values_for_update': []
    }
    permission_classes = (AnyPermissionByAction,)
