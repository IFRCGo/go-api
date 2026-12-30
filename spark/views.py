from django.db.models import Count, Q
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response

from api.models import Country, CountryType
from main.permissions import DenyGuestUserPermission
from spark.filter_set import FrameworkAgreementLineFilterSet
from spark.models import FrameworkAgreementLine
from spark.pagination import SparkPagination
from spark.permissions import is_spark_ifrc_user
from spark.serializers import (
    FrameworkAgreementAggregatedSerializer,
    FrameworkAgreementFilterOptionsSerializer,
    FrameworkAgreementLineIfrcSerializer,
    FrameworkAgreementLineSerializer,
)


class FrameworkAgreementLineViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    """Live framework agreement lines (client live-agreement rule applied for today)."""

    serializer_class = FrameworkAgreementLineSerializer
    permission_classes = [IsAuthenticated, DenyGuestUserPermission]
    pagination_class = SparkPagination
    filterset_class = FrameworkAgreementLineFilterSet
    search_fields = ("agreement_id", "item_code", "description", "item_category", "item_sub_category")
    ordering_fields = (
        "agreement_id",
        "coverage",
        "region_countries_covered",
        "goods_service",
        "item_category",
        "description",
        "start_date",
        "end_date",
    )

    def get_queryset(self):
        return FrameworkAgreementLine.live(timezone.localdate())

    def get_serializer_class(self):
        if is_spark_ifrc_user(self.request.user):
            return FrameworkAgreementLineIfrcSerializer
        return FrameworkAgreementLineSerializer

    @extend_schema(
        responses=FrameworkAgreementLineIfrcSerializer(many=True),
        description="Supplier and price fields are returned to IFRC users only.",
    )
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    # filters=True: same filters as the list
    @extend_schema(responses=FrameworkAgreementAggregatedSerializer, filters=True)
    @action(detail=False, methods=["get"], pagination_class=None, renderer_classes=[JSONRenderer])
    def aggregated(self, request):
        """Key figures for the live agreements matching the list filters."""
        queryset = self.filter_queryset(self.get_queryset())
        data = queryset.aggregate(
            framework_agreements=Count("agreement_id", distinct=True),
            item_categories_covered=Count("item_category", distinct=True, filter=~Q(item_category="")),
        )
        # Client rule: countries of local agreements plus every country in the regions of regional ones
        data["countries_covered"] = Country.objects.filter(
            Q(id__in=queryset.filter(coverage=FrameworkAgreementLine.Coverage.LOCAL).values("country"))
            | Q(
                region__in=queryset.filter(coverage=FrameworkAgreementLine.Coverage.REGIONAL).values("region"),
                record_type=CountryType.COUNTRY,
                independent=True,
                is_deprecated=False,
            )
        ).count()
        return Response(FrameworkAgreementAggregatedSerializer(data).data)

    @extend_schema(responses=FrameworkAgreementFilterOptionsSerializer, filters=False)
    @action(
        detail=False,
        methods=["get"],
        url_path="filter-options",
        pagination_class=None,
        renderer_classes=[JSONRenderer],
    )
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

        def code_name_pairs(code_field, name_field):
            """Filter by code, show the name, sorted by name."""
            rows = (
                queryset.exclude(**{f"{code_field}__isnull": True})
                .exclude(**{code_field: ""})
                .order_by(name_field, code_field)
                .values_list(code_field, name_field)
                .distinct()
            )
            return [{"code": code, "name": name or code} for code, name in rows]

        data = {
            "coverage": distinct_values("coverage"),
            "goods_service": distinct_values("goods_service"),
            "item_category": code_name_pairs("item_category_code", "item_category"),
            "item_sub_category": code_name_pairs("item_sub_category_code", "item_sub_category"),
            "incoterm": distinct_values("incoterm"),
        }
        return Response(FrameworkAgreementFilterOptionsSerializer(data).data)
