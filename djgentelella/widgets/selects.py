import json

from django.urls import reverse_lazy

from djgentelella.widgets.core import Select, SelectMultiple, update_kwargs

#: What select2 and the lookups send by themselves.
RESERVED_PARAMS = frozenset({'term', 'page', 'selected', 'q', '_type'})


def lookup_params(depends, params):
    """``depends`` and ``params`` as dicts; ValueError for a reserved name."""
    depends, params = dict(depends or {}), dict(params or {})
    wrong = sorted(RESERVED_PARAMS & (set(depends) | set(params)))
    if wrong:
        raise ValueError('These parameters of an autocomplete are reserved: %s'
                         % ', '.join(wrong))
    return depends, params


class BaseAutocomplete:
    """What the selects that search in the server share."""

    #: ``{parameter: form field}`` sent with each search; the select is emptied when
    #: one of them changes.
    depends = {}
    #: Fixed parameters of each search. The browser may change them: the lookup
    #: validates them.
    params = {}

    def get_context(self, name, value, attrs):
        context = super().get_context(name, value, attrs)
        context['url'] = reverse_lazy(self.baseurl, args=self.extra_url_args,
                                      kwargs=self.extra_url_kwargs)
        attrs = context['widget']['attrs']
        if self.depends:
            attrs['data-gtdepends'] = json.dumps(self.depends)
        if self.params:
            attrs['data-gtparams'] = json.dumps(self.params)
        return context

    def optgroups(self, name, value, attrs=None):
        if value and value != ['']:
            self.choices.queryset = self.choices.queryset.filter(pk__in=value)
        else:
            self.choices.queryset = self.choices.queryset.none()
        return super().optgroups(name, value, attrs=attrs)


class AutocompleteSelectBase(BaseAutocomplete, Select):
    """Base of the selects of one option that search in the server."""

    template_name = 'gentelella/widgets/autocomplete_select.html'
    option_template_name = 'gentelella/widgets/select_option.html'

    def __init__(self, attrs=None, choices=(), extraskwargs=True):
        if extraskwargs:
            attrs = update_kwargs(attrs, 'AutocompleteSelect',
                                  base_class='form-control ')
        if self.baseurl is None:
            raise ValueError('Autocomplete requires baseurl to work')
        else:
            self.baseurl = self.baseurl
        attrsn = {
            'data-start_empty': 'false'
        }
        attrsn.update(attrs)
        attrsn.update(self.extra_attrs)
        super(AutocompleteSelectBase, self).__init__(attrsn, choices=choices,
                                                     extraskwargs=False)


class AutocompleteSelectMultipleBase(BaseAutocomplete, SelectMultiple):
    """Base of the multiple selects that search in the server."""

    template_name = 'gentelella/widgets/autocomplete_select.html'
    option_template_name = 'gentelella/widgets/select_option.html'

    def __init__(self, attrs=None, choices=(), extraskwargs=True):
        if extraskwargs:
            attrs = update_kwargs(attrs, 'AutocompleteSelectMultiple',
                                  base_class='form-control ')
        if self.baseurl is None:
            raise ValueError('Autocomplete requires baseurl to work')
        else:
            self.baseurl = self.baseurl
        attrsn = {
            'data-start_empty': 'false'

        }
        attrsn.update(attrs)
        attrsn.update(self.extra_attrs)
        super(AutocompleteSelectMultipleBase, self).__init__(attrsn, choices=choices,
                                                             extraskwargs=True)


def AutocompleteSelect(url, url_suffix='-list', url_args=None, url_kwargs=None,
                       attrs=None, depends=None, params=None):
    """A class of select that searches in the lookup ``url``."""
    depends_map, fixed_params = lookup_params(depends, params)

    class AutocompleteSelect(AutocompleteSelectBase):
        baseurl = url + url_suffix
        extra_attrs = (attrs or {}).copy()
        extra_url_kwargs = (url_kwargs or {}).copy()
        extra_url_args = (url_args or []).copy()
        depends = depends_map
        params = fixed_params

    return AutocompleteSelect


def AutocompleteSelectMultiple(url, url_suffix='-list', url_args=None, url_kwargs=None,
                               attrs=None,
                               depends=None, params=None):
    """A class of multiple select that searches in the lookup ``url``."""
    depends_map, fixed_params = lookup_params(depends, params)

    class AutocompleteSelectMultiple(AutocompleteSelectMultipleBase):
        baseurl = url + url_suffix
        extra_attrs = (attrs or {}).copy()
        extra_url_kwargs = (url_kwargs or {}).copy()
        extra_url_args = (url_args or []).copy()
        depends = depends_map
        params = fixed_params

    return AutocompleteSelectMultiple


def AutocompleteSelectImage(url, url_suffix='-list', url_args=None, url_kwargs=None,
                            attrs=None,
                            depends=None, params=None):
    """:func:`AutocompleteSelect` with an image in each option."""
    depends_map, fixed_params = lookup_params(depends, params)

    class ImgAutocompleteSelect(AutocompleteSelectBase):
        baseurl = url + url_suffix
        extra_attrs = (attrs or {}).copy()
        extra_url_kwargs = (url_kwargs or {}).copy()
        extra_url_args = (url_args or []).copy()
        depends = depends_map
        params = fixed_params

        def __init__(self, attrs=None, choices=(), extraskwargs=False):
            if attrs is None:
                attrs = {}
            attrs = update_kwargs(attrs, 'AutocompleteSelectImage',
                                  base_class='form-control ')
            if 'templateresult' not in attrs:
                attrs['data-templateresult'] = 'decore_img_select2'
            super().__init__(attrs=attrs, choices=choices, extraskwargs=extraskwargs)

        def optgroups(self, name, value, attrs=None):
            return super().optgroups(name, value, attrs=attrs)

    return ImgAutocompleteSelect


def AutocompleteSelectMultipleImage(url, url_suffix='-list', url_args=None,
                                    url_kwargs=None, attrs=None,
                                    depends=None, params=None):
    """:func:`AutocompleteSelectMultiple` with an image in each option."""
    depends_map, fixed_params = lookup_params(depends, params)

    class ImgAutocompleteSelectMultiple(AutocompleteSelectMultipleBase):
        baseurl = url + url_suffix
        extra_attrs = (attrs or {}).copy()
        extra_url_kwargs = (url_kwargs or {}).copy()
        extra_url_args = (url_args or []).copy()
        depends = depends_map
        params = fixed_params

        def __init__(self, attrs=None, choices=(), extraskwargs=True):
            if attrs is None:
                attrs = {}
            attrs['data-widget'] = 'AutocompleteSelectMultipleImage'
            attrs['class'] = 'form-control select2_multiple'
            if 'templateresult' not in attrs:
                attrs['data-templateresult'] = 'decore_img_select2'
            if self.baseurl is None:
                raise ValueError('Autocomplete requires baseurl to work')
            else:
                self.baseurl = self.baseurl
            super(SelectMultiple, self).__init__(attrs, choices=choices)

    return ImgAutocompleteSelectMultiple
