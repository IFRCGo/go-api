from django.utils import timezone
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from spark.fabric.framework_agreement.rules import (
    ExpirationPeriod,
    get_expiration_period,
)
from spark.models import FrameworkAgreementLine


class FrameworkAgreementLineSerializer(serializers.ModelSerializer):
    """Fields every SPARK user sees."""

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
            "item_category_code",
            "item_sub_category",
            "item_sub_category_code",
            "unit_of_measure",
            "incoterm",
            "start_date",
            "end_date",
            "status",
            "workflow_status",
            "expiration_period",
        )

    @extend_schema_field(serializers.ChoiceField(choices=ExpirationPeriod.choices))
    def get_expiration_period(self, obj: FrameworkAgreementLine) -> str:
        return get_expiration_period(obj.end_date, timezone.localdate())


class FrameworkAgreementLineIfrcSerializer(FrameworkAgreementLineSerializer):
    """Adds supplier and price, for IFRC users only (spark.permissions.is_spark_ifrc_user)."""

    class Meta(FrameworkAgreementLineSerializer.Meta):
        fields = FrameworkAgreementLineSerializer.Meta.fields + FrameworkAgreementLine.IFRC_ONLY_FIELDS


class CodeNameSerializer(serializers.Serializer):
    """Filter option: send the code, show the name."""

    code = serializers.CharField()
    name = serializers.CharField()


class FrameworkAgreementFilterOptionsSerializer(serializers.Serializer):
    coverage = serializers.ListField(child=serializers.CharField())
    goods_service = serializers.ListField(child=serializers.CharField())
    item_category = CodeNameSerializer(many=True)
    item_sub_category = CodeNameSerializer(many=True)
    incoterm = serializers.ListField(child=serializers.CharField())


class FrameworkAgreementAggregatedSerializer(serializers.Serializer):
    framework_agreements = serializers.IntegerField()
    countries_covered = serializers.IntegerField()
    item_categories_covered = serializers.IntegerField()
