from rest_framework import permissions, viewsets

from djgentelella.models import Help
from djgentelella.parsers import SafeParsersMixin
from djgentelella.serializers.helper import HelperSerializer


class HelperWidgetView(SafeParsersMixin, viewsets.ModelViewSet):
    """The help texts of a page, read and edited from its help panel."""

    serializer_class = HelperSerializer
    queryset = Help.objects.all()
    permission_classes = [permissions.IsAuthenticated,
                          permissions.DjangoModelPermissions
                          ]

    def get_queryset(self):
        queryset = super().get_queryset()
        id_view = self.request.GET.get('id_view', '')
        question_name = self.request.GET.get('question_name', '')
        if id_view:
            queryset = queryset.filter(id_view=id_view)
        if question_name:
            queryset = queryset.filter(question_name=question_name)
        return queryset
