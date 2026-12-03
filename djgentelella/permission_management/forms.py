from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission

from djgentelella.forms.forms import GTForm
from djgentelella.settings import GROUP_MODEL_BASE, USER_MODEL_BASE, Group

User = get_user_model()


class FilterPermCategoryForm(GTForm, forms.Form):
    """Whose permissions are listed, and for which pages."""

    option = forms.ChoiceField(choices=((1, 'User'), (2, 'Group')), required=True)
    urlname = forms.CharField(required=True)


class PermCategoryManagementForm(GTForm, forms.Form):
    """The permissions given to a user or a group."""

    option = forms.ChoiceField(choices=((1, 'User'), (2, 'Group')), required=True)
    user = forms.ModelChoiceField(queryset=User.objects.all(), required=False)
    group = forms.ModelChoiceField(queryset=Group.objects.all(), required=False)
    permissions = forms.ModelMultipleChoiceField(
        queryset=Permission.objects.select_related('content_type'),
        required=False)
    urlname = forms.CharField(required=True)

    def clean_user(self):
        option = self.cleaned_data.get('option')
        user = self.cleaned_data.get('user')
        if option == 1:
            if user == '' or user is None:
                raise forms.ValidationError(
                    'Select ' + USER_MODEL_BASE.split('.')[1].lower())
        return user

    def clean_group(self):
        option = self.cleaned_data.get('option')
        group = self.cleaned_data.get('group')
        if option == 2:
            if group == '' or group is None:
                raise forms.ValidationError(
                    'Select ' + GROUP_MODEL_BASE.split('.')[1].lower())
        return group
