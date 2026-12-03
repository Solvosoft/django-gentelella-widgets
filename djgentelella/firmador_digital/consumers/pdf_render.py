from rest_framework.renderers import BaseRenderer


class PDFRenderer(BaseRenderer):
    """Answers the bytes of a PDF as they are."""

    media_type = 'application/pdf'
    format = 'pdf'

    def render(self, data, accepted_media_type=None, renderer_context=None):
        return data
