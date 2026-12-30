from rest_framework.pagination import LimitOffsetPagination


class SparkPagination(LimitOffsetPagination):
    """Shared by the SPARK list endpoints (framework agreements, stock and later ones)."""

    max_limit = 500
