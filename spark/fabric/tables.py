import dataclasses

from django.db import models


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
