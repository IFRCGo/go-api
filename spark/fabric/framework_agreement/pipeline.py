import collections
import datetime
import logging
import typing

from spark.common.rules import get_countries_by_iso2, get_item_categories
from spark.fabric.framework_agreement.rules import (
    OWNER,
    get_business_unit_iso2,
    get_coverage,
    get_coverage_info,
    get_goods_service,
    get_vendor_countries,
)
from spark.fabric.framework_agreement.tables import (
    DIM_AGREEMENT_LINE,
    FCT_AGREEMENT,
    FRAMEWORK_AGREEMENT_STAGE_TABLES,
)
from spark.fabric.pipeline import FabricPipeline
from spark.models import (
    DimAgreementLineStage,
    DimProductCategoryStage,
    DimProductStage,
    DimVendorStage,
    FctAgreementStage,
    FrameworkAgreementLine,
    ProductCategoryHierarchyStage,
)

logger = logging.getLogger(__name__)


class FrameworkAgreementPipeline(FabricPipeline[FrameworkAgreementLine]):
    name = "framework_agreement"
    stage_tables = FRAMEWORK_AGREEMENT_STAGE_TABLES
    required_stage_tables = [FCT_AGREEMENT, DIM_AGREEMENT_LINE]
    live_model = FrameworkAgreementLine

    def transform(self, synced_at: datetime.datetime) -> typing.Iterator[FrameworkAgreementLine]:
        """One row per stage line that has an agreement (as in Power BI)."""
        # NOTE: Duplicate agreement_id in Fabric: the first stage row wins, the others are dropped
        agreements = {
            agreement.agreement_id: agreement
            for agreement in FctAgreementStage.objects.order_by("agreement_id", "id").distinct("agreement_id")
        }
        # NOTE: Duplicate agreement_line_id in Fabric: the first stage row wins, the others are dropped
        lines = (
            DimAgreementLineStage.objects.filter(agreement_id__in=FctAgreementStage.objects.values("agreement_id"))
            .order_by("agreement_line_id", "id")
            .distinct("agreement_line_id")
        )
        # Only the products and vendors in use: Fabric has ~28k products and ~23k vendors
        used_products = DimAgreementLineStage.objects.exclude(product__isnull=True).values("product")
        used_vendors = FctAgreementStage.objects.exclude(vendor__isnull=True).values("vendor")
        # NOTE: Lookups by code: on a duplicate code the last row wins (codes are unique in Fabric today)
        products = {
            code: (name, product_type, category)
            for code, name, product_type, category in DimProductStage.objects.filter(code__in=used_products).values_list(
                "code", "name", "type", "product_category"
            )
        }
        # Whole category tree: needed to find each category's group
        categories = {
            code: (name, level)
            for code, name, level in DimProductCategoryStage.objects.values_list("category_code", "name", "level")
        }
        group_codes = dict(ProductCategoryHierarchyStage.objects.values_list("product_category", "level_3_product_category"))
        vendor_names = dict(DimVendorStage.objects.filter(code__in=used_vendors).values_list("code", "name"))
        vendor_countries = get_vendor_countries(synced_at, used_vendors)
        countries = get_countries_by_iso2()
        # Business units with no GO country (Local) or region (Regional): those lines miss the map and filters
        unresolved_business_units: dict[str, set[str]] = collections.defaultdict(set)
        unknown_product_types: set[str] = set()

        for line in lines.iterator():
            agreement = agreements[line.agreement_id]
            coverage = get_coverage(agreement.classification)
            business_unit = agreement.managing_business_unit_organizational_unit
            iso2 = get_business_unit_iso2(business_unit)
            coverage_info = get_coverage_info(coverage, countries.get(iso2) if iso2 else None)
            if coverage is not None and coverage in (
                FrameworkAgreementLine.Coverage.LOCAL,
                FrameworkAgreementLine.Coverage.REGIONAL,
            ):
                if coverage_info.country_id is None and coverage_info.region_id is None:
                    unresolved_business_units[coverage].add(business_unit or "<empty>")
            # TODO(susilnem): Use PA Line Item/Procurement Category - Group Name once IM adds it to dim_agreement_line
            # The line's own category is mostly empty in Fabric
            item_name, product_type, product_category = products.get(line.product, (None, None, None))
            category_code = line.product_category or product_category
            item_categories = get_item_categories(category_code, categories, group_codes)
            goods_service = get_goods_service(line.product, product_type, agreement.classification)
            if line.product and product_type and goods_service is None:
                unknown_product_types.add(product_type)
            yield FrameworkAgreementLine(
                agreement_id=line.agreement_id,
                agreement_line_id=line.agreement_line_id,
                status=agreement.status,
                workflow_status=agreement.workflow_status,
                start_date=agreement.default_agreement_line_effective_date,
                end_date=agreement.default_agreement_line_expiration_date,
                owner=OWNER,
                coverage=coverage,
                region_countries_covered=coverage_info.region_countries_covered,
                country_id=coverage_info.country_id,
                region_id=coverage_info.region_id,
                goods_service=goods_service,
                item_code=line.product,
                item_name=item_name,
                product_type=product_type,
                description=item_name or item_categories.sub_category,
                item_category=item_categories.category,
                item_category_code=item_categories.category_code,
                item_sub_category=item_categories.sub_category,
                item_sub_category_code=item_categories.sub_category_code,
                unit_price=line.price_per_unit,
                unit_of_measure=line.unit_of_measure,
                currency=agreement.currency_code,
                shipping_from_country=vendor_countries.get(agreement.vendor),
                incoterm=line.delivery_term,
                supplier=vendor_names.get(agreement.vendor),
                synced_at=synced_at,
            )

        if unknown_product_types:
            logger.warning("Product types with no Goods / Service: %s", ", ".join(sorted(unknown_product_types)))
        for coverage, business_units in unresolved_business_units.items():
            logger.warning(
                "%s agreements with no GO country or region for business units: %s",
                coverage,
                ", ".join(sorted(business_units)),
            )
