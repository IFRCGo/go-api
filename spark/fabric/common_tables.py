from spark.fabric.tables import FabricTable
from spark.models import (
    DimProductCategoryStage,
    DimProductStage,
    ProductCategoryHierarchyStage,
)

# COMMON TABLES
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

COMMON_STAGE_TABLES = [
    DIM_PRODUCT,
    DIM_PRODUCT_CATEGORY,
    PRODUCT_CATEGORY_HIERARCHY,
]
