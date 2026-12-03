from django.http import HttpResponse

from djgentelella.settings import CONTENT_TYPE, ENCODER


class Response(HttpResponse):
    """An answer encoded by ``ENCODER``."""

    def __init__(self, content, status=None, *args, **kwargs):
        super().__init__(ENCODER(content), *args, content_type=CONTENT_TYPE,
                         status=status, **kwargs)
