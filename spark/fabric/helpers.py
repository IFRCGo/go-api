import abc
import csv
import os
import typing

from django.conf import settings

# Strings from CSV, typed values (Decimal, date, int) from the SQL reader
FabricRow = dict[str, typing.Any]


class FabricReadError(Exception):
    pass


class BaseFabricHelper(abc.ABC):
    """Reads Fabric (logistics_gold) tables as rows keyed by the Fabric column names."""

    @abc.abstractmethod
    def read_table(self, table: str, columns: list[str]) -> typing.Iterator[FabricRow]:
        raise NotImplementedError


class CsvFabricHelper(BaseFabricHelper):
    """Reads `<table>.csv` files shaped like the Fabric tables (dummy data for local development)."""

    def __init__(self, directory: str):
        self.directory = directory

    def read_table(self, table: str, columns: list[str]) -> typing.Iterator[FabricRow]:
        path = os.path.join(self.directory, f"{table}.csv")
        if not os.path.isfile(path):
            raise FabricReadError(f"CSV file not found for table {table}: {path}")

        with open(path, newline="", encoding="utf-8-sig") as fp:
            reader = csv.DictReader(fp)
            missing_columns = set(columns) - set(reader.fieldnames or [])
            if missing_columns:
                raise FabricReadError(f"Table {table} is missing columns: {sorted(missing_columns)}")
            for row in reader:
                yield {column: row[column] for column in columns}


def get_fabric_helper() -> BaseFabricHelper:
    if settings.GO_ENVIRONMENT != "development":
        # TODO(susilnem): Fabric SQL reader (A5.1.1)
        raise FabricReadError(f"No Fabric reader for {settings.GO_ENVIRONMENT} yet, only the local CSV reader")
    return CsvFabricHelper(settings.FABRIC_CSV_DIR)
