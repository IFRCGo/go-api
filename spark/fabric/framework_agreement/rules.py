import dataclasses
import datetime

from django.db import models

from spark.common.rules import CountryInfo
from spark.models import DimVendorPhysicalAddressStage, FrameworkAgreementLine

OWNER = "IFRC"


class ExpirationPeriod(models.TextChoices):
    EXPIRED = "Expired"
    MONTHS_0_6 = "0-6 Months"
    MONTHS_6_12 = "6-12 Months"
    MONTHS_12_24 = "12-24 Months"
    MONTHS_24_PLUS = "24+ Months"


@dataclasses.dataclass(frozen=True)
class CoverageInfo:
    region_countries_covered: str | None
    country_id: int | None = None
    region_id: int | None = None


def get_coverage(classification: str | None) -> str | None:
    """FA Geographical Coverage: first word of the PA Type (classification)."""
    first_word = (classification or "").strip().split(" ")[0]
    if first_word in FrameworkAgreementLine.Coverage.values:
        return first_word
    return None


# TODO(susilnem): Use PA BU Country Name / PA BU Region Name once IM adds them to fct_agreement
def get_business_unit_iso2(organizational_unit: str | None) -> str | None:
    """The organizational unit starts with the ISO2 country code, for example 'HU1'."""
    iso2 = (organizational_unit or "").strip()[:2].upper()
    return iso2 if len(iso2) == 2 else None


def get_coverage_info(coverage: str | None, country: CountryInfo | None) -> CoverageInfo:
    """Local -> business unit country, Regional -> its region, Global -> 'Global', otherwise None."""
    if coverage == FrameworkAgreementLine.Coverage.LOCAL:
        if country is None:
            return CoverageInfo(None)
        return CoverageInfo(country.name, country_id=country.id)
    if coverage == FrameworkAgreementLine.Coverage.REGIONAL:
        if country is None or country.region_id is None:
            return CoverageInfo(None)
        return CoverageInfo(country.region_name, region_id=country.region_id)
    if coverage == FrameworkAgreementLine.Coverage.GLOBAL:
        return CoverageInfo(FrameworkAgreementLine.Coverage.GLOBAL)
    return CoverageInfo(None)


def get_expiration_period(end_date: datetime.date | None, today: datetime.date) -> str:
    """Whole months until the end date, like Fabric's Months Until PA Expiration. No end date counts as 24+ Months."""
    if end_date is None:
        return ExpirationPeriod.MONTHS_24_PLUS
    months = (end_date.year - today.year) * 12 + (end_date.month - today.month)
    if months < 0:
        return ExpirationPeriod.EXPIRED
    if months <= 6:
        return ExpirationPeriod.MONTHS_0_6
    if months <= 12:
        return ExpirationPeriod.MONTHS_6_12
    if months <= 24:
        return ExpirationPeriod.MONTHS_12_24
    return ExpirationPeriod.MONTHS_24_PLUS


PRODUCT_TYPE_GOODS_SERVICE = {
    "Item": FrameworkAgreementLine.GoodsService.GOODS,
    "Service": FrameworkAgreementLine.GoodsService.SERVICES,
}


def get_goods_service(item_code: str | None, product_type: str | None, classification: str | None) -> str | None:
    """Item lines: from the product type. Other lines: from the PA Type (classification)."""
    if item_code:
        # Unknown product types give None: the filter only accepts Goods or Services
        return PRODUCT_TYPE_GOODS_SERVICE.get(product_type) if product_type else None
    classification = classification or ""
    if "Item" in classification:
        return FrameworkAgreementLine.GoodsService.GOODS
    if "Service" in classification:
        return FrameworkAgreementLine.GoodsService.SERVICES
    return None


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
