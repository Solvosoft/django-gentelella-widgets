import json

from django.core.exceptions import ImproperlyConfigured

from .core import TextInput, js_widget_name, update_kwargs


class MapBasedStoryMapInput(TextInput):
    """A StoryMap over a map, fed by the ``data-url`` of its ``attrs``."""

    template_name = 'gentelella/widgets/storymap_mapbased.html'

    def __init__(self, attrs=None):
        if attrs is None or 'data-url' not in attrs:
            raise ImproperlyConfigured('You must add data-url on attrs')
        attrs = update_kwargs(attrs, js_widget_name(self),
                              base_class='form-control')
        super(MapBasedStoryMapInput, self).__init__(attrs=attrs, extraskwargs=False)

    def render(self, name, value, attrs=None, renderer=None):
        self.value = value
        return super().render(name, value, attrs=attrs, renderer=renderer)

    def build_attrs(self, base_attrs, extra_attrs=None):
        """Build an attribute dictionary."""
        if extra_attrs is not None:
            if 'required' in extra_attrs:
                extra_attrs.pop('required')
            if 'disabled' in extra_attrs:
                extra_attrs.pop('disabled')

        attrs = super().build_attrs(base_attrs, extra_attrs=extra_attrs)
        if self.value is not None:
            attrs['data-url'] = self.value

        return attrs


class GigaPixelStoryMapInput(TextInput):
    """A StoryMap over a large image, fed by the ``data-url`` of its ``attrs``."""

    template_name = 'gentelella/widgets/storymap_gigapixel.html'

    def __init__(self, attrs=None):
        if attrs is None or 'data-url' not in attrs:
            raise ImproperlyConfigured('You must add data-url on attrs')
        self.storymap_options = attrs.pop('storymap_options', None)
        attrs = update_kwargs(attrs, js_widget_name(self),
                              base_class='form-control')
        super(GigaPixelStoryMapInput, self).__init__(attrs=attrs, extraskwargs=False)

    def render(self, name, value, attrs=None, renderer=None):
        self.value = value

        return super().render(name, value, attrs=attrs, renderer=renderer)

    def build_attrs(self, base_attrs, extra_attrs=None):
        """Build an attribute dictionary."""
        if extra_attrs is not None:
            if 'required' in extra_attrs:
                extra_attrs.pop('required')
            if 'disabled' in extra_attrs:
                extra_attrs.pop('disabled')

        attrs = super().build_attrs(base_attrs, extra_attrs=extra_attrs)
        if self.value is not None:
            attrs['data-url'] = self.value
        if self.storymap_options is not None:
            attrs['storymap_options'] = json.dumps(self.storymap_options)

        return attrs
