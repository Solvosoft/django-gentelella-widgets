from django.shortcuts import render

from demoapp.media_upload.forms import MediaUploadForm


def mediaupload_view(request):
    form = MediaUploadForm()
    if request.method == 'POST':
        form = MediaUploadForm(request.POST, files=request.FILES)
        form.is_valid()
    return render(request, 'gentelella/index.html', {'form': form})
