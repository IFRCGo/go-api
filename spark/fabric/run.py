import logging

from django.utils import timezone

from spark.fabric.common_tables import COMMON_STAGE_TABLES
from spark.fabric.framework_agreement.pipeline import FrameworkAgreementPipeline
from spark.fabric.helpers import BaseFabricHelper, get_fabric_helper
from spark.fabric.pipeline import FabricPipeline
from spark.fabric.pull import clear_stage_tables, load_stage_tables

logger = logging.getLogger(__name__)

# NOTE: A new module adds its FabricPipeline subclass here (its views go in its own stage_tables).
PIPELINES: list[type[FabricPipeline]] = [
    FrameworkAgreementPipeline,
]


class SparkFabricPullError(Exception):
    pass


def pull_from_fabric(
    helper: BaseFabricHelper | None = None,
    pipelines: list[type[FabricPipeline]] | None = None,
) -> None:
    """Common views once, then each pipeline on its own: a failed one keeps its old data and the others still run."""
    helper = helper or get_fabric_helper()
    pipelines = PIPELINES if pipelines is None else pipelines
    synced_at = timezone.now()
    all_tables = COMMON_STAGE_TABLES + [table for pipeline in pipelines for table in pipeline.stage_tables]
    logger.info("SPARK Fabric pull started, reader: %s", type(helper).__name__)

    clear_stage_tables(all_tables)
    logger.info("Loading common tables into stage")
    load_stage_tables(helper, COMMON_STAGE_TABLES)
    logger.info("Loaded common tables into stage: %s", ", ".join(table.name for table in COMMON_STAGE_TABLES))
    failed: dict[str, Exception] = {}
    for pipeline_class in pipelines:
        pipeline = pipeline_class()
        try:
            pipeline.run(helper, synced_at)
        except Exception as e:
            # Warning, not error: the raise below is the one Sentry event, with this traceback as its cause
            logger.warning("SPARK %s pipeline failed, previous data kept", pipeline.name, exc_info=True)
            failed[pipeline.name] = e
    if failed:
        # Stage is kept for debugging until the next pull
        logger.warning("Stage tables kept for debugging until the next pull")
        raise SparkFabricPullError(f"SPARK Fabric pull failed for: {', '.join(failed)}") from next(iter(failed.values()))

    # TODO(susilnem): Decide if stage needs clearing after every success, as the next run clears it at the start
    # (keeping it helps debugging, clearing it keeps large Stock stage rows out of the DB and backups)
    clear_stage_tables(all_tables)
    logger.info("SPARK Fabric pull finished")
