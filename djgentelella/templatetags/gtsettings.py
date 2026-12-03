import sys
import uuid
from functools import lru_cache

from django import template
from django.contrib.staticfiles import finders
from django.templatetags.static import static
from django.utils.translation import get_language

from djgentelella import settings
from djgentelella.sites import get_current_site
from djgentelella.utils import get_settings_display

register = template.Library()


@register.simple_tag(takes_context=True)
def get_settings(context, name, default='', **kwargs):
    """The value of the setting ``name``, the request's Site's over the
    global one: escaped, unless the key is one of
    :func:`djgentelella.utils.html_settings` (``site_logo``)."""
    site = get_current_site(context.get('request'))
    return get_settings_display(name, site=site, default=default)


@register.simple_tag
def get_random_uuid():
    """A random UUID as text."""
    return str(uuid.uuid4())


@register.simple_tag
def get_version():
    """The version of djgentelella."""
    return sys.modules['djgentelella'].__version__


@register.simple_tag(takes_context=True)
def get_datatables_translation(context):
    """The URL of the DataTables texts in the active language."""
    lang = get_language()
    if lang and hasattr(settings, 'DATATABLES_SUPPORT_LANGUAGES'):
        if lang in settings.DATATABLES_SUPPORT_LANGUAGES:
            return settings.DATATABLES_SUPPORT_LANGUAGES[lang]
    return static('vendors/datatables/en-GB.json')


@lru_cache(maxsize=None)
def _moment_locale_url(lang):
    """Static URL of moment's locale file for `lang`, '' when there is none.

    moment is bundled as its core build, which speaks English and nothing else;
    the language of the page is linked as a separate 4 KB file instead of the
    375 KB build that carried all 137 of them. Loading that file also switches
    moment's global locale, which is what `fromNow()` and the date pickers read.

    Returns '' for English, and for any language whose file was not downloaded
    -- `loaddevstatic` only fetches the ones `settings.LANGUAGES` asks for --
    so a missing translation degrades to English instead of a 404.
    """
    for code in (lang.lower(), lang.lower().split('-')[0]):
        if code in ('en', 'en-us'):
            return ''
        path = 'vendors/moment/locale/%s.js' % code
        if finders.find(path):
            return static(path)
    return ''


@register.simple_tag
def get_moment_locale():
    """The URL of the moment.js locale of the active language."""
    return _moment_locale_url(get_language() or '')


@register.simple_tag(takes_context=True)
def define_true(context, val):
    """Turn on the define ``val`` (an asset bundle, for example) for this request."""
    setattr(context['request'], val, True)
    return ''


@register.simple_tag(takes_context=True)
def get_define(context, val):
    """The define ``val``: that of the request, or its default."""
    value = False
    if val in settings.DEFAULT_JS_IMPORTS:
        value = settings.DEFAULT_JS_IMPORTS[val]
    value = getattr(context['request'], val, value)
    return value


@register.simple_tag(takes_context=True)
def get_websocket_url(context, name, *args, default='sign_document', **kwargs):
    """The URL of a websocket of the signer."""
    return settings.FIRMADOR_WS + name
