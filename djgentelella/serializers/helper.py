from rest_framework import serializers

from djgentelella.models import Help


class HelperSerializer(serializers.ModelSerializer):
    """A help text of a page."""

    class Meta:
        model = Help
        fields = ['id', 'id_view', 'question_name', 'help_title', 'help_text']
