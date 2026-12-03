from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from demoapp.formwidgets.forms import MoreWidgetsForm, WidgetShowcaseForm
from demoapp.models import WidgetShowcase


@login_required
def form_widgets_view(request, pk=None):
    instance = get_object_or_404(WidgetShowcase, pk=pk) if pk else None
    form = WidgetShowcaseForm(instance=instance)
    if request.method == 'POST':
        form = WidgetShowcaseForm(request.POST, request.FILES, instance=instance)
        if form.is_valid():
            form.save()
            return redirect(reverse('formwidgets'))
    return render(request, 'formwidgets.html', {
        'form': form, 'instance': instance,
        'items': WidgetShowcase.objects.order_by('-pk')[:20],
    })


@login_required
def more_widgets_view(request):
    """A quantity with its unit, selects that depend on others and the viewer."""
    form = MoreWidgetsForm(request.POST or None, request=request, prefix='m',
                           initial={'weight': (2, 'kg')})
    quantity = form.cleaned_data['weight'] if form.is_valid() else None
    return render(request, 'morewidgets.html', {'form': form, 'quantity': quantity})


@login_required
def sample_pdf(request):
    return HttpResponse(SAMPLE_PDF, content_type='application/pdf',
                        headers={'X-Content-Type-Options': 'nosniff'})


SAMPLE_PDF = (
    b'%PDF-1.4\n'
    b'1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n'
    b'2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n'
    b'3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 100]>>endobj\n'
    b'trailer<</Root 1 0 R>>\n'
)
