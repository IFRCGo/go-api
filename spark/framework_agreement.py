import dataclasses
import datetime
import logging

from dateutil.relativedelta import relativedelta
from django.db import models, transaction
from django.utils import timezone

from api.models import Country, RegionName
from main.managers import BulkCreateManager
from spark.fabric.helpers import BaseFabricHelper, get_fabric_helper
from spark.fabric.pull import clear_stage_tables, load_stage_tables, truncate_tables
from spark.fabric.tables import (
    DIM_AGREEMENT_LINE,
    FCT_AGREEMENT,
    FRAMEWORK_AGREEMENT_TABLES,
)
from spark.models import (
    DimAgreementLineStage,
    DimProductCategoryStage,
    DimProductStage,
    DimVendorPhysicalAddressStage,
    DimVendorStage,
    FctAgreementStage,
    FrameworkAgreementLine,
    ProductCategoryHierarchyStage,
)

logger = logging.getLogger(__name__)

OWNER = "IFRC"
GROUP_CATEGORY_LEVEL = 3  # Product category tree: 1 IFRC, 2 Catalog, 3 Group, 4 Family, 5 Category


class ExpirationPeriod(models.TextChoices):
    EXPIRED = "Expired"
    MONTHS_0_6 = "0-6 Months"
    MONTHS_6_12 = "6-12 Months"
    MONTHS_12_24 = "12-24 Months"
    MONTHS_24_PLUS = "24+ Months"


class FrameworkAgreementPullError(Exception):
    pass


@dataclasses.dataclass(frozen=True)
class CountryInfo:
    id: int
    name: str
    region_id: int | None
    region_name: str | None


@dataclasses.dataclass(frozen=True)
class CoverageInfo:
    region_countries_covered: str
    country_id: int | None = None
    region_id: int | None = None


def get_coverage(classification: str | None) -> str | None:
    """FA Geographical Coverage: first word of the PA Type (classification)."""
    first_word = (classification or "").strip().split(" ")[0]
    if first_word in FrameworkAgreementLine.Coverage.values:
        return first_word
    return None


def get_business_unit_iso2(organizational_unit: str | None) -> str | None:
    """The organizational unit starts with the ISO2 country code, for example 'HU1'."""
    iso2 = (organizational_unit or "").strip()[:2].upper()
    return iso2 if len(iso2) == 2 else None


def get_coverage_info(coverage: str | None, country: CountryInfo | None) -> CoverageInfo:
    """Local -> business unit country, Regional -> its region, Global -> 'Global', otherwise empty."""
    if coverage == FrameworkAgreementLine.Coverage.LOCAL:
        if country is None:
            return CoverageInfo("")
        return CoverageInfo(country.name, country_id=country.id)
    if coverage == FrameworkAgreementLine.Coverage.REGIONAL:
        if country is None or country.region_id is None:
            return CoverageInfo("")
        return CoverageInfo(country.region_name or "", region_id=country.region_id)
    if coverage == FrameworkAgreementLine.Coverage.GLOBAL:
        return CoverageInfo(FrameworkAgreementLine.Coverage.GLOBAL)
    return CoverageInfo("")


def get_item_categories(
    category_code: str | None,
    categories: dict[str, tuple[str | None, int | None]],
    group_codes: dict[str, str | None],
) -> tuple[str | None, str | None]:
    """Item category (the level 3 group) and sub category (the category itself) of a line."""
    if not category_code:
        return None, None
    name, level = categories.get(category_code, (None, None))
    group_code = category_code if level == GROUP_CATEGORY_LEVEL else group_codes.get(category_code)
    group_name = categories.get(group_code, (None, None))[0] if group_code else None
    return group_name, name


def get_expiration_period(end_date: datetime.date | None, today: datetime.date) -> str:
    """No end date counts as 24+ Months (client rule)."""
    if end_date is None:
        return ExpirationPeriod.MONTHS_24_PLUS
    if end_date < today:
        return ExpirationPeriod.EXPIRED
    if end_date <= today + relativedelta(months=6):
        return ExpirationPeriod.MONTHS_0_6
    if end_date <= today + relativedelta(months=12):
        return ExpirationPeriod.MONTHS_6_12
    if end_date <= today + relativedelta(months=24):
        return ExpirationPeriod.MONTHS_12_24
    return ExpirationPeriod.MONTHS_24_PLUS


PRODUCT_TYPE_GOODS_SERVICE = {
    "Item": FrameworkAgreementLine.GoodsService.GOODS,
    "Service": FrameworkAgreementLine.GoodsService.SERVICES,
}
CLASSIFICATION_GOODS_SERVICE = {
    "Items": FrameworkAgreementLine.GoodsService.GOODS,
    "Services": FrameworkAgreementLine.GoodsService.SERVICES,
}


def get_goods_service(product_type: str | None, classification: str | None) -> str | None:
    """From the item's product type. Lines without one use the second word of the PA Type (classification)."""
    if product_type in PRODUCT_TYPE_GOODS_SERVICE:
        return PRODUCT_TYPE_GOODS_SERVICE[product_type]
    words = (classification or "").split()
    return CLASSIFICATION_GOODS_SERVICE.get(words[1]) if len(words) > 1 else None


def get_countries_by_iso2() -> dict[str, CountryInfo]:
    countries = {}
    for row in Country.objects.filter(iso__isnull=False).values("iso", "id", "name", "region_id", "region__name"):
        region_name = RegionName(row["region__name"]).label if row["region__name"] is not None else None
        countries[row["iso"].upper()] = CountryInfo(row["id"], row["name"], row["region_id"], region_name)
    return countries


def get_vendor_countries(now: datetime.datetime, vendor_codes: models.QuerySet) -> dict[str, str | None]:
    """Latest valid_from wins when a vendor has several addresses valid now."""
    countries = {}
    queryset = (
        DimVendorPhysicalAddressStage.objects.filter(vendor_code__in=vendor_codes)
        .filter(models.Q(valid_from__isnull=True) | models.Q(valid_from__lte=now))
        .filter(models.Q(valid_to__isnull=True) | models.Q(valid_to__gte=now))
        .order_by("vendor_code", models.F("valid_from").asc(nulls_first=True))
        .values_list("vendor_code", "country")
    )
    for vendor_code, country in queryset:
        countries[vendor_code] = country
    return countries


def build_framework_agreement_lines(synced_at: datetime.datetime) -> dict[str, int]:
    """Replace FrameworkAgreementLine rows with rows built from the stage tables."""
    logger.info("Building framework agreement lines from stage")
    # First row of a duplicate agreement_id wins, same as for lines
    agreements = {}
    for agreement in FctAgreementStage.objects.order_by("agreement_id", "id"):
        if agreement.agreement_id in agreements:
            logger.warning("Skipping duplicate agreement %s", agreement.agreement_id)
            continue
        agreements[agreement.agreement_id] = agreement
    # Only the products and vendors in use: Fabric has ~28k products and ~23k vendors
    used_products = DimAgreementLineStage.objects.exclude(product__isnull=True).values("product")
    used_vendors = FctAgreementStage.objects.exclude(vendor__isnull=True).values("vendor")
    products = {
        code: (name, product_type, category)
        for code, name, product_type, category in DimProductStage.objects.filter(code__in=used_products).values_list(
            "code", "name", "type", "product_category"
        )
    }
    # Whole category tree: needed to find each category's group
    categories = {
        code: (name, level) for code, name, level in DimProductCategoryStage.objects.values_list("category_code", "name", "level")
    }
    group_codes = dict(ProductCategoryHierarchyStage.objects.values_list("product_category", "level_3_product_category"))
    vendor_names = dict(DimVendorStage.objects.filter(code__in=used_vendors).values_list("code", "name"))
    vendor_countries = get_vendor_countries(synced_at, used_vendors)
    countries = get_countries_by_iso2()

    built_count = 0
    skipped_count = 0
    duplicate_count = 0
    previous_line_id = None
    with transaction.atomic():
        truncate_tables(FrameworkAgreementLine)
        bulk_manager = BulkCreateManager(chunk_size=1000)
        # Sorted by agreement_line_id, so duplicates come one after another
        for line in DimAgreementLineStage.objects.order_by("agreement_line_id", "id").iterator():
            if line.agreement_line_id == previous_line_id:
                duplicate_count += 1
                logger.warning("Skipping duplicate agreement line %s", line.agreement_line_id)
                continue
            previous_line_id = line.agreement_line_id
            agreement = agreements.get(line.agreement_id)
            if agreement is None:
                skipped_count += 1
                logger.warning("Skipping line %s: agreement %s not found", line.agreement_line_id, line.agreement_id)
                continue
            built_count += 1
            coverage = get_coverage(agreement.classification)
            iso2 = get_business_unit_iso2(agreement.managing_business_unit_organizational_unit)
            coverage_info = get_coverage_info(coverage, countries.get(iso2) if iso2 else None)
            # The line's own category is mostly empty in Fabric
            item_name, product_type, product_category = products.get(line.product, (None, None, None))
            category_code = line.product_category or product_category
            item_category, item_sub_category = get_item_categories(category_code, categories, group_codes)
            bulk_manager.add(
                FrameworkAgreementLine(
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
                    goods_service=get_goods_service(product_type, agreement.classification),
                    item_code=line.product,
                    item_name=item_name,
                    product_type=product_type,
                    description=item_name or item_sub_category,
                    item_category=item_category,
                    item_sub_category=item_sub_category,
                    unit_price=line.price_per_unit,
                    unit_of_measure=line.unit_of_measure,
                    currency=agreement.currency_code,
                    shipping_from_country=vendor_countries.get(agreement.vendor),
                    incoterm=line.delivery_term,
                    supplier=vendor_names.get(agreement.vendor),
                    synced_at=synced_at,
                )
            )
        bulk_manager.done()

    logger.info(
        "Built framework agreement lines: built=%d skipped=%d duplicates=%d",
        built_count,
        skipped_count,
        duplicate_count,
    )
    return {"built": built_count, "skipped": skipped_count, "duplicates": duplicate_count}


def pull_framework_agreements(helper: BaseFabricHelper | None = None) -> dict:
    """A failed pull keeps the last good data, and its stage rows for debugging until the next pull."""
    helper = helper or get_fabric_helper()
    synced_at = timezone.now()
    logger.info("SPARK framework agreement pull started")
    clear_stage_tables(FRAMEWORK_AGREEMENT_TABLES)
    tables = load_stage_tables(helper, FRAMEWORK_AGREEMENT_TABLES)
    for table in (FCT_AGREEMENT, DIM_AGREEMENT_LINE):
        if not table.model.objects.exists():
            raise FrameworkAgreementPullError(f"No valid rows in {table.name}, keeping the previous data")
    lines = build_framework_agreement_lines(synced_at)
    clear_stage_tables(FRAMEWORK_AGREEMENT_TABLES)
    logger.info("SPARK framework agreement pull finished")
    return {"tables": tables, "framework_agreement_lines": lines}
