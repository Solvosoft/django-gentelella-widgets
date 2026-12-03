from django.contrib.auth import get_user_model
from django.utils import formats
from django_filters import DateTimeFromToRangeFilter, FilterSet
from rest_framework import serializers

from djgentelella.fields.drfdatetime import DateTimeRangeTextWidget
from djgentelella.models import Notification
from djgentelella.pagination import GTLimitOffsetPagination
from djgentelella.serializers import DataTableSerializer

User = get_user_model()


class NotificationFilterSet(FilterSet):
    """Filters of the table of notifications."""

    creation_date = DateTimeFromToRangeFilter(
        widget=DateTimeRangeTextWidget(
            attrs={'placeholder': formats.get_format('DATETIME_INPUT_FORMATS')[0]}
        )
    )

    class Meta:
        model = Notification
        fields = {
            'message_type': ['icontains'],
            'description': ['icontains'],
            'link': ['icontains'],
            'state': ['icontains'],
        }


class UserSerializer(serializers.ModelSerializer):
    """The user of a notification."""

    id = serializers.IntegerField(read_only=True)

    class Meta:
        model = User
        fields = (
            'id',
            'username',
        )


class NotificationPagination(GTLimitOffsetPagination):
    """Five notifications at a time, for the bell."""

    default_limit = 5


class NotificationSerializer(serializers.ModelSerializer):
    """A notification."""

    user = UserSerializer()
    creation_date = serializers.DateTimeField(
        format=formats.get_format('DATETIME_INPUT_FORMATS')[0]
    )

    class Meta:
        model = Notification
        fields = (
            'id',
            'description',
            'link',
            'message_type',
            'state',
            'creation_date',
            'user',
        )


class NotificationSerializerUpdate(serializers.ModelSerializer):
    """The state of a notification, the only thing that changes."""

    class Meta:
        model = Notification
        fields = ('state',)


class NotificationDataTableSerializer(DataTableSerializer):
    """A page of the table of notifications."""

    data = serializers.ListField(child=NotificationSerializer(), required=True)
