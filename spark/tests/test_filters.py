import datetime

from django.utils import timezone

from api.factories.country import CountryFactory
from api.factories.region import RegionFactory
from api.models import RegionName
from main.test_case import APITestCase
from spark.models import FrameworkAgreementLine


class FrameworkAgreementFilterTest(APITestCase):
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
                    item_category_code="F",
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
                    item_category_code="S",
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

    def test_list_filters(self):
        self.authenticate()
        response = self.client.get(self.URL, {"coverage": "Local"})
        self.assert_200(response)
        self.assertEqual([row["agreement_id"] for row in response.json()["results"]], ["PA-LIVE"])

        response = self.client.get(self.URL, {"item_category_code__in": "S,H"})
        self.assert_200(response)
        self.assertEqual([row["agreement_id"] for row in response.json()["results"]], ["PA-NO-END"])

        response = self.client.get(self.URL, {"coverage": "Local,Global"})
        self.assert_200(response)
        self.assertEqual([row["agreement_id"] for row in response.json()["results"]], ["PA-LIVE", "PA-NO-END"])

        response = self.client.get(self.URL, {"goods_service": "Services"})
        self.assert_200(response)
        self.assertEqual([row["agreement_id"] for row in response.json()["results"]], ["PA-NO-END"])
        # One value only
        self.assert_http_code(self.client.get(self.URL, {"goods_service": "Goods,Services"}), 400)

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

        response = self.client.get(self.URL, {"country": f"{hungary.pk},{kenya.pk}"})
        self.assert_200(response)
        self.assertEqual(
            {row["agreement_id"] for row in response.json()["results"]},
            {"LOCAL-HU", "LOCAL-KE", "REGIONAL-EU", "REGIONAL-AF", "GLOBAL"},
        )

        # Region: regional agreements of the region only, as in Power BI
        response = self.client.get(self.URL, {"region": europe.pk})
        self.assert_200(response)
        self.assertEqual({row["agreement_id"] for row in response.json()["results"]}, {"REGIONAL-EU"})

        FrameworkAgreementLine.objects.filter(agreement_id="GLOBAL").update(
            item_category="Kits, Modules and Sets", item_category_code="K", incoterm="FCA"
        )
        # Filter by code: the name has a comma
        response = self.client.get(self.URL, {"item_category_code": "K"})
        self.assert_200(response)
        self.assertEqual({row["agreement_id"] for row in response.json()["results"]}, {"GLOBAL"})

        response = self.client.get(self.URL, {"incoterm": "FCA"})
        self.assert_200(response)
        self.assertEqual({row["agreement_id"] for row in response.json()["results"]}, {"GLOBAL"})
        self.assertEqual(self.client.get(self.URL + "filter-options/").json()["incoterm"], ["FCA"])

    def test_text_filters_are_comma_separated(self):
        today = timezone.localdate()
        common = dict(owner="IFRC", synced_at=timezone.now(), status="Effective", workflow_status="Approved", start_date=today)
        FrameworkAgreementLine.objects.all().delete()
        FrameworkAgreementLine.objects.bulk_create(
            [
                FrameworkAgreementLine(
                    agreement_id="FOOD", agreement_line_id="1", item_category_code="F", incoterm="FCA", **common
                ),
                FrameworkAgreementLine(agreement_id="SHELTER", agreement_line_id="2", item_category_code="H", **common),
                FrameworkAgreementLine(agreement_id="OTHER", agreement_line_id="3", item_category_code="T", **common),
            ]
        )
        self.authenticate()

        response = self.client.get(self.URL, {"item_category_code__in": "F,H"})
        self.assert_200(response)
        self.assertEqual({row["agreement_id"] for row in response.json()["results"]}, {"FOOD", "SHELTER"})

        response = self.client.get(self.URL, {"incoterm": "FCA"})
        self.assertEqual({row["agreement_id"] for row in response.json()["results"]}, {"FOOD"})

        response = self.client.get(self.URL, {"item_category_code": "does-not-exist"})
        self.assert_200(response)
        self.assertEqual(response.json()["results"], [])

    def test_filter_options(self):
        self.authenticate()
        response = self.client.get(self.URL + "filter-options/")
        self.assert_200(response)
        data = response.json()
        self.assertEqual(data["coverage"], ["Global", "Local"])
        self.assertEqual(data["goods_service"], ["Goods", "Services"])
        self.assertEqual(data["item_category"], [{"code": "F", "name": "Food"}, {"code": "S", "name": "Services"}])
        for field in ("description", "last_updated", "region_countries_covered"):
            self.assertNotIn(field, data)
