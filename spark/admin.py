from django.contrib import admin

from dref.admin import ReadOnlyMixin
from spark.models import FrameworkAgreementLine
from spark.permissions import is_spark_ifrc_user


@admin.register(FrameworkAgreementLine)
class FrameworkAgreementLineAdmin(ReadOnlyMixin, admin.ModelAdmin):
    """Read only: rows are rebuilt from Fabric on every pull."""

    list_display = (
        "agreement_line_id",
        "agreement_id",
        "coverage",
        "region_countries_covered",
        "item_category",
        "item_sub_category",
        "status",
        "workflow_status",
        "end_date",
        "synced_at",
    )
    list_filter = ("coverage", "status", "workflow_status", "item_category")
    search_fields = (
        "agreement_id",
        "agreement_line_id",
        "item_category",
        "item_sub_category",
        "item_code",
        "description",
        "supplier",
    )
    list_select_related = ("country", "region")
    ordering = ("agreement_id", "agreement_line_id")

    def get_fields(self, request, obj=None):
        fields = super().get_fields(request, obj)
        if is_spark_ifrc_user(request.user):
            return fields
        return [field for field in fields if field not in FrameworkAgreementLine.IFRC_ONLY_FIELDS]

    def lookup_allowed(self, lookup, value, request=None):
        # URL filters (?supplier__istartswith=A) could reveal the hidden values
        if lookup.split("__")[0] in FrameworkAgreementLine.IFRC_ONLY_FIELDS and not is_spark_ifrc_user(
            getattr(request, "user", None)
        ):
            return False
        return super().lookup_allowed(lookup, value, request)

    def get_search_fields(self, request):
        search_fields = super().get_search_fields(request)
        if is_spark_ifrc_user(request.user):
            return search_fields
        return [field for field in search_fields if field not in FrameworkAgreementLine.IFRC_ONLY_FIELDS]
