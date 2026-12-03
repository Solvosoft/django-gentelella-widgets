from django import forms
from rest_framework.reverse import reverse_lazy

from djgentelella.forms.forms import GTForm, UserBoundWidgetsMixin
from djgentelella.widgets import core as genwidgets
from djgentelella.widgets.tinymce import EditorTinymce

from . import models


class EntryForm(UserBoundWidgetsMixin, GTForm, forms.ModelForm):
    """An entry of the blog, without its author."""

    class Meta:
        model = models.Entry
        exclude = ('published_content', 'author')
        widgets = {
            'title': genwidgets.TextInput,
            'content': EditorTinymce,
            'resume': EditorTinymce,
            'is_published': genwidgets.YesNoInput,
            # The same permission category_add requires: who cannot create a
            # category does not see the button.
            'categories': genwidgets.SelectMultipleAdd(attrs={
                'add_url': reverse_lazy('blog:category_add')
            }, add_perms='blog.add_category')
        }


class CategoryForm(GTForm, forms.ModelForm):
    """A category of the blog."""

    class Meta:
        model = models.Category
        fields = '__all__'
        widgets = {
            'name': genwidgets.TextInput
        }
