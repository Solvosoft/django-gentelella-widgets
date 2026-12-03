from pathlib import PurePosixPath
from urllib.parse import unquote, urlsplit

from django import template
from django.utils.http import url_has_allowed_host_and_scheme

register = template.Library()

#: What is drawn; an SVG or an HTML page could run a script, so they are links.
IMAGES = ('.png', '.jpg', '.jpeg', '.gif', '.webp', '.bmp', '.avif')


def _url_of(value):
    """``(url, name)`` of a ``FieldFile`` or a URL; ``('', '')`` without one."""
    if not value:
        return '', ''
    if isinstance(value, str):
        url, name = value, unquote(urlsplit(value).path)
    else:
        try:
            url, name = value.url, value.name or ''
        except (AttributeError, ValueError, NotImplementedError):
            return '', ''
    parts = urlsplit(url)
    if parts.scheme not in ('', 'http', 'https') or url.startswith('//') \
            or '\\' in url or url != url.strip() \
            or any(ord(char) < 32 or ord(char) == 127 for char in url) \
            or not url_has_allowed_host_and_scheme(
                url, {parts.netloc} if parts.netloc else None):
        return '', ''
    return url, PurePosixPath(name).name


@register.inclusion_tag('gentelella/widgets/file_viewer.html')
def file_viewer(value, height='70vh', download=True, name=''):
    """A file: a PDF in the viewer, an image, or a link. ``value`` is a ``FieldFile``
    or a URL; who may read it is said by whoever serves it."""
    try:
        url, found = _url_of(value)
    except ValueError:
        url, found = '', ''
    name = name or found or url
    suffix = PurePosixPath(found.lower()).suffix
    kind = 'pdf' if suffix == '.pdf' else 'image' if suffix in IMAGES else 'link'
    return {'url': url, 'name': name, 'kind': kind if url else '', 'height': height,
            'download': download}
