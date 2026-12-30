from spark.fabric.tables import FabricTable
from spark.models import (
    DimAgreementLineStage,
    DimVendorPhysicalAddressStage,
    DimVendorStage,
    FctAgreementStage,
)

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

FRAMEWORK_AGREEMENT_STAGE_TABLES = [
    FCT_AGREEMENT,
    DIM_AGREEMENT_LINE,
    DIM_VENDOR,
    DIM_VENDOR_PHYSICAL_ADDRESS,
]
