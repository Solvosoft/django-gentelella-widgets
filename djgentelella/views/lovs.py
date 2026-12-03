"""The screen of the lists of values kept in the database
(:mod:`djgentelella.lov_store`), under ``gt-lovs/``.

It edits the lists of the Site of the request, with the ``view``, ``add``,
``change`` and ``delete`` permissions of ``ListOfValues``. The global ones are
only listed there: they are edited in a request without a Site, by a superuser
or with ``djgentelella.change_global_lov`` besides.
"""

import json

from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.serializers.json import DjangoJSONEncoder
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _, gettext_lazy
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from djgentelella import lov_store
from djgentelella.forms.forms import GTForm
from djgentelella.jsonutils import loads as json_loads
from djgentelella.lov import code_lov
from djgentelella.models import ListOfValues
from djgentelella.scoped import has_global_perm
from djgentelella.sites import get_current_site, site_pk
from djgentelella.widgets import core as genwidgets

MAX_UPLOAD = 5 * 1024 * 1024
EXTRA_ROWS = 5


def require(request, action):
    """403 without the permission ``action`` on the lists of this scope."""
    user = request.user
    perm = 'djgentelella.%s_listofvalues' % action
    if not user.has_perm(perm):
        raise PermissionDenied
    # The global ones are of every Site: a permission of a scope does not reach them.
    if action != 'view' and get_current_site(request) is None and not (
            user.is_superuser or has_global_perm(user, perm)
            and has_global_perm(user, 'djgentelella.change_global_lov')):
        raise PermissionDenied


def scope_rows(request):
    """The lists this request may edit: those of its Site, or the global ones
    without one."""
    return ListOfValues.objects.filter(site_id=site_pk(get_current_site(request)))


class JSONText(forms.CharField):
    """JSON written as text."""

    def __init__(self, kind, **kwargs):
        self.kind = kind
        kwargs.setdefault('required', False)
        kwargs.setdefault('widget', genwidgets.Textarea(attrs={'rows': 5}))
        super().__init__(**kwargs)

    def prepare_value(self, value):
        if isinstance(value, (dict, list)):
            return json.dumps(value, indent=2, ensure_ascii=False) if value else ''
        return value

    def clean(self, value):
        text = super().clean(value)
        if not text.strip():
            return self.kind()
        try:
            found = json_loads(text)
        except ValueError:
            raise forms.ValidationError(_('It is not valid JSON.')) from None
        if not isinstance(found, self.kind):
            raise forms.ValidationError(_('It is not valid JSON.'))
        return found


class ListOfValuesForm(GTForm, forms.ModelForm):
    """A list of values, without its entries."""

    depends_on = JSONText(
        list, label=gettext_lazy('Depends on'),
        help_text=gettext_lazy('The parameters, as JSON: ["country"]'))
    perms = JSONText(list, label=gettext_lazy('Permissions'), help_text=gettext_lazy(
        'As JSON: ["app.codename"]'))
    source = JSONText(dict, label=gettext_lazy('Data source'), help_text=gettext_lazy(
        'As JSON: {"datasource": "", "value": "pk", "label": ""}'))

    class Meta:
        model = ListOfValues
        fields = ['name', 'label', 'kind', 'enabled', 'login_required', 'page_size',
                  'depends_on', 'perms', 'source']
        widgets = {
            'name': genwidgets.TextInput, 'label': genwidgets.TextInput,
            'kind': genwidgets.Select, 'enabled': genwidgets.YesNoInput,
            'login_required': genwidgets.YesNoInput,
            'page_size': genwidgets.NumberInput,
        }


class EntryForm(GTForm, forms.Form):
    """An entry of a list of values."""

    value = forms.CharField(required=False, max_length=255,
                            label=gettext_lazy('Value'),
                            widget=genwidgets.TextInput)
    label = forms.CharField(required=False, max_length=1000,
                            label=gettext_lazy('Label'), widget=genwidgets.TextInput)
    parents = JSONText(dict, label=gettext_lazy('Only when'),
                       widget=genwidgets.TextInput)
    enabled = forms.BooleanField(required=False, initial=True,
                                 label=gettext_lazy('Enabled'))

    def clean(self):
        data = super().clean()
        if bool(data.get('value')) != bool(data.get('label')) and \
                not data.get('DELETE'):
            raise forms.ValidationError(_('A value and its label go together.'))
        return data


class EntriesForm(GTForm, forms.Form):
    """The values of a long list, as JSON: one field each is more than Django takes in
    a post (``DATA_UPLOAD_MAX_NUMBER_FIELDS``)."""

    entries = JSONText(list, label=gettext_lazy('Values'), help_text=gettext_lazy(
        'As JSON: [{"value": "cr", "label": "Costa Rica"}]'),
        widget=genwidgets.Textarea(attrs={'rows': 20}))


def as_json(row):
    """Whether ``row`` has too many entries to post them as fields."""
    limit = settings.DATA_UPLOAD_MAX_NUMBER_FIELDS
    return limit is not None and (len(row.entries or []) + EXTRA_ROWS) * 5 + 30 > limit


EntryFormSet = forms.formset_factory(EntryForm, extra=EXTRA_ROWS, can_delete=True,
                                     max_num=lov_store.MAX_ENTRIES + EXTRA_ROWS,
                                     absolute_max=lov_store.MAX_ENTRIES + EXTRA_ROWS)


def entries_of(formset):
    """The entries of a valid formset."""
    result = []
    for form in formset:
        data = form.cleaned_data
        if not data.get('value') or data.get('DELETE'):
            continue
        entry = {'value': data['value'], 'label': data['label']}
        if data.get('parents'):
            entry['parents'] = data['parents']
        if not data.get('enabled'):
            entry['enabled'] = False
        result.append(entry)
    return result


@login_required
@require_GET
def lov_index(request):
    """The lists of the Site and the global ones it does not replace."""
    require(request, 'view')
    site = get_current_site(request)
    rows = list(scope_rows(request))
    own = {row.name for row in rows}
    others = [] if site is None else [
        row for row in ListOfValues.objects.filter(site__isnull=True)
        if row.name not in own]
    user = request.user
    return render(request, 'gentelella/lovs/index.html', {
        'rows': rows, 'others': others, 'site': site,
        'ignored': {row.name for row in rows + others
                    if code_lov(row.name) and not code_lov(row.name).overridable},
        'can_edit': can(request, 'change'), 'can_add': can(request, 'add'),
        'can_delete': can(request, 'delete'),
        'can_translate': user.has_perm('djgentelella.change_lovtranslation')})


def can(request, action):
    """Whether the user may do ``action`` with the lists."""
    try:
        require(request, action)
    except PermissionDenied:
        return False
    return True


@login_required
@require_http_methods(['GET', 'POST'])
def lov_edit(request, pk=None):
    """Add or change a list."""
    require(request, 'add' if pk is None else 'change')
    row = ListOfValues(site=get_current_site(request)) if pk is None \
        else get_object_or_404(scope_rows(request), pk=pk)
    posted = request.POST if request.method == 'POST' else None
    form = ListOfValuesForm(posted, instance=row)
    long = EntriesForm(posted, prefix='long', initial={'entries': row.entries}) \
        if as_json(row) else None
    initial = [
        {'value': entry['value'], 'label': entry['label'],
         'parents': entry.get('parents') or '', 'enabled': entry.get('enabled', True)}
        for entry in row.entries or []]
    formset = EntryFormSet(posted, prefix='entries', initial=initial) \
        if long is None else None
    if posted is not None and form.is_valid() and (
            formset if long is None else long).is_valid():
        row = form.save(commit=False)
        row.entries = entries_of(formset) if long is None \
            else long.cleaned_data['entries']
        row.updated_by = request.user
        errors = lov_store.lov_errors(row.as_data(), site=row.site, user=request.user)
        if scope_rows(request).filter(name=row.name).exclude(pk=row.pk).exists():
            form.add_error('name', _('There is already a list with that name.'))
        elif errors:
            for error in errors:
                form.add_error(None, '%s: %s' % (error.path.lstrip('$.') or '-',
                                                 error.message))
        else:
            row.save()
            messages.success(request, _('The list was saved.'))
            return redirect('gt_lovs_edit', pk=row.pk)
    return render(request, 'gentelella/lovs/form.html', {
        'form': form, 'formset': formset, 'long': long, 'row': row})


@login_required
@require_POST
def lov_delete(request, pk):
    """Delete a list."""
    require(request, 'delete')
    lov_store.delete_lov(get_object_or_404(scope_rows(request), pk=pk))
    messages.success(request, _('The list was deleted.'))
    return redirect('gt_lovs')


@login_required
@require_GET
def lov_export(request):
    """Download the lists as JSON."""
    require(request, 'view')
    data = lov_store.export_lovs(get_current_site(request),
                                 request.GET.getlist('name') or None)
    response = HttpResponse(json.dumps(data, indent=2, ensure_ascii=False,
                                       cls=DjangoJSONEncoder),
                            content_type='application/json')
    response['Content-Disposition'] = 'attachment; filename="lovs.json"'
    return response


@login_required
@require_POST
def lov_import(request):
    """Load the lists of a JSON file."""
    require(request, 'add')
    require(request, 'change')
    upload = request.FILES.get('file')
    if upload is None or upload.size > MAX_UPLOAD:
        messages.error(request, _('Choose a JSON file of at most %d MB.')
                       % (MAX_UPLOAD // (1024 * 1024)))
        return redirect('gt_lovs')
    try:
        data = json_loads(upload.read().decode('utf-8'))
    except (UnicodeDecodeError, ValueError):
        messages.error(request, _('The file is not valid JSON.'))
        return redirect('gt_lovs')
    if request.POST.get('dry_run'):
        errors = lov_store.validate_lovs(data, get_current_site(request), request.user)
        if not errors:
            messages.info(request, _('The file is valid.'))
    else:
        summary, errors = lov_store.import_lovs(data, get_current_site(request),
                                                request.user)
        if not errors:
            messages.success(request, _('Imported: %(created)d new lists and '
                                        '%(updated)d changed.') % summary)
    for error in errors[:50]:
        messages.error(request, str(error))
    return redirect('gt_lovs')
