import dataclasses

from django.db import models

from spark.models import (
    DimAgreementLineStage,
    DimProductCategoryStage,
    DimProductStage,
    DimVendorPhysicalAddressStage,
    DimVendorStage,
    FctAgreementStage,
    ProductCategoryHierarchyStage,
)


@dataclasses.dataclass(frozen=True)
class FabricTable:
    name: str
    """Fabric view name (logistics_gold.go_spark)"""
    model: type[models.Model]
    """Stage model the rows are loaded into"""
    columns: dict[str, str]
    """Fabric column name -> stage model field name"""

    @property
    def required_fields(self) -> list[str]:
        return [
            field.name
            for field in self.model._meta.concrete_fields
            if not field.primary_key and field.name in self.columns.values() and not field.null
        ]


FCT_AGREEMENT = FabricTable(
    name="fct_agreement",
    model=FctAgreementStage,
    columns={
        "agreement_id": "agreement_id",
        "classification": "classification",
        "status": "status",
        "workflow_status": "workflow_status",
        "default_agreement_line_effective_date": "default_agreement_line_effective_date",
        "default_agreement_line_expiration_date": "default_agreement_line_expiration_date",
        "managing_business_unit_organizational_unit": "managing_business_unit_organizational_unit",
        "currency_code": "currency_code",
        "vendor": "vendor",
    },
)

DIM_AGREEMENT_LINE = FabricTable(
    name="dim_agreement_line",
    model=DimAgreementLineStage,
    columns={
        "agreement_line_id": "agreement_line_id",
        "agreement_id": "agreement_id",
        "product": "product",
        "product_category": "product_category",
        "price_per_unit": "price_per_unit",
        "unit_of_measure": "unit_of_measure",
        "delivery_term": "delivery_term",
    },
)

DIM_PRODUCT = FabricTable(
    name="dim_product",
    model=DimProductStage,
    columns={
        "id": "code",
        "name": "name",
        "type": "type",
        "product_category": "product_category",
    },
)

DIM_PRODUCT_CATEGORY = FabricTable(
    name="dim_product_category",
    model=DimProductCategoryStage,
    columns={
        "category_code": "category_code",
        "name": "name",
        "level": "level",
    },
)

PRODUCT_CATEGORY_HIERARCHY = FabricTable(
    name="product_category_hierarchy_flattened",
    model=ProductCategoryHierarchyStage,
    columns={
        "product_category": "product_category",
        "level_3_product_category": "level_3_product_category",
    },
)

DIM_VENDOR = FabricTable(
    name="dim_vendor",
    model=DimVendorStage,
    columns={
        "code": "code",
        "name": "name",
    },
)

DIM_VENDOR_PHYSICAL_ADDRESS = FabricTable(
    name="dim_vendor_physical_address",
    model=DimVendorPhysicalAddressStage,
    columns={
        "id": "vendor_code",
        "country": "country",
        "valid_from": "valid_from",
        "valid_to": "valid_to",
    },
)

FRAMEWORK_AGREEMENT_TABLES = [
    FCT_AGREEMENT,
    DIM_AGREEMENT_LINE,
    DIM_PRODUCT,
    DIM_PRODUCT_CATEGORY,
    PRODUCT_CATEGORY_HIERARCHY,
    DIM_VENDOR,
    DIM_VENDOR_PHYSICAL_ADDRESS,
]
