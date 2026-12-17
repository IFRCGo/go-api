import datetime
import os
import tempfile
import typing
from decimal import Decimal
from unittest import mock

from django.test import TestCase
from django.utils import timezone

from api.factories.country import CountryFactory
from api.factories.region import RegionFactory
from api.models import RegionName, ReversionDifferenceLog
from main.test_case import APITestCase
from spark.fabric.helpers import (
    BaseFabricHelper,
    CsvFabricHelper,
    FabricReadError,
    FabricRow,
)
from spark.fabric.tables import FRAMEWORK_AGREEMENT_TABLES
from spark.framework_agreement import (
    CountryInfo,
    ExpirationPeriod,
    FrameworkAgreementPullError,
    get_business_unit_iso2,
    get_coverage,
    get_coverage_info,
    get_expiration_period,
    get_item_categories,
    pull_framework_agreements,
)
from spark.models import DimAgreementLineStage, FctAgreementStage, FrameworkAgreementLine


class DictFabricHelper(BaseFabricHelper):
    """Returns rows given in code, so tests do not need Fabric or CSV files."""

    def __init__(self, tables: dict[str, list[FabricRow]]):
        self.tables = tables

    def read_table(self, table: str, columns: list[str]) -> typing.Iterator[FabricRow]:
        for row in self.tables.get(table, []):
            yield {column: row.get(column) for column in columns}


def fct_agreement_row(**kwargs) -> FabricRow:
    return {
        "agreement_id": "PA-VE2601236",
        "classification": "Local Items",
        "status": "Effective",
        "workflow_status": "Approved",
        "default_agreement_line_effective_date": "2026-10-01",
        "default_agreement_line_expiration_date": "2026-11-30",
        "managing_business_unit_organizational_unit": "VE1",
        "currency_code": "USD",
        "vendor": "V-0001",
        **kwargs,
    }


def agreement_line_row(**kwargs) -> FabricRow:
    return {
        "agreement_line_id": "PA-VE2601236-1",
        "agreement_id": "PA-VE2601236",
        "product": "P-AMBULANCE",
        "product_category": "",
        "price_per_unit": "5.50",
        "unit_of_measure": "ea",
        "delivery_term": "DAP",
        **kwargs,
    }


def framework_agreement_tables(**overrides) -> dict[str, list[FabricRow]]:
    return {
        "fct_agreement": [fct_agreement_row()],
        "dim_agreement_line": [agreement_line_row()],
        "dim_product": [{"id": "P-AMBULANCE", "product_category": "TTRAAMBU"}],
        # Product category tree: level 3 is the group, level 5 the category
        "dim_product_category": [
            {"category_code": "T", "name": "Transport", "level": "3"},
            {"category_code": "TTRA", "name": "Transports", "level": "4"},
            {"category_code": "TTRAAMBU", "name": "Ambulance", "level": "5"},
        ],
        "product_category_hierarchy_flattened": [
            {"product_category": "TTRA", "level_3_product_category": "T"},
            {"product_category": "TTRAAMBU", "level_3_product_category": "T"},
        ],
        "dim_vendor": [{"code": "V-0001", "name": "Vendor One"}],
        "dim_vendor_physical_address": [
            # Expired address, must not be used
            {"id": "V-0001", "country": "COL", "valid_from": "2020-01-01", "valid_to": "2021-01-01"},
            {"id": "V-0001", "country": "VEN", "valid_from": "2021-01-02", "valid_to": ""},
        ],
        **overrides,
    }


class FrameworkAgreementFieldRuleTest(TestCase):
    def test_coverage(self):
        self.assertEqual(get_coverage("Local Items"), "Local")
        self.assertEqual(get_coverage("Regional Services"), "Regional")
        self.assertEqual(get_coverage("Global Items"), "Global")
        self.assertIsNone(get_coverage("Unknown Items"))
        self.assertIsNone(get_coverage(None))

    def test_business_unit_iso2(self):
        self.assertEqual(get_business_unit_iso2("HU1"), "HU")
        self.assertEqual(get_business_unit_iso2(" ke1 "), "KE")
        self.assertIsNone(get_business_unit_iso2("H"))
        self.assertIsNone(get_business_unit_iso2(None))

    def test_coverage_info(self):
        hungary = CountryInfo(id=1, name="Hungary", region_id=3, region_name="Europe")
        self.assertEqual(get_coverage_info("Local", hungary).region_countries_covered, "Hungary")
        self.assertEqual(get_coverage_info("Local", hungary).country_id, 1)
        self.assertIsNone(get_coverage_info("Local", hungary).region_id)
        self.assertEqual(get_coverage_info("Regional", hungary).region_countries_covered, "Europe")
        self.assertEqual(get_coverage_info("Regional", hungary).region_id, 3)
        self.assertIsNone(get_coverage_info("Regional", hungary).country_id)
        self.assertEqual(get_coverage_info("Global", hungary).region_countries_covered, "Global")
        self.assertEqual(get_coverage_info(None, hungary).region_countries_covered, "")
        # Business unit country not in GO
        self.assertEqual(get_coverage_info("Local", None).region_countries_covered, "")

    def test_item_categories(self):
        categories = {
            "S": ("Services", 3),
            "SADM": ("Administration (Services)", 4),
            "SADMCONS": ("Consultancy", 5),
        }
        group_codes = {"SADM": "S", "SADMCONS": "S"}
        self.assertEqual(get_item_categories("SADMCONS", categories, group_codes), ("Services", "Consultancy"))
        self.assertEqual(get_item_categories("SADM", categories, group_codes), ("Services", "Administration (Services)"))
        # A line linked directly to a group
        self.assertEqual(get_item_categories("S", categories, group_codes), ("Services", "Services"))
        self.assertEqual(get_item_categories(None, categories, group_codes), (None, None))
        self.assertEqual(get_item_categories("UNKNOWN", categories, group_codes), (None, None))

    def test_expiration_period(self):
        today = datetime.date(2026, 11, 23)
        for end_date, expected in [
            (None, ExpirationPeriod.MONTHS_24_PLUS),
            (datetime.date(2026, 10, 31), ExpirationPeriod.EXPIRED),
            (datetime.date(2026, 11, 22), ExpirationPeriod.EXPIRED),
            (datetime.date(2026, 11, 23), ExpirationPeriod.MONTHS_0_6),
            (datetime.date(2027, 5, 23), ExpirationPeriod.MONTHS_0_6),
            (datetime.date(2027, 5, 24), ExpirationPeriod.MONTHS_6_12),
            (datetime.date(2027, 6, 1), ExpirationPeriod.MONTHS_6_12),
            (datetime.date(2027, 11, 1), ExpirationPeriod.MONTHS_6_12),
            (datetime.date(2028, 11, 23), ExpirationPeriod.MONTHS_12_24),
            (datetime.date(2028, 11, 24), ExpirationPeriod.MONTHS_24_PLUS),
            (datetime.date(2028, 12, 1), ExpirationPeriod.MONTHS_24_PLUS),
        ]:
            with self.subTest(end_date=end_date):
                self.assertEqual(get_expiration_period(end_date, today), expected)


class FrameworkAgreementPullTest(TestCase):
    def setUp(self):
        self.americas = RegionFactory.create(name=RegionName.AMERICAS, label="Americas")
        self.venezuela = CountryFactory.create(name="Venezuela", iso="VE", iso3="VEN", region=self.americas)

    def test_pull_builds_lines(self):
        summary = pull_framework_agreements(DictFabricHelper(framework_agreement_tables()))

        self.assertEqual(summary["framework_agreement_lines"], {"built": 1, "skipped": 0, "duplicates": 0})
        line = FrameworkAgreementLine.objects.get()
        self.assertEqual(line.agreement_id, "PA-VE2601236")
        self.assertEqual(line.owner, "IFRC")
        self.assertEqual(line.coverage, "Local")
        self.assertEqual(line.region_countries_covered, "Venezuela")
        self.assertEqual(line.country, self.venezuela)
        self.assertIsNone(line.region)
        # Category through the item: product -> category -> level 3 group
        self.assertEqual(line.item_category, "Transport")
        self.assertEqual(line.item_sub_category, "Ambulance")
        self.assertEqual(line.unit_price, Decimal("5.50"))
        self.assertEqual(line.unit_of_measure, "ea")
        self.assertEqual(line.currency, "USD")
        self.assertEqual(line.shipping_from_country, "VEN")
        self.assertEqual(line.incoterm, "DAP")
        self.assertEqual(line.contact, "Vendor One")
        self.assertEqual(line.start_date, datetime.date(2026, 10, 1))
        self.assertEqual(line.end_date, datetime.date(2026, 11, 30))

        for table in FRAMEWORK_AGREEMENT_TABLES:
            self.assertFalse(table.model.objects.exists(), table.name)

    def test_regional_coverage_and_line_category(self):
        tables = framework_agreement_tables(
            fct_agreement=[fct_agreement_row(classification="Regional Services")],
            # No product, the line's own category is used
            dim_agreement_line=[agreement_line_row(product="", product_category="TTRA")],
        )
        pull_framework_agreements(DictFabricHelper(tables))

        line = FrameworkAgreementLine.objects.get()
        self.assertEqual(line.coverage, "Regional")
        self.assertEqual(line.region_countries_covered, "Americas")
        self.assertEqual(line.region, self.americas)
        self.assertIsNone(line.country)
        self.assertEqual(line.item_category, "Transport")
        self.assertEqual(line.item_sub_category, "Transports")

    def test_invalid_rows_are_skipped(self):
        tables = framework_agreement_tables(
            dim_agreement_line=[
                agreement_line_row(),
                # Missing required agreement_line_id
                agreement_line_row(agreement_line_id=""),
                # Invalid price
                agreement_line_row(agreement_line_id="PA-VE2601236-3", price_per_unit="abc"),
                # Agreement not in fct_agreement
                agreement_line_row(agreement_line_id="PA-XX-1", agreement_id="PA-XX"),
            ],
        )
        summary = pull_framework_agreements(DictFabricHelper(tables))

        self.assertEqual(summary["tables"]["dim_agreement_line"], {"read": 4, "loaded": 2, "skipped": 2})
        self.assertEqual(summary["framework_agreement_lines"]["skipped"], 1)
        self.assertEqual(list(FrameworkAgreementLine.objects.values_list("agreement_line_id", flat=True)), ["PA-VE2601236-1"])

    def test_duplicate_lines_are_skipped(self):
        tables = framework_agreement_tables(
            dim_agreement_line=[
                agreement_line_row(),
                # Same id again from Fabric: kept once, the pull does not fail
                agreement_line_row(price_per_unit="9.99"),
            ],
        )
        summary = pull_framework_agreements(DictFabricHelper(tables))

        self.assertEqual(summary["framework_agreement_lines"], {"built": 1, "skipped": 0, "duplicates": 1})
        self.assertEqual(FrameworkAgreementLine.objects.get().unit_price, Decimal("5.50"))

    def test_duplicate_agreements_keep_the_first(self):
        tables = framework_agreement_tables(
            fct_agreement=[
                fct_agreement_row(),
                # Same agreement_id again from Fabric, with another coverage
                fct_agreement_row(classification="Global Items"),
            ],
        )
        pull_framework_agreements(DictFabricHelper(tables))

        self.assertEqual(FrameworkAgreementLine.objects.get().coverage, "Local")

    def test_pull_replaces_previous_lines(self):
        pull_framework_agreements(DictFabricHelper(framework_agreement_tables()))
        tables = framework_agreement_tables(
            dim_agreement_line=[agreement_line_row(agreement_line_id="PA-VE2601236-2")],
        )
        pull_framework_agreements(DictFabricHelper(tables))

        self.assertEqual(list(FrameworkAgreementLine.objects.values_list("agreement_line_id", flat=True)), ["PA-VE2601236-2"])
        # Replacing rows must not write a deletion log per row
        self.assertFalse(ReversionDifferenceLog.objects.filter(action="Deleted").exists())

    def test_failed_pull_keeps_previous_lines(self):
        pull_framework_agreements(DictFabricHelper(framework_agreement_tables()))

        with self.assertRaises(FrameworkAgreementPullError):
            pull_framework_agreements(DictFabricHelper(framework_agreement_tables(fct_agreement=[])))

        self.assertEqual(list(FrameworkAgreementLine.objects.values_list("agreement_line_id", flat=True)), ["PA-VE2601236-1"])
        # Stage is kept for debugging
        self.assertFalse(FctAgreementStage.objects.exists())
        self.assertTrue(DimAgreementLineStage.objects.exists())

        # The next good pull clears it
        pull_framework_agreements(DictFabricHelper(framework_agreement_tables()))
        for table in FRAMEWORK_AGREEMENT_TABLES:
            self.assertFalse(table.model.objects.exists(), table.name)

    def test_error_during_copy_keeps_previous_lines(self):
        pull_framework_agreements(DictFabricHelper(framework_agreement_tables()))
        tables = framework_agreement_tables(
            dim_agreement_line=[
                agreement_line_row(agreement_line_id="PA-VE2601236-2"),
                agreement_line_row(agreement_line_id="PA-VE2601236-3"),
            ],
        )

        # Fail on the second new line: the live table is already cleared at that point
        with mock.patch(
            "spark.framework_agreement.get_item_categories",
            side_effect=[("Transport", "Ambulance"), RuntimeError("copy failed")],
        ):
            with self.assertRaises(RuntimeError):
                pull_framework_agreements(DictFabricHelper(tables))

        # The clear and the copy are rolled back together: the old line is still there
        self.assertEqual(list(FrameworkAgreementLine.objects.values_list("agreement_line_id", flat=True)), ["PA-VE2601236-1"])
        # Stage is kept for debugging
        self.assertEqual(DimAgreementLineStage.objects.count(), 2)


class CsvFabricHelperTest(TestCase):
    def test_read_table(self):
        with tempfile.TemporaryDirectory() as directory:
            with open(os.path.join(directory, "dim_vendor.csv"), "w", encoding="utf-8") as fp:
                fp.write("code,name,extra\nV-0001,Vendor One,ignored\n")
            helper = CsvFabricHelper(directory)

            self.assertEqual(list(helper.read_table("dim_vendor", ["code", "name"])), [{"code": "V-0001", "name": "Vendor One"}])
            with self.assertRaises(FabricReadError):
                list(helper.read_table("dim_vendor", ["code", "missing"]))
            with self.assertRaises(FabricReadError):
                list(helper.read_table("not_a_table", ["code"]))


class FrameworkAgreementApiTest(APITestCase):
    URL = "/api/v2/spark/framework-agreement/"

    def setUp(self):
        super().setUp()
        today = timezone.localdate()
        synced_at = timezone.now()
        common = dict(owner="IFRC", synced_at=synced_at, status="Effective", workflow_status="Approved")
        FrameworkAgreementLine.objects.bulk_create(
            [
                FrameworkAgreementLine(
                    agreement_id="PA-LIVE",
                    agreement_line_id="PA-LIVE-1",
                    coverage="Local",
                    region_countries_covered="Venezuela",
                    item_category="Food",
                    start_date=today - datetime.timedelta(days=10),
                    end_date=today + datetime.timedelta(days=10),
                    **common,
                ),
                FrameworkAgreementLine(
                    agreement_id="PA-NO-END",
                    agreement_line_id="PA-NO-END-1",
                    coverage="Global",
                    region_countries_covered="Global",
                    item_category="Services",
                    start_date=today,
                    end_date=None,
                    **common,
                ),
                FrameworkAgreementLine(
                    agreement_id="PA-EXPIRED",
                    agreement_line_id="PA-EXPIRED-1",
                    coverage="Local",
                    region_countries_covered="Spain",
                    item_category="Shelter",
                    start_date=today - datetime.timedelta(days=100),
                    end_date=today - datetime.timedelta(days=1),
                    **common,
                ),
                FrameworkAgreementLine(
                    agreement_id="PA-FUTURE",
                    agreement_line_id="PA-FUTURE-1",
                    coverage="Local",
                    region_countries_covered="Spain",
                    item_category="Shelter",
                    start_date=today + datetime.timedelta(days=1),
                    end_date=None,
                    **common,
                ),
                FrameworkAgreementLine(
                    agreement_id="PA-NOT-APPROVED",
                    agreement_line_id="PA-NOT-APPROVED-1",
                    coverage="Local",
                    region_countries_covered="Spain",
                    item_category="Shelter",
                    start_date=today,
                    end_date=None,
                    **{**common, "workflow_status": "Draft"},
                ),
            ]
        )

    def test_requires_login(self):
        response = self.client.get(self.URL)
        self.assertIn(response.status_code, (401, 403))

    def test_list_returns_live_agreements_only(self):
        self.authenticate()
        response = self.client.get(self.URL)
        self.assert_200(response)
        results = response.json()["results"]
        self.assertEqual({row["agreement_id"] for row in results}, {"PA-LIVE", "PA-NO-END"})
        no_end = next(row for row in results if row["agreement_id"] == "PA-NO-END")
        self.assertEqual(no_end["expiration_period"], ExpirationPeriod.MONTHS_24_PLUS)

    def test_list_filters(self):
        self.authenticate()
        response = self.client.get(self.URL, {"coverage": "Local"})
        self.assert_200(response)
        self.assertEqual([row["agreement_id"] for row in response.json()["results"]], ["PA-LIVE"])

        response = self.client.get(self.URL, {"item_category": "Services,Shelter"})
        self.assert_200(response)
        self.assertEqual([row["agreement_id"] for row in response.json()["results"]], ["PA-NO-END"])

    def test_filter_options(self):
        self.authenticate()
        response = self.client.get(self.URL + "filter-options/")
        self.assert_200(response)
        data = response.json()
        self.assertEqual(data["coverage"], ["Global", "Local"])
        self.assertEqual(data["item_category"], ["Food", "Services"])
        self.assertIsNotNone(data["last_updated"])
