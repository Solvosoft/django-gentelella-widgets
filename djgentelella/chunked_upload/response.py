from django.http import HttpResponse

from djgentelella.settings import CONTENT_TYPE, ENCODER


class Response(HttpResponse):
    """
    """

    def __init__(self, content, status=None, *args, **kwargs):
        super(Response, self).__init__(
            content=ENCODER(content),
            content_type=CONTENT_TYPE,
            status=status,
            *args, **kwargs
        )
