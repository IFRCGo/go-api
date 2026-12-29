import datetime
import os
import tempfile
import typing
from decimal import Decimal
from unittest import mock

from django.contrib.auth.models import Permission
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from api.factories.country import CountryFactory
from api.factories.region import RegionFactory
from api.models import CountryType, RegionName, ReversionDifferenceLog
from deployments.factories.user import UserFactory
from main.test_case import APITestCase
from spark.common.rules import CountryInfo, get_countries_by_iso2, get_item_categories
from spark.fabric.common_tables import COMMON_STAGE_TABLES
from spark.fabric.framework_agreement.pipeline import FrameworkAgreementPipeline
from spark.fabric.framework_agreement.rules import (
    ExpirationPeriod,
    get_business_unit_iso2,
    get_coverage,
    get_coverage_info,
    get_expiration_period,
    get_goods_service,
)
from spark.fabric.framework_agreement.tables import FRAMEWORK_AGREEMENT_STAGE_TABLES
from spark.fabric.helpers import (
    BaseFabricHelper,
    CsvFabricHelper,
    FabricReadError,
    FabricRow,
    get_fabric_helper,
)
from spark.fabric.pipeline import FabricPipeline, PipelineError
from spark.fabric.run import SparkFabricPullError, pull_from_fabric
from spark.models import DimAgreementLineStage, DimProductStage, FrameworkAgreementLine

ALL_TABLES = COMMON_STAGE_TABLES + FRAMEWORK_AGREEMENT_STAGE_TABLES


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
        "dim_product": [{"id": "P-AMBULANCE", "name": "Ambulance 4x4", "type": "Item", "product_category": "TTRAAMBU"}],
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
        self.assertIsNone(get_coverage_info(None, hungary).region_countries_covered)
        # Business unit country not in GO
        self.assertIsNone(get_coverage_info("Local", None).region_countries_covered)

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

    def test_region_names_follow_power_bi(self):
        mena = RegionFactory.create(name=RegionName.MENA, label="MENA")
        CountryFactory.create(name="Lebanon", iso="LB", iso3="LBN", region=mena)
        self.assertEqual(get_countries_by_iso2()["LB"].region_name, "Middle East and North Africa")

    def test_goods_service(self):
        # Item lines: product type, other types as they are
        self.assertEqual(get_goods_service("P-1", "Item", "Global Services"), "Goods")
        self.assertEqual(get_goods_service("P-1", "Service", "Global Items"), "Services")
        self.assertEqual(get_goods_service("P-1", "Kit", "Global Items"), "Kit")
        self.assertIsNone(get_goods_service("P-1", None, "Global Items"))
        # No item: PA Type
        self.assertEqual(get_goods_service(None, None, "Local Items"), "Goods")
        self.assertEqual(get_goods_service("", None, "Regional Services"), "Services")
        self.assertIsNone(get_goods_service(None, None, "Local"))
        self.assertIsNone(get_goods_service(None, None, None))

    def test_expiration_period(self):
        today = datetime.date(2026, 11, 23)
        for end_date, expected in [
            (None, ExpirationPeriod.MONTHS_24_PLUS),
            (datetime.date(2026, 10, 31), ExpirationPeriod.EXPIRED),
            # Whole months only: earlier this month is still 0 months
            (datetime.date(2026, 11, 1), ExpirationPeriod.MONTHS_0_6),
            (datetime.date(2027, 5, 31), ExpirationPeriod.MONTHS_0_6),
            (datetime.date(2027, 6, 1), ExpirationPeriod.MONTHS_6_12),
            (datetime.date(2027, 11, 30), ExpirationPeriod.MONTHS_6_12),
            (datetime.date(2028, 11, 30), ExpirationPeriod.MONTHS_12_24),
            (datetime.date(2028, 12, 1), ExpirationPeriod.MONTHS_24_PLUS),
        ]:
            with self.subTest(end_date=end_date):
                self.assertEqual(get_expiration_period(end_date, today), expected)


class FrameworkAgreementPullTest(TestCase):
    def setUp(self):
        self.americas = RegionFactory.create(name=RegionName.AMERICAS, label="Americas")
        self.venezuela = CountryFactory.create(name="Venezuela", iso="VE", iso3="VEN", region=self.americas)

    def test_pull_builds_lines(self):
        pull_from_fabric(DictFabricHelper(framework_agreement_tables()))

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
        self.assertEqual(line.supplier, "Vendor One")
        self.assertEqual(line.item_code, "P-AMBULANCE")
        self.assertEqual(line.item_name, "Ambulance 4x4")
        self.assertEqual(line.product_type, "Item")
        self.assertEqual(line.goods_service, "Goods")
        self.assertEqual(line.description, "Ambulance 4x4")
        self.assertEqual(line.start_date, datetime.date(2026, 10, 1))
        self.assertEqual(line.end_date, datetime.date(2026, 11, 30))

        for table in ALL_TABLES:
            self.assertFalse(table.model.objects.exists(), table.name)

    def test_regional_coverage_and_line_category(self):
        tables = framework_agreement_tables(
            fct_agreement=[fct_agreement_row(classification="Regional Services")],
            # No product, the line's own category is used
            dim_agreement_line=[agreement_line_row(product="", product_category="TTRA")],
        )
        pull_from_fabric(DictFabricHelper(tables))

        line = FrameworkAgreementLine.objects.get()
        self.assertEqual(line.coverage, "Regional")
        self.assertEqual(line.region_countries_covered, "Americas")
        self.assertEqual(line.region, self.americas)
        self.assertIsNone(line.country)
        self.assertEqual(line.item_category, "Transport")
        self.assertEqual(line.item_sub_category, "Transports")
        # No item: Goods / Service from the classification, description from the category
        self.assertIsNone(line.item_code)
        self.assertEqual(line.goods_service, "Services")
        self.assertEqual(line.description, "Transports")

    def test_unknown_business_unit_is_logged(self):
        tables = framework_agreement_tables(fct_agreement=[fct_agreement_row(managing_business_unit_organizational_unit="XX9")])
        with self.assertLogs("spark.fabric.framework_agreement.pipeline", level="WARNING") as logs:
            pull_from_fabric(DictFabricHelper(tables))

        line = FrameworkAgreementLine.objects.get()
        self.assertEqual(line.coverage, "Local")
        self.assertIsNone(line.country)
        self.assertIn("Local agreements with no GO country or region for business units: XX9", logs.output[0])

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
        with (
            self.assertLogs("spark.fabric.pull", level="INFO") as logs,
            mock.patch("spark.fabric.pull.sentry_sdk.new_scope") as new_scope,
        ):
            pull_from_fabric(DictFabricHelper(tables))

        errors = [line for line in logs.output if line.startswith("ERROR")]
        # One error per bad column, grouped into one Sentry issue by fingerprint
        self.assertEqual(len(errors), 2)
        self.assertIn("row 2 in dim_agreement_line: agreement_line_id: missing", errors[0])
        # Error code only, not the raw value
        self.assertIn("row 3 in dim_agreement_line: price_per_unit: invalid", errors[1])
        self.assertNotIn("abc", errors[1])
        self.assertIn("INFO:spark.fabric.pull:Loaded dim_agreement_line into stage: read=4 loaded=2 skipped=2", logs.output)
        scope = new_scope.return_value.__enter__.return_value
        scope.set_tag.assert_called_with("spark_fabric_table", "dim_agreement_line")
        self.assertEqual(scope.fingerprint, ["spark-fabric-invalid-row"])
        self.assertEqual(list(FrameworkAgreementLine.objects.values_list("agreement_line_id", flat=True)), ["PA-VE2601236-1"])

    def test_out_of_range_values_are_skipped_and_errors_capped(self):
        bad_lines = [
            # More integer digits than DecimalField(38, 18) allows
            agreement_line_row(agreement_line_id=f"PA-BIG-{i}", price_per_unit="1e25")
            for i in range(12)
        ]
        tables = framework_agreement_tables(dim_agreement_line=[agreement_line_row(), *bad_lines])
        with self.assertLogs("spark.fabric.pull", level="INFO") as logs:
            pull_from_fabric(DictFabricHelper(tables))

        self.assertIn("INFO:spark.fabric.pull:Loaded dim_agreement_line into stage: read=13 loaded=1 skipped=12", logs.output)
        errors = [line for line in logs.output if line.startswith("ERROR")]
        # First 10 errors, then one summary
        self.assertEqual(len(errors), 11)
        self.assertIn("Skipped 12 invalid rows in dim_agreement_line (12 errors, first 10 logged)", errors[-1])

    def test_nul_characters_are_stripped(self):
        tables = framework_agreement_tables(
            dim_product=[{"id": "P-AMBULANCE", "name": "Ambulance\x00 4x4", "type": "Item", "product_category": "TTRAAMBU"}],
        )
        pull_from_fabric(DictFabricHelper(tables))
        self.assertEqual(FrameworkAgreementLine.objects.get().item_name, "Ambulance 4x4")

    def test_duplicate_lines_are_skipped(self):
        tables = framework_agreement_tables(
            dim_agreement_line=[
                agreement_line_row(),
                # Same id again from Fabric: kept once, the pull does not fail
                agreement_line_row(price_per_unit="9.99"),
            ],
        )
        pull_from_fabric(DictFabricHelper(tables))

        self.assertEqual(FrameworkAgreementLine.objects.get().unit_price, Decimal("5.50"))

    def test_duplicate_agreements_keep_the_first(self):
        tables = framework_agreement_tables(
            fct_agreement=[
                fct_agreement_row(),
                # Same agreement_id again from Fabric, with another coverage
                fct_agreement_row(classification="Global Items"),
            ],
        )
        pull_from_fabric(DictFabricHelper(tables))

        self.assertEqual(FrameworkAgreementLine.objects.get().coverage, "Local")

    def test_pull_replaces_previous_lines(self):
        pull_from_fabric(DictFabricHelper(framework_agreement_tables()))
        tables = framework_agreement_tables(
            dim_agreement_line=[agreement_line_row(agreement_line_id="PA-VE2601236-2")],
        )
        pull_from_fabric(DictFabricHelper(tables))

        self.assertEqual(list(FrameworkAgreementLine.objects.values_list("agreement_line_id", flat=True)), ["PA-VE2601236-2"])
        # Replacing rows must not write a deletion log per row
        self.assertFalse(ReversionDifferenceLog.objects.filter(action="Deleted").exists())

    def test_failed_pull_keeps_previous_lines(self):
        pull_from_fabric(DictFabricHelper(framework_agreement_tables()))

        with self.assertRaises(SparkFabricPullError):
            pull_from_fabric(DictFabricHelper(framework_agreement_tables(fct_agreement=[])))

        self.assertEqual(list(FrameworkAgreementLine.objects.values_list("agreement_line_id", flat=True)), ["PA-VE2601236-1"])
        # Stage is kept for debugging
        self.assertTrue(DimProductStage.objects.exists())

        # The next good pull clears it
        pull_from_fabric(DictFabricHelper(framework_agreement_tables()))
        for table in ALL_TABLES:
            self.assertFalse(table.model.objects.exists(), table.name)

    def test_no_buildable_lines_keeps_previous_lines(self):
        pull_from_fabric(DictFabricHelper(framework_agreement_tables()))

        # Lines point to an agreement that is not in fct_agreement: nothing to build
        tables = framework_agreement_tables(dim_agreement_line=[agreement_line_row(agreement_id="PA-OTHER")])
        with self.assertRaises(SparkFabricPullError):
            pull_from_fabric(DictFabricHelper(tables))

        self.assertEqual(list(FrameworkAgreementLine.objects.values_list("agreement_line_id", flat=True)), ["PA-VE2601236-1"])

    def test_failed_pipeline_does_not_stop_the_others(self):
        class BrokenPipeline(FabricPipeline[FrameworkAgreementLine]):
            name = "broken"
            stage_tables = []
            required_stage_tables = []
            live_model = FrameworkAgreementLine

            def transform(self, synced_at):
                raise RuntimeError("transform failed")

        with self.assertLogs("spark.fabric.run", level="WARNING") as logs:
            with self.assertRaises(SparkFabricPullError):
                pull_from_fabric(
                    DictFabricHelper(framework_agreement_tables()),
                    pipelines=[BrokenPipeline, FrameworkAgreementPipeline],
                )

        self.assertIn("SPARK broken pipeline failed", logs.output[0])
        # The other pipeline still loaded its lines; stage is kept for debugging
        self.assertEqual(list(FrameworkAgreementLine.objects.values_list("agreement_line_id", flat=True)), ["PA-VE2601236-1"])
        self.assertTrue(DimProductStage.objects.exists())

    def test_pipeline_without_setup_fails_on_import(self):
        with self.assertRaises(NotImplementedError):

            class IncompletePipeline(FabricPipeline[FrameworkAgreementLine]):
                name = "incomplete"

                def transform(self, synced_at):
                    return iter(())

    def test_load_with_no_rows_keeps_previous_lines(self):
        pull_from_fabric(DictFabricHelper(framework_agreement_tables()))
        with self.assertRaises(PipelineError):
            FrameworkAgreementPipeline().load(iter(()))
        self.assertEqual(FrameworkAgreementLine.objects.count(), 1)

    def test_common_load_failure_stops_before_any_build(self):
        pull_from_fabric(DictFabricHelper(framework_agreement_tables()))

        class MissingProductHelper(DictFabricHelper):
            def read_table(self, table, columns):
                if table == "dim_product":
                    raise FabricReadError("dim_product not found")
                return super().read_table(table, columns)

        tables = framework_agreement_tables(dim_agreement_line=[agreement_line_row(agreement_line_id="PA-NEW-1")])
        with self.assertRaises(FabricReadError):
            pull_from_fabric(MissingProductHelper(tables))

        self.assertEqual(list(FrameworkAgreementLine.objects.values_list("agreement_line_id", flat=True)), ["PA-VE2601236-1"])

    def test_error_during_copy_keeps_previous_lines(self):
        pull_from_fabric(DictFabricHelper(framework_agreement_tables()))
        tables = framework_agreement_tables(
            dim_agreement_line=[
                agreement_line_row(agreement_line_id="PA-VE2601236-2"),
                agreement_line_row(agreement_line_id="PA-VE2601236-3"),
            ],
        )

        # Fail on the second new line: the live table is already cleared at that point
        with mock.patch(
            "spark.fabric.framework_agreement.pipeline.get_item_categories",
            side_effect=[("Transport", "Ambulance"), RuntimeError("copy failed")],
        ):
            with self.assertRaises(SparkFabricPullError):
                pull_from_fabric(DictFabricHelper(tables))

        # The clear and the copy are rolled back together: the old line is still there
        self.assertEqual(list(FrameworkAgreementLine.objects.values_list("agreement_line_id", flat=True)), ["PA-VE2601236-1"])
        # Stage is kept for debugging
        self.assertEqual(DimAgreementLineStage.objects.count(), 2)


class FrameworkAgreementAdminTest(TestCase):
    def test_supplier_and_price_for_ifrc_staff_only(self):
        line = FrameworkAgreementLine.objects.create(
            agreement_id="PA-1",
            agreement_line_id="PA-1-1",
            owner="IFRC",
            supplier="ACME Supplies",
            unit_price=Decimal("1.5"),
            synced_at=timezone.now(),
        )
        view_permission = Permission.objects.get(codename="view_frameworkagreementline")
        ns_staff = UserFactory.create(username="ns-staff@example.org", email="ns-staff@example.org", is_staff=True)
        ns_staff.user_permissions.add(view_permission)
        ifrc_staff = UserFactory.create(username="staff@ifrc.org", email="staff@ifrc.org", is_staff=True)
        ifrc_staff.user_permissions.add(view_permission)
        change_url = reverse("admin:spark_frameworkagreementline_change", args=[line.pk])
        changelist_url = reverse("admin:spark_frameworkagreementline_changelist")

        for user, sees_fields in ((ns_staff, False), (ifrc_staff, True)):
            with self.subTest(email=user.email):
                self.client.force_login(user)
                response = self.client.get(change_url)
                self.assertEqual(response.status_code, 200)
                self.assertEqual("ACME Supplies" in response.content.decode(), sees_fields)
                # Admin search must not find rows by supplier either
                response = self.client.get(changelist_url, {"q": "ACME"})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.context["cl"].result_count, 1 if sees_fields else 0)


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


class GetFabricHelperTest(TestCase):
    @override_settings(GO_ENVIRONMENT="production")
    def test_no_csv_reader_outside_development(self):
        with self.assertRaises(FabricReadError):
            get_fabric_helper()

    @override_settings(GO_ENVIRONMENT="development")
    def test_csv_reader_in_development(self):
        self.assertIsInstance(get_fabric_helper(), CsvFabricHelper)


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
                    goods_service="Goods",
                    description="Rice",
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
                    goods_service="Services",
                    description="Freight forwarding, sea",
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
        self.assertEqual(no_end["goods_service"], "Services")
        for field in ("supplier", "unit_price", "currency", "shipping_from_country"):
            self.assertNotIn(field, no_end)
        self.assertEqual(no_end["status"], "Effective")
        self.assertEqual(no_end["workflow_status"], "Approved")
        self.assertNotIn("contact", no_end)

    def test_supplier_and_price_for_ifrc_users_only(self):
        FrameworkAgreementLine.objects.filter(agreement_id="PA-LIVE").update(
            supplier="ACME", unit_price=Decimal("1.5"), currency="CHF", shipping_from_country="CH"
        )
        ifrc_only = {"supplier", "unit_price", "currency", "shipping_from_country"}
        ifrc_admin = UserFactory.create(username="ifrc-admin@example.org", email="ifrc-admin@example.org")
        ifrc_admin.user_permissions.add(self.ifrc_permission)
        cases = [
            (UserFactory.create(username="ns@redcross.org", email="ns@redcross.org"), False),
            # Email changed after sign-up: not verified, so it does not count
            (UserFactory.create(username="ns2@redcross.org", email="ns2@ifrc.org"), False),
            (UserFactory.create(username="ns3@ifrc.org.example.com", email="ns3@ifrc.org.example.com"), False),
            (UserFactory.create(username="Staff@IFRC.org", email="Staff@IFRC.org"), True),
            (UserFactory.create(username="admin@example.org", email="admin@example.org", is_superuser=True), True),
            (ifrc_admin, True),
        ]
        for user, sees_fields in cases:
            with self.subTest(email=user.email):
                self.authenticate(user)
                response = self.client.get(self.URL)
                self.assert_200(response)
                row = next(row for row in response.json()["results"] if row["agreement_id"] == "PA-LIVE")
                if sees_fields:
                    self.assertEqual(row["supplier"], "ACME")
                    self.assertEqual(row["currency"], "CHF")
                else:
                    self.assertFalse(ifrc_only & row.keys())
                # CSV export uses the same serializer
                response = self.client.get(self.URL, {"format": "csv"})
                self.assert_200(response)
                header = set(response.content.decode().splitlines()[0].split(","))
                self.assertEqual(bool(ifrc_only & header), sees_fields)

    def test_list_filters(self):
        self.authenticate()
        response = self.client.get(self.URL, {"coverage": "Local"})
        self.assert_200(response)
        self.assertEqual([row["agreement_id"] for row in response.json()["results"]], ["PA-LIVE"])

        response = self.client.get(self.URL, {"item_category": ["Services", "Shelter"]})
        self.assert_200(response)
        self.assertEqual([row["agreement_id"] for row in response.json()["results"]], ["PA-NO-END"])

        response = self.client.get(self.URL, {"coverage": "Local,Global"})
        self.assert_200(response)
        self.assertEqual([row["agreement_id"] for row in response.json()["results"]], ["PA-LIVE", "PA-NO-END"])

        response = self.client.get(self.URL, {"goods_service": "Services"})
        self.assert_200(response)
        self.assertEqual([row["agreement_id"] for row in response.json()["results"]], ["PA-NO-END"])

        response = self.client.get(self.URL, {"description": ["Freight forwarding, sea"]})
        self.assert_200(response)
        self.assertEqual([row["agreement_id"] for row in response.json()["results"]], ["PA-NO-END"])

    def test_country_and_region_filters(self):
        europe = RegionFactory.create(name=RegionName.EUROPE, label="Europe")
        africa = RegionFactory.create(name=RegionName.AFRICA, label="Africa")
        hungary = CountryFactory.create(name="Hungary", iso="HU", iso3="HUN", region=europe)
        kenya = CountryFactory.create(name="Kenya", iso="KE", iso3="KEN", region=africa)
        today = timezone.localdate()
        common = dict(owner="IFRC", synced_at=timezone.now(), status="Effective", workflow_status="Approved", start_date=today)
        FrameworkAgreementLine.objects.all().delete()
        FrameworkAgreementLine.objects.bulk_create(
            [
                FrameworkAgreementLine(
                    agreement_id="LOCAL-HU", agreement_line_id="1", coverage="Local", country=hungary, **common
                ),
                FrameworkAgreementLine(agreement_id="LOCAL-KE", agreement_line_id="2", coverage="Local", country=kenya, **common),
                FrameworkAgreementLine(
                    agreement_id="REGIONAL-EU", agreement_line_id="3", coverage="Regional", region=europe, **common
                ),
                FrameworkAgreementLine(
                    agreement_id="REGIONAL-AF", agreement_line_id="4", coverage="Regional", region=africa, **common
                ),
                FrameworkAgreementLine(agreement_id="GLOBAL", agreement_line_id="5", coverage="Global", **common),
            ]
        )
        self.authenticate()

        # Every agreement usable in the country: its local ones, its region's ones and global ones
        response = self.client.get(self.URL, {"country": hungary.pk})
        self.assert_200(response)
        self.assertEqual({row["agreement_id"] for row in response.json()["results"]}, {"LOCAL-HU", "REGIONAL-EU", "GLOBAL"})

        response = self.client.get(self.URL, {"country": hungary.pk, "coverage": "Local"})
        self.assert_200(response)
        self.assertEqual({row["agreement_id"] for row in response.json()["results"]}, {"LOCAL-HU"})

        response = self.client.get(self.URL, {"country": [hungary.pk, kenya.pk]})
        self.assert_200(response)
        self.assertEqual(
            {row["agreement_id"] for row in response.json()["results"]},
            {"LOCAL-HU", "LOCAL-KE", "REGIONAL-EU", "REGIONAL-AF", "GLOBAL"},
        )

        # Region: regional agreements of the region only, as in Power BI
        response = self.client.get(self.URL, {"region": europe.pk})
        self.assert_200(response)
        self.assertEqual({row["agreement_id"] for row in response.json()["results"]}, {"REGIONAL-EU"})

        # Repeated parameters keep a value with a comma in one piece
        FrameworkAgreementLine.objects.filter(agreement_id="GLOBAL").update(
            item_category="Kits, Modules and Sets", incoterm="FCA"
        )
        response = self.client.get(self.URL, {"item_category": ["Kits, Modules and Sets"]})
        self.assert_200(response)
        self.assertEqual({row["agreement_id"] for row in response.json()["results"]}, {"GLOBAL"})

        response = self.client.get(self.URL, {"incoterm": ["FCA"]})
        self.assert_200(response)
        self.assertEqual({row["agreement_id"] for row in response.json()["results"]}, {"GLOBAL"})
        self.assertEqual(self.client.get(self.URL + "filter-options/").json()["incoterm"], ["FCA"])

    def test_item_category_values_with_commas(self):
        today = timezone.localdate()
        common = dict(owner="IFRC", synced_at=timezone.now(), status="Effective", workflow_status="Approved", start_date=today)
        FrameworkAgreementLine.objects.all().delete()
        FrameworkAgreementLine.objects.bulk_create(
            [
                FrameworkAgreementLine(
                    agreement_id="KITS", agreement_line_id="1", item_category="Kits, Modules and Sets", **common
                ),
                FrameworkAgreementLine(agreement_id="TEST-COMMA", agreement_line_id="2", item_category="test, test", **common),
                FrameworkAgreementLine(agreement_id="TEST", agreement_line_id="3", item_category="test", **common),
                FrameworkAgreementLine(agreement_id="OTHER", agreement_line_id="4", item_category="Transport", **common),
            ]
        )
        self.authenticate()

        # Repeated parameters: commas inside a value do not split it
        response = self.client.get(self.URL, {"item_category": ["Kits, Modules and Sets", "test, test", "test"]})
        self.assert_200(response)
        self.assertEqual({row["agreement_id"] for row in response.json()["results"]}, {"KITS", "TEST-COMMA", "TEST"})

        response = self.client.get(self.URL, {"item_category": ["does-not-exist"]})
        self.assert_http_code(response, 400)

    def test_aggregated(self):
        europe = RegionFactory.create(name=RegionName.EUROPE, label="Europe")
        country = dict(region=europe, record_type=CountryType.COUNTRY, independent=True, is_deprecated=False)
        hungary = CountryFactory.create(name="Hungary", iso="HU", iso3="HUN", **country)
        CountryFactory.create(name="Austria", iso="AT", iso3="AUT", **country)
        CountryFactory.create(name="Old", iso="XO", iso3="XOO", **{**country, "is_deprecated": True})
        FrameworkAgreementLine.objects.filter(agreement_id="PA-LIVE").update(country=hungary)
        FrameworkAgreementLine.objects.create(
            agreement_id="PA-REGIONAL",
            agreement_line_id="PA-REGIONAL-1",
            coverage="Regional",
            region=europe,
            owner="IFRC",
            status="Effective",
            workflow_status="Approved",
            start_date=timezone.localdate(),
            synced_at=timezone.now(),
        )
        # Second line of the same agreement: counted once
        line = FrameworkAgreementLine.objects.get(agreement_id="PA-LIVE")
        line.pk = None
        line.agreement_line_id = "PA-LIVE-2"
        line.item_category = "Shelter"
        line.save()
        self.authenticate()

        response = self.client.get(self.URL + "aggregated/")
        self.assert_200(response)
        # Expired, future and not approved agreements are left out.
        # Countries: Hungary (local) and every active country of Europe (regional), counted once
        self.assertEqual(response.json(), {"framework_agreements": 3, "countries_covered": 2, "item_categories_covered": 3})

        response = self.client.get(self.URL + "aggregated/", {"coverage": "Global"})
        self.assertEqual(response.json(), {"framework_agreements": 1, "countries_covered": 0, "item_categories_covered": 1})

    def test_filter_options(self):
        self.authenticate()
        response = self.client.get(self.URL + "filter-options/")
        self.assert_200(response)
        data = response.json()
        self.assertEqual(data["coverage"], ["Global", "Local"])
        self.assertEqual(data["goods_service"], ["Goods", "Services"])
        self.assertEqual(data["item_category"], ["Food", "Services"])
        self.assertEqual(data["description"], ["Freight forwarding, sea", "Rice"])
        self.assertNotIn("last_updated", data)
