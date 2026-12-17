from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from main.permissions import DenyGuestUserPermission
from spark.filter_set import FrameworkAgreementLineFilterSet
from spark.models import FrameworkAgreementLine
from spark.serializers import (
    FrameworkAgreementFilterOptionsSerializer,
    FrameworkAgreementLineSerializer,
)


class FrameworkAgreementLineViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    """Live framework agreement lines (client live-agreement rule applied for today)."""

    serializer_class = FrameworkAgreementLineSerializer
    permission_classes = [IsAuthenticated, DenyGuestUserPermission]
    filterset_class = FrameworkAgreementLineFilterSet
    search_fields = ("agreement_id", "item_code", "description", "item_category", "item_sub_category")
    ordering_fields = (
        "agreement_id",
        "coverage",
        "region_countries_covered",
        "goods_service",
        "item_category",
        "description",
        "unit_price",
        "start_date",
        "end_date",
    )
    ordering = ("agreement_id", "agreement_line_id")

    def get_queryset(self):
        return FrameworkAgreementLine.objects.live(timezone.localdate())

    @extend_schema(responses=FrameworkAgreementFilterOptionsSerializer, filters=False)
    @action(detail=False, methods=["get"], url_path="filter-options", pagination_class=None)
    def filter_options(self, request):
        queryset = self.get_queryset()

        def distinct_values(field):
            return list(
                queryset.exclude(**{f"{field}__isnull": True})
                .exclude(**{field: ""})
                .order_by(field)
                .values_list(field, flat=True)
                .distinct()
            )

        data = {
            "coverage": distinct_values("coverage"),
            "region_countries_covered": distinct_values("region_countries_covered"),
            "goods_service": distinct_values("goods_service"),
            "item_category": distinct_values("item_category"),
            "item_sub_category": distinct_values("item_sub_category"),
            "description": distinct_values("description"),
            "incoterm": distinct_values("incoterm"),
        }
        return Response(FrameworkAgreementFilterOptionsSerializer(data).data)
