import datetime

from rest_framework import serializers


class MediaSerializer(serializers.Serializer):
    """The media of a slide."""

    url = serializers.URLField()
    caption = serializers.CharField(required=False)
    credit = serializers.CharField(required=False)
    thumbnail = serializers.URLField(required=False)
    alt = serializers.CharField(required=False)
    title = serializers.CharField(required=False)
    link = serializers.URLField(required=False)
    link_target = serializers.CharField(required=False)


class TextSerializer(serializers.Serializer):
    """The text of a slide."""

    headline = serializers.CharField()
    text = serializers.CharField()


class DateSerializer(serializers.BaseSerializer):
    """A date in the parts TimelineJS reads."""

    def to_representation(self, obj):
        # A datetime is a date too.
        if isinstance(obj, datetime.datetime):
            return {'month': obj.month,
                    'day': obj.day,
                    'year': obj.year,
                    'hour': obj.hour,
                    'minute': obj.minute,
                    'second': obj.second,
                    'millisecond': obj.microsecond // 1000}
        if isinstance(obj, datetime.date):
            return {'month': obj.month,
                    'day': obj.day,
                    'year': obj.year}
        return {'year': obj}


class SlideSerializer(serializers.Serializer):
    """A slide of a TimeLine."""

    start_date = DateSerializer()
    end_date = DateSerializer(required=False)
    text = TextSerializer(required=False)
    media = MediaSerializer(required=False)
    group = serializers.CharField(required=False)
    display_date = serializers.CharField(required=False)
    background = serializers.CharField(required=False)
    autolink = serializers.BooleanField(default=True)
    unique_id = serializers.CharField(required=False)


class EraSerializer(serializers.Serializer):
    """A named period of a TimeLine."""

    start_date = DateSerializer()
    end_date = DateSerializer()
    text = serializers.CharField()


class GTimelineBase(serializers.Serializer):
    """See: https://timeline.knightlab.com/docs/json-format.html#json-slide"""

    title = SlideSerializer(required=False)
    events = SlideSerializer(many=True)
    scale = serializers.CharField(default='human')
    eras = EraSerializer(many=True)
