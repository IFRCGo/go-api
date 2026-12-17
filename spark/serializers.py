from django.utils import timezone
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from spark.framework_agreement import ExpirationPeriod, get_expiration_period
from spark.models import FrameworkAgreementLine


class FrameworkAgreementLineSerializer(serializers.ModelSerializer):
    expiration_period = serializers.SerializerMethodField()

    class Meta:
        model = FrameworkAgreementLine
        fields = (
            "agreement_id",
            "agreement_line_id",
            "owner",
            "coverage",
            "region_countries_covered",
            "country",
            "region",
            "goods_service",
            "item_code",
            "item_name",
            "description",
            "item_category",
            "item_sub_category",
            "unit_price",
            "unit_of_measure",
            "currency",
            "shipping_from_country",
            "incoterm",
            "supplier",
            "start_date",
            "end_date",
            "status",
            "workflow_status",
            "expiration_period",
        )

    @extend_schema_field(serializers.ChoiceField(choices=ExpirationPeriod.choices))
    def get_expiration_period(self, obj: FrameworkAgreementLine) -> str:
        return get_expiration_period(obj.end_date, timezone.localdate())


class FrameworkAgreementFilterOptionsSerializer(serializers.Serializer):
    coverage = serializers.ListField(child=serializers.CharField())
    region_countries_covered = serializers.ListField(child=serializers.CharField())
    goods_service = serializers.ListField(child=serializers.CharField())
    item_category = serializers.ListField(child=serializers.CharField())
    item_sub_category = serializers.ListField(child=serializers.CharField())
    description = serializers.ListField(child=serializers.CharField())
    incoterm = serializers.ListField(child=serializers.CharField())
