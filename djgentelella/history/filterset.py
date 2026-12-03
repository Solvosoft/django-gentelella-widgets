
from django.contrib.admin.models import LogEntry
from django.db.models import Field, JSONField
from django_filters import DateTimeFromToRangeFilter
from django_filters.rest_framework import CharFilter, ChoiceFilter, FilterSet

from djgentelella.fields.drfdatetime import DateTimeRangeTextWidget
from djgentelella.history.diffs import DIFFS_KEY, JUSTIFICATION_KEY
from djgentelella.history.utils import action_choices
from djgentelella.jsonutils import loads as json_loads

#: What a segment of a path must not be: a lookup reads the JSON as a whole.
LOOKUPS = frozenset(JSONField().get_lookups()) | frozenset(Field.get_lookups())


#: The keys of one search and the segments of one path: each is a join of lookups.
MAX_KEYS, MAX_SEGMENTS = 20, 10


def plain_path(key):
    """Whether ``key`` is the path of a value of the JSON, and nothing else."""
    parts = key.split('__')
    return bool(key) and '\0' not in key and len(parts) <= MAX_SEGMENTS and all(
        part and part not in LOOKUPS for part in parts)


class HistoryFilterSet(FilterSet):
    """Filters of the table of the history."""

    action_time = DateTimeFromToRangeFilter(
        widget=DateTimeRangeTextWidget(attrs={'placeholder': 'DD/MM/YYYY/'})
    )

    action_flag = ChoiceFilter(
        field_name='action_flag',
        # Read on each form: actions registered after import show up too.
        choices=action_choices,
    )

    # ?extra={"key": "value", ...} — entries whose HistoryRelation data
    # contains every given key/value pair.
    extra = CharFilter(method='filter_extra')

    def filter_extra(self, queryset, name, value):
        """Filter by 1..n keys of the relations' JSON payload.

        All the pairs must match on the SAME relation row, hence the single
        ``filter()`` call.  Built as chained key lookups instead of
        ``data__contains`` because SQLite (where the library's tests run)
        does not implement JSONField containment.
        """
        try:
            wanted = json_loads(value)
        except (TypeError, ValueError):
            return queryset.none()
        if not isinstance(wanted, dict) or not wanted:
            return queryset.none()
        # The values of a row are not found out by counting.
        if any(str(key).split('__')[0] in (DIFFS_KEY, JUSTIFICATION_KEY)
               for key in wanted):
            return queryset.none()
        if len(wanted) > MAX_KEYS or not all(plain_path(key) for key in wanted):
            return queryset.none()
        lookups = {
            'gt_relations__data__%s' % key: val for key, val in wanted.items()
        }
        return queryset.filter(**lookups).distinct()

    class Meta:
        model = LogEntry
        fields = {
            'object_repr': ['icontains'],
            'change_message': ['icontains'],
            'user': ['exact'],
        }
