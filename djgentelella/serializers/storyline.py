from rest_framework import serializers


class DataSerializer(serializers.Serializer):
    """Where the data of a StoryLine is, and its columns."""

    data_column_name = serializers.CharField(required=True)
    datetime_format = serializers.CharField(
        required=True)  # still missing to validate date format
    datetime_column_name = serializers.CharField(required=True)
    url = serializers.CharField(required=True)


class ChartSerializer(serializers.Serializer):
    """The axes of a StoryLine."""

    datetime_format = serializers.CharField(required=True)
    y_axis_label = serializers.CharField(required=False)


class CardSerializer(serializers.Serializer):
    """A card of a StoryLine."""

    title = serializers.CharField(required=True)
    text = serializers.CharField(required=True)
    row_number = serializers.CharField(required=True)
    display_date = serializers.CharField()


class SliderSerializer(serializers.Serializer):
    """The cards of a StoryLine."""

    start_at_card = serializers.CharField()
    title_column_name = serializers.CharField(required=True)
    text_column_name = serializers.CharField(required=True)
    cards = CardSerializer(many=True, required=False)  # needs to check if cards work


class OptionsSerializer(serializers.Serializer):
    """The options of a StoryLine."""

    data = DataSerializer(required=True)
    chart = ChartSerializer(required=True)
    slider = SliderSerializer(required=True)
