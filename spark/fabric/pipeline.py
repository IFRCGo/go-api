import abc
import datetime
import logging
import typing

from django.db import models, transaction

from main.managers import BulkCreateManager
from spark.fabric.helpers import BaseFabricHelper
from spark.fabric.pull import load_stage_tables, truncate_tables
from spark.fabric.tables import FabricTable

logger = logging.getLogger(__name__)

LiveModel = typing.TypeVar("LiveModel", bound=models.Model)


class PipelineError(Exception):
    pass


class FabricPipeline(abc.ABC, typing.Generic[LiveModel]):
    """Extract Fabric views into stage, transform stage into live rows, load them into the live table."""

    name: str
    stage_tables: list[FabricTable]
    """Module views, extracted after the common ones"""
    required_stage_tables: list[FabricTable]
    """Must have rows after extract, otherwise the live table is left as it is"""
    live_model: type[LiveModel]

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        if abc.ABC in cls.__bases__:
            return
        missing = [attr for attr in ("name", "stage_tables", "required_stage_tables", "live_model") if not hasattr(cls, attr)]
        if missing:
            raise NotImplementedError(f"Please define {', '.join(missing)} for {cls.__name__}")

    def extract(self, helper: BaseFabricHelper):
        """Fabric -> stage. Invalid rows are skipped and logged."""
        logger.info("Extracting %s tables into stage: %s", self.name, ", ".join(table.name for table in self.stage_tables))
        load_stage_tables(helper, self.stage_tables)
        for table in self.required_stage_tables:
            if not table.model.objects.exists():
                raise PipelineError(f"No valid rows in {table.name}, keeping the previous {self.name} data")

    @abc.abstractmethod
    def transform(self, synced_at: datetime.datetime) -> typing.Iterator[LiveModel]:
        """Stage -> live rows, with the module rules."""

    def load(self, rows: typing.Iterable[LiveModel]) -> int:
        """Replace the live table in one transaction: any error, or no rows, keeps the previous data."""
        logger.info("Transforming and loading %s into %s", self.name, self.live_model._meta.db_table)
        rows = iter(rows)
        # NOTE: The rest of the rows are built while TRUNCATE locks the live table, so API reads wait.
        # Fine for FA (seconds). For large modules (Stock), build all rows first or load a shadow table.
        # The first row runs the transform lookups before TRUNCATE locks the live table for API reads
        first_row = next(rows, None)
        if first_row is None:
            raise PipelineError(f"No {self.name} rows built, keeping the previous data")
        count = 1
        with transaction.atomic():
            truncate_tables(self.live_model)
            bulk_manager = BulkCreateManager(chunk_size=1000)
            bulk_manager.add(first_row)
            for row in rows:
                bulk_manager.add(row)
                count += 1
            bulk_manager.done()
        return count

    def run(self, helper: BaseFabricHelper, synced_at: datetime.datetime):
        logger.info("SPARK %s pipeline started", self.name)
        self.extract(helper)
        loaded = self.load(self.transform(synced_at))
        logger.info("SPARK %s pipeline completed: loaded=%d", self.name, loaded)
