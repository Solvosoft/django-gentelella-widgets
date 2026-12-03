"""Flows written as JSON: the format of ``schema_v2.json``, loaded at runtime.

:func:`build_flow` turns a document into the same
:class:`~djgentelella.flows.base.Flow` a Python class declares, so the engine,
the pages and the diagram do not tell them apart. Python callables have a
JSON spelling each:

* a condition is the name of a function registered with
  :func:`~djgentelella.flows.conditions.register_condition` (or a dotted
  path), ``{"function": name}``, or a condition of
  :mod:`djgentelella.authorization` (checked by :func:`validate_conditions`
  when publishing);
* an action is ``{"action": "<name>", "props": {...}}``
  (:func:`~djgentelella.flows.actions.action_from_json`);
* a transition's form is the dotted path of its class; a ``human_task``'s,
  the name of a form registered with
  :func:`~djgentelella.flows.taskforms.register_task_form` or the dotted path
  of its class. Both paths have to be allowed
  (:mod:`djgentelella.flows.callables`);
* a duration is seconds or ISO 8601 (``"P2D"``, ``"PT4H"``).

:func:`publish_definition` stores a document as a new version of a
:class:`~djgentelella.flows.models.FlowDefinition`; ``manage.py
gtflows_publish <file.json>`` does it from a file.
"""

from django.apps import apps
from django.core.exceptions import ImproperlyConfigured
from django.db import transaction
from django.db.models import Max
from django.utils.module_loading import import_string
from django.utils.translation import gettext as _

from djgentelella.flows.actions import action_from_json
from djgentelella.flows.activities import TYPES
from djgentelella.flows.base import Deadline, Flow, Transition
from djgentelella.flows.callables import (
    DocumentError,
    blocked_form,
    guard_action,
    guard_condition,
    is_allowed,
    validate_callables,
)
from djgentelella.flows.conditions import check_condition
from djgentelella.flows.models import FlowDefinition
from djgentelella.flows.schema import CURRENT, validate_document
from djgentelella.flows.taskforms import (
    BlockedTaskForm,
    is_task_form_allowed,
    validate_task_forms,
)
from djgentelella.flows.utils import to_timedelta
from djgentelella.sites import lock_scope, resolve_site, site_pk

#: The keys of an activity that are not arguments of its class.
COMMON = ('id', 'type', 'label', 'help_text', 'on_enter', 'on_exit', 'icon',
          'css_class')
#: Which keys each type takes, besides the common ones.
ARGUMENTS = {
    'state': ('deadline',),
    'switch': ('cases', 'default'),
    'action': ('actions', 'next'),
    'wait': ('after', 'until', 'signal', 'next'),
    'parallel': ('branches',),
    'join': ('wait_for', 'next'),
    'subflow': ('flow', 'obj', 'variables', 'next', 'outcomes'),
    'human_task': ('title', 'description', 'owners', 'groups', 'outcomes', 'next',
                   'priority', 'due', 'on_expire', 'each', 'min', 'form'),
}


def actions(specs):
    """The actions of a JSON definition."""
    return [guard_action(action_from_json(spec), 'call action')
            for spec in specs or ()]


def guarded_cases(cases, activity_id):
    """The cases of a ``switch``, with the callables they name checked when
    they run (:mod:`djgentelella.flows.callables`)."""
    return [dict(case, condition=guard_condition(
        case['condition'], 'case of %s' % activity_id))
        if isinstance(case, dict) and 'condition' in case else case
        for case in cases or ()]


def deadline(spec):
    """The deadline of a JSON definition."""
    return Deadline(to_timedelta(spec['after']), transition=spec.get('transition'),
                    actions=actions(spec.get('actions')))


def activity(spec):
    """An activity of a JSON definition."""
    kind = spec.get('type', 'state')
    extra = sorted(set(spec) - set(COMMON) - set(ARGUMENTS[kind]))
    if extra:
        raise ImproperlyConfigured(
            _('Activity %(id)r (%(kind)s) does not take %(keys)s') % {
                'id': spec['id'], 'kind': kind, 'keys': ', '.join(extra)})
    kwargs = {key: spec[key] for key in ARGUMENTS[kind] if key in spec}
    if kind == 'state' and 'deadline' in kwargs:
        kwargs['deadline'] = deadline(kwargs['deadline'])
    if kind == 'action':
        kwargs['actions'] = actions(kwargs.get('actions'))
    if kind == 'switch':
        kwargs['cases'] = guarded_cases(kwargs.get('cases'), spec['id'])
    if kind == 'human_task' and kwargs.get('form') and \
            not is_task_form_allowed(kwargs['form']):
        kwargs['form'] = BlockedTaskForm(kwargs['form'], 'form of %s' % spec['id'])
    return TYPES[kind](spec['id'], spec.get('label'), on_enter=actions(
        spec.get('on_enter')), on_exit=actions(spec.get('on_exit')),
        help_text=spec.get('help_text', ''), icon=spec.get('icon', ''),
        css_class=spec.get('css_class', ''), **kwargs)


def transition(spec):
    """A transition of a JSON definition."""
    kwargs = {key: value for key, value in spec.items()
              if key not in ('name', 'source', 'target', 'actions', 'form')}
    if 'condition' in kwargs:
        kwargs['condition'] = guard_condition(
            kwargs['condition'], 'condition of %s' % spec['name'])
    form = transition_form(spec, kwargs)
    return Transition(spec['name'], spec['source'], spec['target'], form=form,
                      actions=actions(spec.get('actions')), **kwargs)


def transition_form(spec, kwargs):
    """The form class of a transition; one that is not allowed blocks the
    transition instead (:mod:`djgentelella.flows.callables`)."""
    path = spec.get('form')
    if not path:
        return None
    if not is_allowed(path):
        kwargs['condition'] = blocked_form(path, 'form of %s' % spec['name'])
        return None
    return import_string(path)


def invalid_definition(errors):
    """The ImproperlyConfigured of a flow document, with every problem."""
    return ImproperlyConfigured(_('Invalid flow definition: %s') % '; '.join(
        str(error) for error in errors))


def build_flow(document, definition=None):
    """The :class:`Flow` of a JSON ``document``; ImproperlyConfigured, with
    every problem found, when it is not valid."""
    errors = validate_document(document)
    if errors:
        raise invalid_definition(errors)
    try:
        model = apps.get_model(document['model'])
    except (LookupError, ValueError):
        raise ImproperlyConfigured(_('Unknown model %r') % (document['model'],)) \
            from None
    attributes = {
        'name': document['name'], 'title': document.get('title', ''),
        'model': model, 'initial': document['initial'],
        'states': [activity(spec) for spec in document['states']],
        'transitions': [transition(spec) for spec in document.get('transitions', ())],
        'final_states': document.get('final_states'),
        'variables': document.get('variables', {}),
        'on_enter': {state: actions(specs)
                     for state, specs in document.get('on_enter', {}).items()},
        'on_exit': {state: actions(specs)
                    for state, specs in document.get('on_exit', {}).items()},
        'deadlines': {state: deadline(spec)
                      for state, spec in document.get('deadlines', {}).items()},
        'definition': definition,
        'version': definition.version if definition is not None
        else document.get('version', 1),
    }
    for key in ('max_auto_steps', 'reassign_perms', 'control_perms',
                'diagram_options'):
        if key in document:
            attributes[key] = document[key]
    return Flow(**attributes)


def validate_conditions(document):
    """The problems of the authorization conditions of ``document``: those of
    the transitions and of the ``switch`` cases, unknown authorizations
    included.

    :func:`build_flow` does not check the names, so a stored flow still loads
    after an authorization goes away (it is then ``False``); publishing does.
    """
    errors = []
    for index, spec in enumerate(document.get('transitions') or ()):
        if isinstance(spec, dict) and 'condition' in spec:
            errors += check_condition(spec['condition'],
                                      '$.transitions[%d].condition' % index)
    for index, state in enumerate(document.get('states') or ()):
        cases = state.get('cases') if isinstance(state, dict) else None
        for number, case in enumerate(cases or ()):
            if isinstance(case, dict) and 'condition' in case:
                errors += check_condition(
                    case['condition'],
                    '$.states[%d].cases[%d].condition' % (index, number))
    return errors


def publish_definition(document, site=None, activate=True, version=None):
    """Store ``document`` as a new FlowDefinition and return it.

    It is checked first by building it. The version is ``version``, the
    document's own, or the next one of that name and site. With
    ``activate``, the older versions stop starting instances (they go on
    running the ones they have).
    """
    document = dict(document)
    document.setdefault('schema_version', CURRENT)
    build_flow(document)
    errors = (validate_conditions(document) + validate_callables(document)
              + validate_task_forms(document))
    if errors:
        raise invalid_definition(errors)
    name = document['name']
    with transaction.atomic():
        lock_scope(site)
        same = FlowDefinition.objects.filter(name=name, site=site)
        # PostgreSQL refuses FOR UPDATE with an aggregate: lock, then count.
        list(same.select_for_update().values_list('pk', flat=True))
        version = version or document.get('version') or (
            (same.aggregate(last=Max('version'))['last'] or 0) + 1)
        document['version'] = version
        definition = FlowDefinition.objects.create(
            name=name, version=version, site=site, title=document.get('title', ''),
            document=document, is_active=activate)
        if activate:
            same.exclude(pk=definition.pk).update(is_active=False)
    return definition


# -- a definition as data ----------------------------------------------------------

def export_definition(definition):
    """A :class:`~djgentelella.flows.models.FlowDefinition` as data:
    ``{'name', 'document'}``, the document with its ``version``. No pk and no
    Site: :func:`import_definition` is told where."""
    return {'name': definition.name, 'document': definition.document}


def export_definitions(site=None):
    """The active version of every flow of ``site`` (``None``: the global
    ones), as :func:`export_definition`, ordered by name."""
    found = {}
    for definition in FlowDefinition.objects.filter(
            site_id=site_pk(site), is_active=True).order_by('name', '-version'):
        found.setdefault(definition.name, definition)
    return [export_definition(found[name]) for name in sorted(found)]


def _comparable(document):
    document = dict(document)
    document.pop('version', None)
    document.pop('schema_version', None)
    return document


def validate_definition_data(data):
    """``(path, message)`` errors of ``data`` (the format of
    :func:`export_definition`): its shape, and the document as
    :func:`publish_definition` checks it. Empty means it can be imported."""
    if not isinstance(data, dict):
        return [DocumentError('$', _('a flow is an object'))]
    errors = [DocumentError('$.' + name, _('unknown field'))
              for name in sorted(set(data) - {'name', 'document'})]
    name, document = data.get('name'), data.get('document')
    if not isinstance(name, str) or not name:
        errors.append(DocumentError('$.name', _('required')))
    if not isinstance(document, dict):
        errors.append(DocumentError('$.document', _('required')))
        return errors
    if isinstance(name, str) and document.get('name') != name:
        errors.append(DocumentError('$.document.name', _(
            'the document is of another flow: %s') % document.get('name')))
    document = dict(document)
    document.setdefault('schema_version', CURRENT)
    try:
        build_flow(document)
    except ImproperlyConfigured as error:
        errors.append(DocumentError('$.document', str(error)))
        return errors
    return errors + (validate_conditions(document) + validate_callables(document)
                     + validate_task_forms(document))


def import_definition(data, site=None):
    """Publish the flow ``data`` (the format of :func:`export_definition`)
    in ``site`` and return its active ``FlowDefinition``.

    When the active version there already has the same document (its
    ``version`` aside) it is returned as it is; otherwise the document becomes
    a new version -- the next one of that name and Site --, so the instances
    under way keep theirs. ``ImproperlyConfigured`` with every problem when
    :func:`validate_definition_data` finds any; nothing is saved then.
    """
    errors = validate_definition_data(data)
    if errors:
        raise invalid_definition(errors)
    current = FlowDefinition.objects.filter(
        name=data['name'], site_id=site_pk(site), is_active=True).order_by(
        '-version').first()
    if current is not None and \
            _comparable(current.document) == _comparable(data['document']):
        return current
    document = dict(data['document'])
    document.pop('version', None)
    return publish_definition(document, site=resolve_site(site))
