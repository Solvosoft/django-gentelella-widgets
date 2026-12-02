"""The pagination of the tables."""

from rest_framework.pagination import LimitOffsetPagination

#: The largest LIMIT and OFFSET every database takes.
MAX_NUMBER = 2 ** 31 - 1


class GTLimitOffsetPagination(LimitOffsetPagination):
    """``LimitOffsetPagination`` that asks the database for numbers it can
    take: ``?limit=`` of forty digits was a 500."""

    def get_limit(self, request):
        limit = super().get_limit(request)
        return limit if limit is None else min(limit, MAX_NUMBER)

    def get_offset(self, request):
        return min(super().get_offset(request), MAX_NUMBER)
