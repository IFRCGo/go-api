import datetime
import logging
import typing

import sentry_sdk
from django.core.exceptions import ValidationError
from django.db import connection, models
from django.utils import timezone

from main.managers import BulkCreateManager

from .helpers import BaseFabricHelper, FabricRow
from .tables import FabricTable

logger = logging.getLogger(__name__)

# All invalid Fabric rows group into one Sentry issue, split by the table tag
INVALID_ROW_FINGERPRINT = ["spark-fabric-invalid-row"]
# Errors sent per table, so a Fabric format change does not send thousands of Sentry events
MAX_INVALID_ROW_ERRORS = 10


def truncate_tables(*model_classes: type[models.Model]):
    """Not .delete(): api.receivers.log_deletion writes a log row for every deleted row."""
    table_names = ", ".join(connection.ops.quote_name(model._meta.db_table) for model in model_classes)
    # Postgres refuses TRUNCATE while deferred FK checks from the same transaction are pending
    if connection.in_atomic_block:
        connection.check_constraints()
    with connection.cursor() as cursor:
        cursor.execute(f"TRUNCATE TABLE {table_names} RESTART IDENTITY")


def clear_stage_tables(tables: list[FabricTable]):
    truncate_tables(*[table.model for table in tables])
    logger.info("Cleared stage tables: %s", ", ".join(table.name for table in tables))


def _row_to_stage_kwargs(fields: dict[str, models.Field], required_fields: list[str], row: FabricRow) -> dict:
    """Convert raw Fabric values to stage model values. Raises ValidationError with one message per bad column."""
    kwargs = {}
    errors = []
    for column, field in fields.items():
        value = row.get(column)
        if isinstance(value, str):
            # Postgres text cannot hold NUL
            value = value.replace("\x00", "").strip()
        if value in ("", None):
            value = None
        else:
            try:
                value = field.to_python(value)
                # Size checks (decimal digits, bigint range): bulk_create would fail on them
                field.run_validators(value)
            except ValidationError as e:
                # Error codes only: the raw value can be a supplier name or a price, and goes to Sentry
                errors.append(f"{column}: {', '.join(sorted({error.code or 'invalid' for error in e.error_list}))}")
                continue
            # Fabric datetime2 has no timezone
            if isinstance(field, models.DateTimeField) and timezone.is_naive(value):
                value = timezone.make_aware(value, datetime.timezone.utc)
        kwargs[field.name] = value

    errors.extend(f"{name}: missing" for name in required_fields if name in kwargs and kwargs[name] is None)
    if errors:
        raise ValidationError(errors)
    return kwargs


def _log_invalid_rows(table_name: str, message: str, *args):
    with sentry_sdk.new_scope() as scope:
        scope.set_tag("spark_fabric_table", table_name)
        scope.fingerprint = INVALID_ROW_FINGERPRINT
        logger.error(message, *args)


def load_stage_tables(helper: BaseFabricHelper, tables: list[FabricTable]):
    """Read each Fabric table into its stage table. Invalid rows are logged and skipped."""
    for table in tables:
        read_count = 0
        skipped_count = 0
        error_count = 0
        fields = {
            column: typing.cast(models.Field, table.model._meta.get_field(field_name))
            for column, field_name in table.columns.items()
        }
        required_fields = table.required_fields
        bulk_manager = BulkCreateManager(chunk_size=1000)
        for row_number, row in enumerate(helper.read_table(table.name, list(table.columns.keys())), start=1):
            read_count += 1
            try:
                kwargs = _row_to_stage_kwargs(fields, required_fields, row)
            except ValidationError as e:
                skipped_count += 1
                for error in e.messages:
                    error_count += 1
                    if error_count <= MAX_INVALID_ROW_ERRORS:
                        _log_invalid_rows(table.name, "Skipping invalid row %d in %s: %s", row_number, table.name, error)
                continue
            bulk_manager.add(table.model(**kwargs))
        bulk_manager.done()
        if error_count > MAX_INVALID_ROW_ERRORS:
            _log_invalid_rows(
                table.name,
                "Skipped %d invalid rows in %s (%d errors, first %d logged)",
                skipped_count,
                table.name,
                error_count,
                MAX_INVALID_ROW_ERRORS,
            )
        logger.info(
            "Loaded %s into stage: read=%d loaded=%d skipped=%d",
            table.name,
            read_count,
            read_count - skipped_count,
            skipped_count,
        )
