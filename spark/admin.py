from django.contrib import admin

from dref.admin import ReadOnlyMixin
from spark.models import FrameworkAgreementLine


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
