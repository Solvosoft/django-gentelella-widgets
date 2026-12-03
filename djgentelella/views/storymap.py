from django.http import JsonResponse
from rest_framework.viewsets import ViewSet

from djgentelella.serializers.storymap import (
    GStoryMapGPSerializer,
    GStoryMapMBSerializer,
)


class BaseStoryMapMBView(ViewSet):
    """Base of the views that feed a StoryMap over a map."""

    serializer = GStoryMapMBSerializer

    def get_storymap(self):
        pass

    def get_serializer(self, data):
        return self.serializer(data)

    def list(self, request, format=None):
        self.request = request
        response = {
            'storymap': self.get_storymap()
        }
        return JsonResponse(response)


class BaseStoryMapGPView(ViewSet):
    """Base of the views that feed a StoryMap over a large image."""

    serializer = GStoryMapGPSerializer

    def get_font_css(self):
        pass

    def get_storymap(self):
        pass

    def get_serializer(self, data):
        return self.serializer(data)

    def list(self, request, format=None):
        self.request = request
        response = {
            'font_css': self.get_font_css(),
            'storymap': self.get_storymap()
        }

        return JsonResponse(response)
