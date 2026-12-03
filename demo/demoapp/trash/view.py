from django.contrib.auth.decorators import login_required, permission_required
from django.shortcuts import render

from demoapp.trash.form import CustomerForm


# The page is a table over an API that asks for this permission.
@login_required
@permission_required('djgentelella.view_trash', raise_exception=True)
def trash_view(request):

    return render(
        request,
        'gentelella/trash/trash.html',
        context={
            'form_create': CustomerForm(prefix='create'),
            'form_update': CustomerForm(prefix='update'),
        }

    )
