from django.contrib.auth.decorators import login_required, permission_required
from django.shortcuts import render

from .forms import HistoryFilterForm


# The page is a table over an API that asks for this permission.
@login_required
@permission_required('admin.view_logentry', raise_exception=True)
def history_view(request):

    return render(
        request,
        'gentelella/history/history.html',
        context={
            'form': HistoryFilterForm(),
        }
    )
