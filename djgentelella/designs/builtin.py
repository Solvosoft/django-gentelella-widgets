"""The structural components: ``page``, ``row``, ``col``, ``html`` and
``heading``.

They behave like djgentelella-editor's ``PageSpec``, ``RowSpec``, ``ColSpec``
and ``HtmlSpec``, but render final HTML instead of template source. The
components with data (tables, charts, stats) are in their own modules.
"""

from dataclasses import dataclass, field

from django.template import Context, Template, TemplateSyntaxError
from django.urls import reverse
from django.utils.html import format_html
from django.utils.safestring import mark_safe
from django.utils.translation import gettext as _, gettext_lazy

from djgentelella.designs import pipeline, refresh
from djgentelella.designs.components import NodeBuild, RuntimeComponent
from djgentelella.designs.format import walk
from djgentelella.designs.sanitize import clean_html

__all__ = ['BUILTIN_COMPONENTS', 'ColComponent', 'HeadingComponent', 'HtmlBuild',
           'HtmlComponent', 'PageBuild', 'PageComponent', 'RowComponent']


@dataclass
class PageBuild(NodeBuild):
    """Build of the root of a page."""

    #: The ``before_render``
    #: :class:`~djgentelella.designs.pipeline.PipelineBuild`, or ``None``.
    pipeline: object = None
    #: ``props.refresh``, as dicts (:mod:`djgentelella.designs.refresh`).
    refresh: list = field(default_factory=list)


class PageComponent(RuntimeComponent):
    """The root of a page."""

    type = 'page'
    label = gettext_lazy('Page')
    icon = 'fa fa-file-o'
    container = True
    parent_types = ()
    props_schema = {
        'type': 'object',
        'additionalProperties': False,
        'properties': {'pipeline': pipeline.PAGE_PIPELINE_SCHEMA,
                       'refresh': refresh.REFRESH_SCHEMA},
    }

    def resolve(self, node, rctx, path):
        props = dict(node.get('props') or {})
        return PageBuild(node['id'], node['type'], props,
                         pipeline=pipeline.resolve_pipeline(
                             rctx, props, path, event=pipeline.BEFORE_RENDER),
                         refresh=refresh.resolve_refresh(
                             rctx, props, path,
                             {item['id']: item.get('type') for item, _parent, _path
                              in walk(node) if 'id' in item}) if props.get('refresh')
                         else [])

    def render(self, build, rctx, children):
        # data-gtdesign is always a node id (unique in the document); the
        # page's slug goes in an attribute of its own, so a node whose id is
        # the slug never makes a selector ambiguous.
        return format_html('<div class="gtdesign-page" data-gtdesign="{}" '
                           'data-gtdesign-page="{}"{}>{}</div>{}', build.id,
                           rctx.design.get('slug', build.id),
                           self.refresh_attrs(build, rctx), children,
                           self.refresh_rules(build, rctx))

    def refresh_attrs(self, build, rctx):
        """The attributes that tell the browser where to refresh the page."""
        page = getattr(rctx.request, 'gtdesign_page', None)
        if not build.refresh or rctx.preview or page is None:
            return ''
        parent = getattr(rctx.request, 'gtdesign_parent', None)
        return format_html(' data-gt-refresh="{}" data-gt-refresh-parent="{}"',
                           reverse('gt-design-endpoint', kwargs={
                               'page_id': page.pk, 'node_id': 'gtnode',
                               'rest': '_html/'}),
                           parent.pk if parent is not None else '')

    def refresh_rules(self, build, rctx):
        """The refresh rules, as a JSON script."""
        if not build.refresh or rctx.preview:
            return ''
        return format_html('<script type="application/json" class="gt-refresh-rules">{}'
                           '</script>', mark_safe(refresh.refresh_config(build)))

    def media(self, build, rctx):
        return {'js': [refresh.SCRIPT]} if build.refresh else {}


class RowComponent(RuntimeComponent):
    """A row of columns."""

    type = 'row'
    label = gettext_lazy('Row')
    icon = 'fa fa-columns'
    container = True
    parent_types = ('page', 'col')

    def render(self, build, rctx, children):
        return format_html('<div class="row" data-gtdesign="{}">{}</div>',
                           build.id, children)


class ColComponent(RuntimeComponent):
    """A column of a row."""

    type = 'col'
    label = gettext_lazy('Column')
    icon = 'fa fa-square-o'
    container = True
    parent_types = ('row',)
    props_schema = {
        'type': 'object',
        'additionalProperties': False,
        'properties': {'width': {'type': 'integer', 'minimum': 1, 'maximum': 12,
                                 'title': 'Width (1-12, empty = auto)'}},
    }
    default_props = {'width': 12}

    def render(self, build, rctx, children):
        width = build.props.get('width')
        css = 'col-md-%d' % width if width else 'col'
        return format_html('<div class="{}" data-gtdesign="{}">{}</div>',
                           css, build.id, children)


@dataclass
class HtmlBuild(NodeBuild):
    """Build of a piece of HTML."""

    #: The cleaned markup, or the template source in template mode.
    html: str = ''
    #: A compiled Django template: only for a trusted publisher (template mode).
    template: object = None


class HtmlComponent(RuntimeComponent):
    """Free markup, cleaned to an allow list (:mod:`~djgentelella.designs.sanitize`).

    It is **not** a Django template: ``{% ... %}`` and ``{{ ... }}`` stay
    text. With ``GT_DESIGNS_ALLOW_TEMPLATES`` and a page published by a user
    with ``gtdesigns.publish_template`` it is rendered as a template (with
    ``request`` and ``user`` in its context), and the result is cleaned all
    the same.
    """

    type = 'html'
    label = gettext_lazy('HTML')
    icon = 'fa fa-code'
    props_schema = {
        'type': 'object',
        'required': ['html'],
        'additionalProperties': False,
        'properties': {'html': {'type': 'string', 'x-widget': 'textarea',
                                'title': 'HTML'}},
    }
    default_props = {'html': '<p>New text</p>'}

    def resolve(self, node, rctx, path):
        props = dict(node.get('props') or {})
        source = props.get('html', '')
        build = HtmlBuild(node['id'], node['type'], props)
        if rctx.allow_templates:
            try:
                build.template = Template(source)
            except TemplateSyntaxError as error:
                rctx.error(path + '.props.html',
                           _('not a valid Django template: %s') % error)
            build.html = source
        else:
            build.html = clean_html(source)
        return build

    def render(self, build, rctx, children):
        if build.template is not None:
            context = Context({'request': rctx.request, 'user': rctx.user,
                               # What the page's before_render set.
                               'pipeline': getattr(rctx.request,
                                                   'gtdesign_pipeline', {})},
                              autoescape=True)
            markup = clean_html(build.template.render(context))
        else:
            markup = build.html
        return format_html('<div data-gtdesign="{}">{}</div>',
                           build.id, mark_safe(markup))


class HeadingComponent(RuntimeComponent):
    """A title, and an optional subtitle under it, as text: never markup.

    ``title`` and ``subtitle`` are translatable like every component's
    (:data:`~djgentelella.designs.translations.DEFAULT_TRANSLATABLE_PROPS`),
    so a page shows them in the language of the request. ``level`` is the
    ``<h1>``..``<h6>`` of the title (2 by default: the layout draws the
    ``<h1>`` of the page).
    """

    type = 'heading'
    label = gettext_lazy('Heading')
    icon = 'fa fa-header'
    props_schema = {
        'type': 'object',
        'required': ['title'],
        'additionalProperties': False,
        'properties': {
            'title': {'type': 'string', 'minLength': 1, 'maxLength': 300,
                      'title': 'Title'},
            'subtitle': {'type': 'string', 'maxLength': 500, 'title': 'Subtitle'},
            'level': {'type': 'integer', 'minimum': 1, 'maximum': 6,
                      'default': 2, 'title': 'Level (1-6)'},
        },
    }
    default_props = {'title': 'New title', 'level': 2}

    def render(self, build, rctx, children):
        level = build.props.get('level') or 2
        subtitle = build.props.get('subtitle') or ''
        return format_html(
            '<div data-gtdesign="{}" class="gt-heading mb-3">'
            '<h{} class="mb-1">{}</h{}>{}</div>',
            build.id, level, build.props.get('title', ''), level,
            format_html('<p class="text-muted mb-0">{}</p>', subtitle)
            if subtitle else '')


BUILTIN_COMPONENTS = [PageComponent, RowComponent, ColComponent, HtmlComponent,
                      HeadingComponent]
