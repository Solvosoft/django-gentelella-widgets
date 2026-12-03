from demoapp import models
from djgentelella.flags import flag_url
from djgentelella.groute import register_lookups
from djgentelella.views.select2autocomplete import (
    BaseSelect2View,
    BaseSelectImg2View,
    GPaginator,
)
from rest_framework.authentication import SessionAuthentication
from rest_framework.permissions import IsAuthenticated
from djgentelella.permission_management import AllPermission
from django.contrib.auth import get_user_model

User = get_user_model()


@register_lookups(prefix='person', basename='personbasename')
class PersonGModelLookup(BaseSelect2View):
    model = models.Person
    fields = ['name']
    selected = ['1']

    def get_disabled_display(self, obj):
        return obj.pk == 5


@register_lookups(prefix='community', basename='communitybasename')
class CommunityGModelLookup(BaseSelect2View):
    model = models.Community
    fields = ['name']


@register_lookups(prefix='country', basename='countrybasename')
class CountryGModelLookup(BaseSelect2View):
    model = models.Country
    fields = ['name']


@register_lookups(prefix='countryflag', basename='countryflagbasename')
class CountryFlagLookup(BaseSelectImg2View):
    """Country autocomplete with a flag beside each option.

    Nothing else is needed: AutocompleteSelectImage already asks select2 to
    render options through decore_img_select2, which draws whatever `get_url`
    returns as an <img>. flag_url points that at the flags view, so the browser
    fetches only the flags actually shown in the dropdown.
    """

    model = models.Country
    fields = ['name']

    def get_url(self, obj):
        return flag_url(obj.code) if obj.code else ''


@register_lookups(prefix='a', basename='a')
class ALookup(BaseSelect2View):
    model = models.A
    fields = ['display']


@register_lookups(prefix='b', basename='b')
class BLookup(BaseSelect2View):
    model = models.B
    fields = ['display']
    ref_field = 'a'


@register_lookups(prefix='c', basename='c')
class CLookup(BaseSelect2View):
    model = models.C
    fields = ['display']
    ref_field = 'b'


@register_lookups(prefix='d', basename='d')
class DLookup(BaseSelect2View):
    model = models.D
    fields = ['display']
    ref_field = 'c'


@register_lookups(prefix='e', basename='e')
class ELookup(BaseSelect2View):
    model = models.E
    fields = ['display']
    ref_field = 'd'


@register_lookups(prefix='selectimg', basename='imagebasename')
class ImageSelect2Lookup(BaseSelectImg2View):
    model = models.SelectImage
    fields = ['name']

    def get_url(self, obj):
        return obj.img.url


# history
class GPaginatorMoreElements(GPaginator):
    page_size = 100


@register_lookups(prefix='users', basename='users')
class UsersLookup(BaseSelect2View):
    model = User
    fields = ['username']
    authentication_classes = [SessionAuthentication]
    pagination_class = GPaginatorMoreElements


@register_lookups(prefix='productbycategory', basename='productbycategory')
class ProductByCategoryLookup(BaseSelect2View):
    """The products of the category the form holds (``depends``)."""
    model = models.Product
    fields = ['name']
    depends_fields = {'category': 'category'}
    authentication_classes = [SessionAuthentication]
    permission_classes = [IsAuthenticated]
