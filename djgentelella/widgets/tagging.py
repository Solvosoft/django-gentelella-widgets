
from django.forms import Widget

from djgentelella.jsonutils import loads as json_loads
from djgentelella.widgets.core import Input, js_widget_name, set_js_widget


class TaggingInput(Input):
    """A list of tags in one input."""

    input_type = 'text'
    template_name = 'gentelella/widgets/tagging.html'

    def __init__(self, attrs=None, extraskwargs=True):
        attrs = attrs or {}
        set_js_widget(attrs, js_widget_name(self))
        super().__init__(attrs, extraskwargs=False)

    def value_from_datadict(self, data, files, name):
        value = data.get(name)
        if value:
            data = json_loads(value)
            value = ', '.join([item['value'] for item in data])
        return value


class EmailTaggingInput(Input):
    """A list of email addresses in one input."""

    input_type = 'text'
    template_name = 'gentelella/widgets/tagging.html'

    def __init__(self, attrs=None, extraskwargs=True):
        attrs = attrs or {}
        set_js_widget(attrs, js_widget_name(self))
        super().__init__(attrs, extraskwargs=False)

    def value_from_datadict(self, data, files, name):
        value = data.get(name)
        if value:
            data = json_loads(value)
            value = ', '.join([item['value'] for item in data])
        return value


class RemoteAutocompleteEmailTagifyWidget(Widget):
    """Email addresses suggested by ``base_url`` while typing."""

    template_name = 'gentelella/widgets/tagifyselect.html'

    def build_attrs(self, base_attrs, extra_attrs=None):
        """Build an attribute dictionary."""
        dev = {**base_attrs, **(extra_attrs or {})}
        dev['data-url'] = self.base_url
        set_js_widget(dev, js_widget_name(self))
        return dev

    @classmethod
    def newwidget(cls, url):
        """A class of this widget that asks ``url`` for suggestions."""
        widget = type('RemoteAutocompleteEmailTagifyWidget', cls.__bases__,
                      dict(cls.__dict__))
        widget.base_url = url
        return widget
