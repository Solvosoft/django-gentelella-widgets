import logging

from django.conf import settings
from django.contrib.contenttypes.models import ContentType
from django.forms import HiddenInput
from django.templatetags.static import static
from django.urls import reverse

from djgentelella.firmador_digital.access import sign_document_reference
from djgentelella.firmador_digital.signvalue_utils import ValueDSParser
from djgentelella.widgets.core import js_widget_name, update_kwargs

logger = logging.getLogger('djgentelella')


class DigitalSignatureInput(HiddenInput, ValueDSParser):
    """A document shown to be signed with the card of the user."""

    template_name = 'gentelella/widgets/digital_signature.html'
    input_type = 'hidden'

    @property
    def is_hidden(self):
        return True

    def __init__(
        self,
        attrs=None,
        extraskwargs=True,
        title=None,
        render_basename=None,
        icon_url=None,
        extra_render_args=None,
        default_page='first',
    ):
        attrs = attrs or {}
        attrs['title'] = title
        attrs['data-ws-url'] = settings.FIRMADOR_WS_URL
        self.render_basename = render_basename
        self.icon_url = icon_url
        self.extra_render_args = extra_render_args or []

        if self.icon_url is None:
            self.icon_url = 'gentelella/images/firmador.ico'
        if self.render_basename is None:
            # Not raised here on purpose: a widget with no bound value never
            # reverses anything, so an unconfigured one can still be
            # instantiated and rendered empty. It only breaks the first time it
            # renders a value -- get_context() reverses render_basename, and
            # reverse(None) is a NoReverseMatch, i.e. a 500.
            logger.warning(
                'DigitalSignatureInput has no render_basename; rendering a '
                'bound value will fail with NoReverseMatch'
            )
        self.validate_attrs(attrs, default_page)

        if extraskwargs:
            attrs = update_kwargs(
                attrs,
                js_widget_name(self),
            )
        super().__init__(attrs)

    def validate_attrs(self, attrs, default_page):
        """Put the first page to show in ``attrs``; ValueError when it is not one."""

        if isinstance(default_page, int) and default_page > 0:
            attrs['data-default-page'] = str(default_page)
        elif default_page in ['first', 'last']:
            attrs['data-default-page'] = default_page
        else:
            raise ValueError(
                "The default_page attrs in DigitalSignatureInput, must be "
                "'first', 'last' or a positive number."
            )

    def get_icon_url(self, value):
        """Logo stamped on the signature. ``value`` is unused by default and is
        there so a subclass can pick the icon per signed object."""
        return static(self.icon_url)

    def get_context(self, name, value, attrs):
        valuedata = None
        if value:
            contenttype = ContentType.objects.get_for_model(value.instance).pk
            valuedata = self.get_field_attribute_for_get(
                value.field.name, value, contenttype
            )
            url_args = self.extra_render_args + [contenttype, value.instance.pk]
            attrs['data-pk'] = value.instance.pk
            attrs['data-cc'] = contenttype
            attrs['data-value'] = valuedata
            attrs['data-renderurl'] = reverse(self.render_basename, args=url_args)
            attrs['data-renderattr'] = 'value=' + valuedata
            attrs['data-logo'] = self.get_icon_url(value)
        context = super().get_context(name, valuedata, attrs)
        context['widget']['type'] = self.input_type
        return context

    def get_field_attribute_for_get(self, name, value, contenttype):
        """The reference to the file, signed: the preview endpoint, the
        signing websocket and the form accept no other. ``contenttype`` is
        the one of ``value.instance``, kept for subclasses."""
        return sign_document_reference(value.instance, name)

    def parse_value(self, value):
        """The file of a value sent by the widget."""
        return super().parse_value(value)

    def value_from_datadict(self, data, files, name):
        """The signed file when the browser sends an upload token, and
        ``None`` -- "unchanged" -- otherwise.

        A signed reference comes back when the document was not signed, so
        it never yields a file: the widget does not know the object of its
        form, and a reference issued for another object would copy that
        object's file into this one. With ``None`` the form field keeps its
        initial value, which a ``ModelForm`` takes from its own instance.
        """
        if name in data:
            jsondata = self.get_json_file(data[name])
            if jsondata and 'token' in jsondata:
                return self.get_filefield(jsondata)
        return None

    def value_omitted_from_data(self, data, files, name):
        return name not in data
