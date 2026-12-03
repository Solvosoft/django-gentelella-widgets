# encoding: utf-8

"""
Free as freedom will be 26/8/2016

@author: luisza
"""

import types
import warnings

from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import Permission
from django.contrib.contenttypes.models import ContentType
from django.db import router, transaction
from django.db.models.query_utils import Q
from django.http.response import HttpResponseForbidden, HttpResponseRedirect
from django.shortcuts import get_object_or_404
from django.template.loader import render_to_string
from django.urls import re_path
from django.urls.base import reverse, reverse_lazy
from django.urls.exceptions import NoReverseMatch
from django.utils.translation import gettext_lazy as _
from django.views import View
from django.views.generic import (
    CreateView,
    DeleteView,
    DetailView,
    ListView,
    UpdateView,
)

from djgentelella.authorization import evaluate_condition
from djgentelella.designs.conditions import without_hidden
from djgentelella.locking import lock_form_class

from ..forms.decorators import decore_form_instance
from . import utils
from .filter import get_filters


class CRUDMixin(object):
    """What every view of a :class:`CRUDView` shares.

    **Conditions** (:mod:`djgentelella.authorization`): ``column_conditions``
    (``{field: condition}``) and ``action_conditions`` (``{view: condition}``,
    views ``create``, ``detail``, ``update`` and ``delete``) say which
    columns and pages exist for the request. A hidden column leaves the
    list, the detail, the search, the filters, the ordering and the update
    form; a refused page loses its links and answers 403. The three hooks
    below are where a view decides them; by default they evaluate those
    conditions without an object, once per request.
    """

    column_conditions = None
    action_conditions = None
    #: ``{field: header}`` of the list and the detail, instead of the name of
    #: the field; lazy texts are fine.
    column_labels = None

    def get_condition_object(self):
        """The object the column and action conditions are evaluated with:
        none by default. A view about a parent object can return it; it is
        called at most once per request (:meth:`condition_object`)."""
        return None

    def condition_object(self):
        """:meth:`get_condition_object`, computed once per request: the
        columns and the actions share it, so a hook that queries the
        database runs its query once."""
        if '_gt_condition_object' not in self.__dict__:
            self._gt_condition_object = self.get_condition_object()
        return self._gt_condition_object

    def get_hidden_columns(self):
        """The columns of ``column_conditions`` whose condition does not
        hold for the request, as a set."""
        if '_gt_hidden_columns' not in self.__dict__:
            conditions = self.column_conditions or {}
            obj = self.condition_object() if conditions else None
            self._gt_hidden_columns = {
                name for name, cond in conditions.items()
                if not evaluate_condition(cond, self.request, obj)}
        return self._gt_hidden_columns

    def get_denied_actions(self):
        """The views of ``action_conditions`` whose condition does not hold
        for the request, as a set."""
        if '_gt_denied_actions' not in self.__dict__:
            conditions = self.action_conditions or {}
            obj = self.condition_object() if conditions else None
            self._gt_denied_actions = {
                name for name, cond in conditions.items()
                if not evaluate_condition(cond, self.request, obj)}
        return self._gt_denied_actions

    def setup(self, request, *args, **kwargs):
        super().setup(request, *args, **kwargs)
        hidden = self.get_hidden_columns()
        if hidden and getattr(self, 'search_fields', None):
            self.search_fields = [name for name in self.search_fields
                                  if name.split('__')[0] not in hidden]

    def get_form(self, *args, **kwargs):
        form = super().get_form(*args, **kwargs)
        if self.view_type == 'update':
            # An update neither shows nor writes a hidden column; create
            # still takes it, the object needs its value.
            for name in self.get_hidden_columns():
                form.fields.pop(name, None)
        return form

    def get_queryset(self):
        queryset = super().get_queryset()
        hidden = self.get_hidden_columns()
        if hidden:
            # The order of the rows would tell the hidden values apart.
            ordering = list(queryset.query.order_by
                            or queryset.model._meta.ordering)
            shown = without_hidden(ordering, hidden)
            if shown != ordering:
                # With nothing left the queryset is unordered, and the view
                # that subclasses this one gives it its default order -- the
                # same one it uses with nothing hidden, so a condition that
                # hides a column does not reorder the rows.
                queryset = queryset.order_by(*shown)
        return queryset

    def get_template_names(self):
        dev = []
        base_name = '%s/%s/' % (self.model._meta.app_label,
                                self.model.__name__.lower())
        dev.append(base_name + self.template_name)
        dev.append(self.template_name)
        base = self.template_name.split('/')[-1]
        dev.append('gentelella/cruds/' + base)

        return dev

    def get_search_fields(self, context):
        try:
            context['search'] = self.search_fields
        except AttributeError:
            context['search'] = False
        if self.view_type == 'list' and 'q' in self.request.GET:
            context['q'] = self.request.GET.get('q', '')

    def get_filters(self, context):
        filter_params = []
        if self.view_type == 'list' and self.list_filter:
            filters = get_filters(self.model, self.list_filter, self.request,
                                  self.get_hidden_columns())
            context['filters'] = filters
            for filter in filters:
                param = filter.get_params(self.related_fields or [])
                if param:
                    filter_params += param

        if filter_params:
            if self.getparams:
                self.getparams += '&'
            self.getparams += '&'.join(filter_params)

    def validate_user_perms(self, user, perm, view):
        if isinstance(perm, types.FunctionType):
            return perm(user, view)
        return user.has_perm(perm)

    def get_check_perms(self, context):
        user = self.request.user
        available_perms = {}
        for perm in self.all_perms:
            if self.check_perms:
                if perm in self.views_available:
                    available_perms[perm] = all([
                        self.validate_user_perms(user, x, perm)
                        for x in self.all_perms[perm]])
                else:
                    available_perms[perm] = False
            else:
                available_perms[perm] = True
        for view in self.get_denied_actions():
            if view in available_perms:
                available_perms[view] = False
        context['crud_perms'] = available_perms

    def get_urls_and_fields(self, context):
        include = None
        if hasattr(self, 'display_fields') and self.view_type == 'detail':
            include = self.display_fields

        if hasattr(self, 'list_fields') and self.view_type == 'list':
            include = self.list_fields

        context['fields'] = utils.get_fields(self.model, include=include)
        for name in self.get_hidden_columns():
            context['fields'].pop(name, None)
        for name, text in (self.column_labels or {}).items():
            if text and name in context['fields']:
                context['fields'][name][0] = text
        if hasattr(self, 'object') and self.object:
            for action in utils.INSTANCE_ACTIONS:
                try:
                    nurl = utils.crud_url_name(self.model, action)
                    if self.namespace:
                        nurl = self.namespace + ':' + nurl
                    url = reverse(nurl, kwargs={'pk': self.object.pk})
                except NoReverseMatch:
                    url = None
                context['url_%s' % action] = url

        for action in utils.LIST_ACTIONS:
            try:
                nurl = utils.crud_url_name(self.model, action)
                if self.namespace:
                    nurl = self.namespace + ':' + nurl
                url = reverse(nurl)
            except NoReverseMatch:
                url = None
            context['url_%s' % action] = url

    def get_context_data(self, **kwargs):
        """
        Adds available urls and names.
        """

        context = super(CRUDMixin, self).get_context_data(**kwargs)
        context.update({
            'model_verbose_name': self.model._meta.verbose_name,
            'model_verbose_name_plural': self.model._meta.verbose_name_plural,
            'namespace': self.namespace
        })
        context.update({'blocks': self.template_blocks})

        if 'object' not in context:
            context['object'] = self.model

        self.get_urls_and_fields(context)
        self.get_check_perms(context)
        self.get_search_fields(context)
        self.get_filters(context)

        context['views_available'] = self.views_available
        if self.view_type == 'list':
            context['paginate_template'] = self.paginate_template
            context['paginate_position'] = self.paginate_position

        context['template_father'] = self.template_father

        context.update(self.context_rel)
        context['getparams'] = '?' + self.getparams
        context['getparams'] += '&' if self.getparams else ''
        return context

    def dispatch(self, request, *args, **kwargs):
        self.related_fields = self.related_fields or []
        self.context_rel = {}
        getparams = []
        self.getparams = ''
        for related in self.related_fields:
            pk = self.request.GET.get(related, '')
            if pk:
                Classrelated = utils.get_related_class_field(
                    self.model, related)
                self.context_rel[related] = get_object_or_404(
                    Classrelated, pk=pk)
                getparams.append('%s=%s' % (
                    related, str(self.context_rel[related].pk)))

        if getparams:
            self.getparams = '&'.join(getparams)
        for perm in self.perms:
            if not self.validate_user_perms(request.user, perm,
                                            self.view_type):
                return HttpResponseForbidden(render_to_string(
                    'gentelella/cruds/403.html', request=request
                ))
        if self.view_type in self.get_denied_actions():
            return HttpResponseForbidden(render_to_string(
                'gentelella/cruds/403.html', request=request))
        return View.dispatch(self, request, *args, **kwargs)


class CRUDView(object):
    """
        CRUDView is a generic way to provide create, list, detail, update,
        delete views in one class,
        you can inherit for it and manage login_required, model perms,
        pagination, update and add forms
        how to use:

        In views

        .. code:: python

            from testapp.models import Customer
            from cruds_adminlte.crud import CRUDView
            class Myclass(CRUDView):
                model = Customer

        In urls.py

        .. code:: python
            myview = Myclass()
            urlpatterns = [
                re_path('path', include(myview.get_urls()))  # also support
                                                         # namespace
            ]

        The default behavior is check_login = True and check_perms=True but
        you can turn off with

        .. code:: python
            from testapp.models import Customer
            from cruds_adminlte.crud import CRUDView

            class Myclass(CRUDView):
                model = Customer
                check_login = False
                check_perms = False

        You also can defined extra perms with

        .. code:: python

            class Myclass(CRUDView):
                model = Customer
                perms = { 'create': ['applabel.mycustom_perm'],
                          'list': [],
                          'delete': [],
                          'update': [],
                          'detail': []
                        }
        If check_perms = True we will add default django model perms
         (<applabel>.[add|change|delete|view]_<model>)

        You can also overwrite add and update forms

        .. code:: python

            class Myclass(CRUDView):
                model = Customer
                add_form = MyFormClass
                update_form = MyFormClass

        And of course overwrite base template name

        .. code:: python

            class Myclass(CRUDView):
                model = Customer
                template_name_base = "mybase"

        Remember basename is generated like app_label/modelname if
        template_name_base is set as None and
        'cruds' by default so template loader search this structure

        basename + '/create.html'
        basename + '/detail.html'
        basename + '/update.html'
        basename + '/list.html'
        basename + '/delete.html'
        Note: also import <applabel>/<model>/<basename>/<view type>.html

        Using namespace

        In views

        .. code:: python

            from testapp.models import Customer
            from cruds_adminlte.crud import CRUDView
            class Myclass(CRUDView):
                model = Customer
                namespace = "mynamespace"

        In urls.py

        .. code:: python

            myview = Myclass()
            urlpatterns = [
                re_path('path', include(myview.get_urls(),
                                    namespace="mynamespace"))
            ]

        If you want to filter views add views_available list

        .. code:: python
            class Myclass(CRUDView):
                model = Customer
                views_available = ['create', 'list', 'delete',
                                   'update', 'detail']

    """

    model = None
    template_name_base = 'cruds'
    template_blocks = {}
    namespace = None
    fields = '__all__'
    urlprefix = ''
    check_login = True
    check_perms = True
    paginate_by = 10
    paginate_template = 'gentelella/cruds/pagination/prev_next.html'
    paginate_position = 'Bottom'
    update_form = None
    add_form = None
    display_fields = None
    list_fields = None
    views_available = None
    template_father = 'gentelella/base.html'
    search_fields = None
    split_space_search = False
    related_fields = None
    list_filter = None
    mixin = CRUDMixin
    form_widget_exclude = []
    #: ``{field: condition}`` and ``{view: condition}`` of
    #: :mod:`djgentelella.authorization`: see :class:`CRUDMixin`.
    column_conditions = None
    action_conditions = None
    #: ``{field: header}`` of the list and the detail, instead of the name of
    #: the field; lazy texts are fine.
    column_labels = None
    #: Optimistic locking of the update view (:mod:`djgentelella.locking`):
    #: its form carries the version it read, and saving an object somebody
    #: else changed in between is a form error instead of overwriting it.
    optimistic_lock = False
    #: With ``optimistic_lock``, a form posted without the version it read is
    #: refused too (``OptimisticLockFormMixin.optimistic_lock_required``).
    optimistic_lock_required = False

    """
    It's obligatory this structure
        perms = {
        'create': [],
        'list': [],
        'delete': [],
        'update': [],
        'detail': []
        }
    """
    perms = None

    #  DECORATORS

    def check_decorator(self, viewclass):
        if self.check_login:
            return login_required(viewclass)
        return viewclass

    def decorator_create(self, viewclass):
        return self.check_decorator(viewclass)

    def decorator_detail(self, viewclass):
        return self.check_decorator(viewclass)

    def decorator_list(self, viewclass):
        return self.check_decorator(viewclass)

    def decorator_update(self, viewclass):
        return self.check_decorator(viewclass)

    def decorator_delete(self, viewclass):
        return self.check_decorator(viewclass)

    #  GET GENERIC CLASS

    def get_create_view_class(self):
        return CreateView

    def get_create_view(self):
        CreateViewClass = self.get_create_view_class()

        class OCreateView(self.mixin, CreateViewClass):
            namespace = self.namespace
            perms = self.perms['create']
            all_perms = self.perms
            column_conditions = self.column_conditions
            column_labels = self.column_labels
            action_conditions = self.action_conditions
            form_class = self.add_form
            view_type = 'create'
            views_available = self.views_available[:]
            check_perms = self.check_perms
            template_father = self.template_father
            template_blocks = self.template_blocks
            related_fields = self.related_fields
            form_widget_exclude = self.form_widget_exclude

            def form_valid(self, form):
                if not self.related_fields:
                    return super(OCreateView, self).form_valid(form)

                self.object = form.save(commit=False)
                for key, value in self.context_rel.items():
                    setattr(self.object, key, value)
                self.object.save()
                return HttpResponseRedirect(self.get_success_url())

            def get_success_url(self):
                url = super(OCreateView, self).get_success_url()
                if (self.getparams):  # fixed filter create action
                    url += '?' + self.getparams
                return url

            def get_form(self):
                form = super().get_form()
                form = decore_form_instance(
                    form, exclude=self.form_widget_exclude)
                return form

        return OCreateView

    def get_detail_view_class(self):
        return DetailView

    def get_detail_view(self):
        ODetailViewClass = self.get_detail_view_class()

        class ODetailView(self.mixin, ODetailViewClass):
            namespace = self.namespace
            perms = self.perms['detail']
            all_perms = self.perms
            column_conditions = self.column_conditions
            column_labels = self.column_labels
            action_conditions = self.action_conditions
            view_type = 'detail'
            display_fields = self.display_fields
            views_available = self.views_available[:]
            check_perms = self.check_perms
            template_father = self.template_father
            template_blocks = self.template_blocks
            related_fields = self.related_fields
            form_widget_exclude = self.form_widget_exclude

            def get_success_url(self):
                url = super(ODetailView, self).get_success_url()
                if (self.getparams):  # fixed filter detail action
                    url += '?' + self.getparams
                return url

        return ODetailView

    def get_update_view_class(self):
        return UpdateView

    def get_update_view(self):
        EditViewClass = self.get_update_view_class()

        class OEditView(self.mixin, EditViewClass):
            namespace = self.namespace
            perms = self.perms['update']
            form_class = self.update_form
            all_perms = self.perms
            column_conditions = self.column_conditions
            column_labels = self.column_labels
            action_conditions = self.action_conditions
            view_type = 'update'
            views_available = self.views_available[:]
            check_perms = self.check_perms
            template_father = self.template_father
            template_blocks = self.template_blocks
            related_fields = self.related_fields
            form_widget_exclude = self.form_widget_exclude
            optimistic_lock = self.optimistic_lock
            optimistic_lock_required = self.optimistic_lock_required

            def get_form_class(self):
                form_class = super().get_form_class()
                if self.optimistic_lock:
                    form_class = lock_form_class(form_class)
                    if self.optimistic_lock_required and \
                            not form_class.optimistic_lock_required:
                        form_class = type(form_class.__name__, (form_class,), {
                            '__module__': form_class.__module__,
                            'optimistic_lock_required': True})
                return form_class

            def post(self, request, *args, **kwargs):
                if not self.optimistic_lock:
                    return super().post(request, *args, **kwargs)
                # The form re-reads the row with select_for_update() while
                # validating: the lock has to last until the save.
                with transaction.atomic(using=router.db_for_write(self.model)):
                    return super().post(request, *args, **kwargs)

            def form_valid(self, form):
                if not self.related_fields:
                    return super(OEditView, self).form_valid(form)

                self.object = form.save(commit=False)
                for key, value in self.context_rel.items():
                    setattr(self.object, key, value)
                self.object.save()
                return HttpResponseRedirect(self.get_success_url())

            def get_success_url(self):
                url = super(OEditView, self).get_success_url()
                if (self.getparams):  # fixed filter edit action
                    url += '?' + self.getparams
                return url

            def get_form(self):
                form = super().get_form()
                form = decore_form_instance(
                    form, exclude=self.form_widget_exclude)
                return form

        return OEditView

    def get_list_view_class(self):
        return ListView

    def get_list_view(self):
        OListViewClass = self.get_list_view_class()

        class OListView(self.mixin, OListViewClass):
            namespace = self.namespace
            perms = self.perms['list']
            all_perms = self.perms
            column_conditions = self.column_conditions
            column_labels = self.column_labels
            action_conditions = self.action_conditions
            list_fields = self.list_fields
            view_type = 'list'
            paginate_by = self.paginate_by
            views_available = self.views_available[:]
            check_perms = self.check_perms
            template_father = self.template_father
            template_blocks = self.template_blocks
            search_fields = self.search_fields
            split_space_search = self.split_space_search
            related_fields = self.related_fields
            paginate_template = self.paginate_template
            paginate_position = self.paginate_position
            list_filter = self.list_filter

            def get_listfilter_queryset(self, queryset):
                if self.list_filter:
                    filters = get_filters(
                        self.model, self.list_filter, self.request,
                        self.get_hidden_columns())
                    for filter in filters:
                        queryset = filter.get_filter(queryset)

                return queryset

            def search_queryset(self, query):
                if self.split_space_search is True:
                    self.split_space_search = ' '

                if self.search_fields and 'q' in self.request.GET:
                    # PostgreSQL takes no NUL in a text.
                    q = self.request.GET.get('q').replace('\0', '')
                    if self.split_space_search:
                        q = q.split(self.split_space_search)
                    elif q:
                        q = [q]
                    sfilter = None
                    for field in self.search_fields:
                        for qsearch in q:
                            if field not in self.context_rel:
                                if sfilter is None:
                                    sfilter = Q(**{field: qsearch})
                                else:
                                    sfilter |= Q(**{field: qsearch})
                    if sfilter is not None:
                        query = query.filter(sfilter)

                if self.related_fields:
                    query = query.filter(**self.context_rel)
                return query

            def get_success_url(self):
                url = super(OListView, self).get_success_url()
                if (self.getparams):  # fixed filter detail action
                    url += '?' + self.getparams
                return url

            def get_queryset(self):
                queryset = super(OListView, self).get_queryset()
                queryset = self.search_queryset(queryset)
                queryset = self.get_listfilter_queryset(queryset)
                if not queryset.ordered:
                    # A model without Meta.ordering: paginating it unordered
                    # can repeat or skip rows between pages.
                    queryset = queryset.order_by('pk')
                return queryset

        return OListView

    def get_delete_view_class(self):
        return DeleteView

    def get_delete_view(self):
        ODeleteClass = self.get_delete_view_class()

        class ODeleteView(self.mixin, ODeleteClass):
            namespace = self.namespace
            perms = self.perms['delete']
            all_perms = self.perms
            column_conditions = self.column_conditions
            column_labels = self.column_labels
            action_conditions = self.action_conditions
            view_type = 'delete'
            views_available = self.views_available[:]
            check_perms = self.check_perms
            template_father = self.template_father
            template_blocks = self.template_blocks
            related_fields = self.related_fields

            def get_success_url(self):
                url = super(ODeleteView, self).get_success_url()
                if (self.getparams):  # fixed filter delete action
                    url += '?' + self.getparams
                return url

        return ODeleteView

    #  INITIALIZERS
    def initialize_create(self, basename):
        OCreateView = self.get_create_view()
        url = utils.crud_url_name(
            self.model, 'list', prefix=self.urlprefix)
        if self.namespace:
            url = self.namespace + ':' + url

        fields = self.fields
        if self.add_form:
            fields = None
        self.create = self.decorator_create(OCreateView.as_view(
            model=self.model,
            fields=fields,
            success_url=reverse_lazy(url),
            template_name=basename
        ))

    def initialize_detail(self, basename):
        ODetailView = self.get_detail_view()
        self.detail = self.decorator_detail(
            ODetailView.as_view(
                model=self.model,
                template_name=basename
            ))

    def initialize_update(self, basename):
        OUpdateView = self.get_update_view()
        url = utils.crud_url_name(
            self.model, 'list', prefix=self.urlprefix)
        if self.namespace:
            url = self.namespace + ':' + url
        fields = self.fields
        if self.update_form:
            fields = None
        self.update = self.decorator_update(OUpdateView.as_view(
            model=self.model,
            fields=fields,
            success_url=reverse_lazy(url),
            template_name=basename
        ))

    def initialize_list(self, basename):
        OListView = self.get_list_view()
        self.list = self.decorator_list(OListView.as_view(
            model=self.model,
            template_name=basename
        ))

    def initialize_delete(self, basename):
        ODeleteView = self.get_delete_view()
        url = utils.crud_url_name(
            self.model, 'list', prefix=self.urlprefix)
        if self.namespace:
            url = self.namespace + ':' + url
        self.delete = self.decorator_delete(ODeleteView.as_view(
            model=self.model,
            success_url=reverse_lazy(url),
            template_name=basename
        ))

    def get_base_name(self):
        ns = self.template_name_base
        if not self.template_name_base:
            ns = '%s/%s' % (
                self.model._meta.app_label,
                self.model.__name__.lower())
        return ns

    def check_create_perm(self, applabel, name):
        notfollow = False
        try:
            model, _created = ContentType.objects.get_or_create(
                app_label=applabel, model=name)
        except Exception:  # noqa: BLE001 -- without its tables there is no permission
            notfollow = True
        if not notfollow and not Permission.objects.filter(
            content_type=model, codename='view_%s' %
                                         (name,)).exists():
            Permission.objects.create(
                content_type=model,
                codename='view_%s' % (name,),
                name=_('Can see available %s' % (name,)))

    def initialize_perms(self):
        if self.perms is None:
            self.perms = {
                'create': [],
                'list': [],
                'delete': [],
                'update': [],
                'detail': []

            }
        applabel = self.model._meta.app_label
        name = self.model.__name__.lower()
        if self.check_perms:
            self.check_create_perm(applabel, name)
            self.perms['create'].append('%s.add_%s' % (applabel, name))
            self.perms['update'].append('%s.change_%s' % (applabel, name))
            self.perms['delete'].append('%s.delete_%s' % (applabel, name))
            # maybe other default perm can be here
            self.perms['list'].append('%s.view_%s' % (applabel, name))
            self.perms['detail'].append('%s.view_%s' % (applabel, name))

    def initialize_views_available(self):
        if self.views_available is None:
            self.views_available = [
                'create', 'list', 'delete', 'update', 'detail']

    def __init__(
        self, namespace=None, model=None, template_name_base=None,
        mixin=None
    ):
        if namespace:
            self.namespace = namespace
        if model:
            self.model = model
        if template_name_base:
            self.template_name_base = template_name_base
        if mixin:
            self.mixin = mixin

        basename = self.get_base_name()
        self.initialize_views_available()
        self.initialize_perms()
        if 'create' in self.views_available:
            self.initialize_create(basename + '/create.html')

        if 'detail' in self.views_available:
            self.initialize_detail(basename + '/detail.html')

        if 'update' in self.views_available:
            self.initialize_update(basename + '/update.html')

        if 'list' in self.views_available:
            self.initialize_list(basename + '/list.html')

        if 'delete' in self.views_available:
            self.initialize_delete(basename + '/delete.html')

    def get_urls(self):
        # `inlines` used to add a set of InlineAjaxCRUD urls here. Both are gone
        # in 0.6.0, and a subclass that still defines it gets no error at all:
        # the urls simply stop existing and its templates fail later, in an
        # unrelated `reverse`. Say so at the place that used to honour it.
        if getattr(self, 'inlines', None):
            warnings.warn(
                '%s.inlines is ignored: InlineAjaxCRUD was removed in '
                'djgentelella 0.6.0 and no inline urls are registered. Port it '
                'to djgentelella.objectmanagement.BaseInlineObjectManagement '
                '(see docs/source/object_management.rst).'
                % self.__class__.__name__,
                DeprecationWarning, stacklevel=2)

        pre = ''
        try:
            if self.cruds_url:
                pre = '%s/' % self.cruds_url
        except AttributeError:
            pre = ''
        base_name = '%s%s/%s' % (pre, self.model._meta.app_label,
                                 self.model.__name__.lower())
        myurls = []
        if 'list' in self.views_available:
            myurls.append(
                re_path(
                    '^%s/list$' %
                    (base_name,), self.list, name=utils.crud_url_name(
                        self.model, 'list', prefix=self.urlprefix)))
        if 'create' in self.views_available:
            myurls.append(
                re_path(
                    '^%s/create$' %
                    (base_name,), self.create, name=utils.crud_url_name(
                        self.model, 'create', prefix=self.urlprefix)))
        if 'detail' in self.views_available:
            myurls.append(
                re_path(
                    '^%s/(?P<pk>[^/]+)$' %
                    (base_name,), self.detail, name=utils.crud_url_name(
                        self.model, 'detail', prefix=self.urlprefix)))
        if 'update' in self.views_available:
            myurls.append(
                re_path(
                    '^%s/(?P<pk>[^/]+)/update$' %
                    (base_name,), self.update, name=utils.crud_url_name(
                        self.model, 'update', prefix=self.urlprefix)))
        if 'delete' in self.views_available:
            myurls.append(
                re_path(
                    r'^%s/(?P<pk>[^/]+)/delete$' %
                    (base_name,), self.delete, name=utils.crud_url_name(
                        self.model, 'delete', prefix=self.urlprefix)))

        return myurls


class UserCRUDView(CRUDView):
    """A CRUD of the objects of the user of the request."""

    def get_create_view(self):
        View = super(UserCRUDView, self).get_create_view()

        class UCreateView(View):

            def form_valid(self, form):
                self.object = form.save(commit=False)
                self.object.user = self.request.user
                self.object.save()
                return HttpResponseRedirect(self.get_success_url())

        return UCreateView

    def get_update_view(self):
        View = super(UserCRUDView, self).get_update_view()

        class UUpdateView(View):

            def form_valid(self, form):
                self.object = form.save(commit=False)
                self.object.user = self.request.user
                self.object.save()
                return HttpResponseRedirect(self.get_success_url())

        return UUpdateView

    def get_list_view(self):
        View = super(UserCRUDView, self).get_list_view()

        class UListView(View):

            def get_queryset(self):
                queryset = super(UListView, self).get_queryset()
                queryset = queryset.filter(user=self.request.user)
                return queryset

        return UListView
