import os
import tempfile
from datetime import datetime
from unittest import mock

from django.conf import settings
from django.contrib.auth.models import Group, Permission
from django.core import management
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.utils.translation import get_language as django_get_language

from api.factories.country import CountryFactory
from api.factories.disaster_type import DisasterTypeFactory
from api.factories.district import DistrictFactory
from api.factories.region import RegionFactory
from api.models import Export, RegionName
from deployments.factories.user import UserFactory
from eap.factories import (
    EAPFileFactory,
    EAPRegistrationFactory,
    EmailRecipientFactory,
    EnablingApproachFactory,
    FullEAPFactory,
    KeyActorFactory,
    OperationActivityFactory,
    PlannedOperationFactory,
    SimplifiedEAPFactory,
)
from eap.models import (
    Admin1,
    DaysTimeFrameChoices,
    EAPAction,
    EAPFile,
    EAPRegistration,
    EAPStatus,
    EAPType,
    EmailRecipient,
    EnablingApproach,
    MonthsTimeFrameChoices,
    PlannedOperation,
    PotentialRisk,
    SimplifiedEAP,
    TimeFrame,
    YearsTimeFrameChoices,
)
from eap.permissions import has_submit_permission
from main.test_case import APITestCase


class EAPFileTestCase(APITestCase):
    def setUp(self):
        super().setUp()

        path = os.path.join(settings.TEST_DIR, "documents")
        self.file = os.path.join(path, "go.png")

    def test_upload_file(self):
        file_count = EAPFile.objects.count()
        url = "/api/v2/eap-file/"
        data = {
            "file": open(self.file, "rb"),
        }
        self.authenticate()
        response = self.client.post(url, data, format="multipart")
        self.assert_201(response)
        self.assertEqual(EAPFile.objects.count(), file_count + 1)

    def test_upload_multiple_file(self):
        file_count = EAPFile.objects.count()
        url = "/api/v2/eap-file/multiple/"
        data = {"file": [open(self.file, "rb")]}

        self.authenticate()
        response = self.client.post(url, data, format="multipart")
        self.assert_201(response)
        self.assertEqual(EAPFile.objects.count(), file_count + 1)

    def test_upload_invalid_files(self):
        file_count = EAPFile.objects.count()
        url = "/api/v2/eap-file/multiple/"
        data = {
            "file": [
                open(self.file, "rb"),
                open(self.file, "rb"),
                open(self.file, "rb"),
                "test_string",
            ]
        }

        self.authenticate()
        response = self.client.post(url, data, format="multipart")
        self.assert_400(response)
        # no new files to be created
        self.assertEqual(EAPFile.objects.count(), file_count)


class EAPRegistrationTestCase(APITestCase):
    def setUp(self):
        super().setUp()
        self.country = CountryFactory.create(name="country1", iso3="EAP", iso="EA")
        self.national_society = CountryFactory.create(
            name="national_society1",
            iso3="NSC",
            iso="NS",
        )
        self.disaster_type = DisasterTypeFactory.create(name="disaster1")
        self.partner1 = CountryFactory.create(name="partner1", iso3="ZZZ", iso="P1")
        self.partner2 = CountryFactory.create(name="partner2", iso3="AAA", iso="P2")

        # Create permissions
        management.call_command("make_permissions")

        # Create Country Admin User and assign permission
        self.country_admin = UserFactory.create()
        country_admin_permission = Permission.objects.filter(codename="country_admin_%s" % self.national_society.id).first()
        country_group = Group.objects.filter(name="%s Admins" % self.national_society.name).first()

        self.country_admin.user_permissions.add(country_admin_permission)
        self.country_admin.groups.add(country_group)

    def test_list_eap_registration(self):
        EAPRegistrationFactory.create_batch(
            5,
            country=self.country,
            national_society=self.national_society,
            disaster_type=self.disaster_type,
            disaster_sub_type="disaster sub type",
            created_by=self.country_admin,
            modified_by=self.country_admin,
        )
        url = "/api/v2/eap-registration/"
        self.authenticate(self.country_admin)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data["results"]), 5)

    @mock.patch("eap.tasks.send_new_eap_registration_email")
    def test_create_eap_registration(self, send_new_eap_registration_email):
        url = "/api/v2/eap-registration/"
        data = {
            "eap_type": EAPType.FULL_EAP,
            "country": self.country.id,
            "national_society": self.national_society.id,
            "disaster_type": self.disaster_type.id,
            "disaster_sub_type": "disaster sub type",
            "expected_submission_time": "2024-12-31",
            "partners": [self.partner1.id, self.partner2.id],
            "include_rcrc_climate_center": True,
            "national_society_contact_name": "National society contact name",
            "national_society_contact_title": "National society contact title",
            "national_society_contact_email": "test@example.com",
            # NOTE: appeal_code is read-only via API, only fillable through the admin panel.
            "appeal_code": "MDR00001",
        }

        self.authenticate(self.country_admin)
        response = self.client.post(url, data, format="json")

        self.assertEqual(response.status_code, 201)
        # appeal_code cannot be set through the API
        self.assertIsNone(response.data["appeal_code"])
        # Check created_by
        self.assertIsNotNone(response.data["created_by_details"])
        self.assertEqual(
            response.data["created_by_details"]["id"],
            self.country_admin.id,
        )
        self.assertTrue(response.data["include_rcrc_climate_center"])
        self.assertEqual(
            {
                response.data["eap_type"],
                response.data["status"],
                response.data["country"],
                response.data["disaster_type_details"]["id"],
                response.data["disaster_sub_type"],
            },
            {
                EAPType.FULL_EAP,
                EAPStatus.UNDER_DEVELOPMENT,
                self.country.id,
                self.disaster_type.id,
                data["disaster_sub_type"],
            },
        )
        self.assertTrue(send_new_eap_registration_email)

    def test_retrieve_eap_registration(self):
        eap_registration = EAPRegistrationFactory.create(
            country=self.country,
            national_society=self.national_society,
            disaster_type=self.disaster_type,
            partners=[self.partner1.id, self.partner2.id],
            created_by=self.country_admin,
            modified_by=self.country_admin,
        )
        url = f"/api/v2/eap-registration/{eap_registration.id}/"

        self.authenticate(self.country_admin)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["id"], eap_registration.id)

    def test_update_eap_registration(self):
        eap_registration = EAPRegistrationFactory.create(
            country=self.country,
            eap_type=EAPType.SIMPLIFIED_EAP,
            national_society=self.national_society,
            disaster_type=self.disaster_type,
            disaster_sub_type="disaster sub type",
            partners=[self.partner1.id],
            created_by=self.country_admin,
            modified_by=self.country_admin,
        )
        url = f"/api/v2/eap-registration/{eap_registration.id}/"

        # Change Country and Partners
        country2 = CountryFactory.create(name="country2", iso3="BBB")
        partner3 = CountryFactory.create(name="partner3", iso3="CCC")

        data = {
            "country": country2.id,
            "national_society": self.national_society.id,
            "disaster_type": self.disaster_type.id,
            "disaster_sub_type": "updated disaster sub type",
            "expected_submission_time": "2025-01-15",
            "partners": [self.partner2.id, partner3.id],
        }

        # Authenticate as root user
        self.authenticate(self.root_user)
        response = self.client.patch(url, data, format="json")
        self.assertEqual(response.status_code, 200, response.data)

        # Check modified_by
        self.assertIsNotNone(response.data["modified_by_details"])
        self.assertEqual(
            response.data["modified_by_details"]["id"],
            self.root_user.id,
        )

        # Check country and partner
        self.assertEqual(response.data["country_details"]["id"], country2.id)
        self.assertEqual(len(response.data["partners_details"]), 2)
        partner_ids = [p["id"] for p in response.data["partners_details"]]
        self.assertIn(self.partner2.id, partner_ids)

        # Check cannot update EAP Registration once application is being created
        SimplifiedEAPFactory.create(
            eap_registration=eap_registration,
            created_by=self.country_admin,
            modified_by=self.country_admin,
            budget_file=EAPFileFactory._create_file(
                created_by=self.country_admin,
                modified_by=self.country_admin,
            ),
        )

        data_update = {
            "country": self.country.id,
            "national_society": self.national_society.id,
            "disaster_type": self.disaster_type.id,
            "expected_submission_time": "2025-02-01",
            "partners": [self.partner1.id],
        }
        response = self.client.patch(url, data_update, format="json")
        self.assertEqual(response.status_code, 400)

    def test_active_eaps(self):
        eap_registration_1 = EAPRegistrationFactory.create(
            country=self.country,
            national_society=self.national_society,
            disaster_type=self.disaster_type,
            partners=[self.partner1.id],
            created_by=self.country_admin,
            modified_by=self.country_admin,
            status=EAPStatus.PROJECT_AGREEMENT_SIGNED,
            eap_type=EAPType.FULL_EAP,
        )
        eap_registration_2 = EAPRegistrationFactory.create(
            country=self.country,
            national_society=self.national_society,
            disaster_type=self.disaster_type,
            partners=[self.partner2.id],
            created_by=self.country_admin,
            modified_by=self.country_admin,
            status=EAPStatus.APPROVED,
            eap_type=EAPType.SIMPLIFIED_EAP,
        )
        EAPRegistrationFactory.create(
            country=self.country,
            eap_type=None,
            national_society=self.national_society,
            disaster_type=self.disaster_type,
            partners=[self.partner1.id, self.partner2.id],
            created_by=self.country_admin,
            modified_by=self.country_admin,
            status=EAPStatus.NS_ADDRESSING_COMMENTS,
        )

        EAPRegistrationFactory.create(
            country=self.country,
            eap_type=None,
            national_society=self.national_society,
            disaster_type=self.disaster_type,
            partners=[self.partner1.id, self.partner2.id],
            created_by=self.country_admin,
            modified_by=self.country_admin,
            status=EAPStatus.UNDER_REVIEW,
        )

        full_eap_1 = FullEAPFactory.create(
            eap_registration=eap_registration_1,
            total_budget=5000,
            created_by=self.country_admin,
            modified_by=self.country_admin,
            budget_file=EAPFileFactory._create_file(
                created_by=self.country_admin,
                modified_by=self.country_admin,
            ),
        )

        full_eap_snapshot_1 = FullEAPFactory.create(
            eap_registration=eap_registration_1,
            total_budget=10_000,
            created_by=self.country_admin,
            modified_by=self.country_admin,
            budget_file=EAPFileFactory._create_file(
                created_by=self.country_admin,
                modified_by=self.country_admin,
            ),
            parent_id=full_eap_1.id,
            is_locked=True,
            version=2,
        )

        full_eap_snapshot_2 = FullEAPFactory.create(
            eap_registration=eap_registration_1,
            total_budget=12_000,
            created_by=self.country_admin,
            modified_by=self.country_admin,
            budget_file=EAPFileFactory._create_file(
                created_by=self.country_admin,
                modified_by=self.country_admin,
            ),
            parent_id=full_eap_snapshot_1.id,
            is_locked=False,
            version=3,
        )
        eap_registration_1.latest_full_eap = full_eap_snapshot_2
        eap_registration_1.save()

        simplifed_eap_1 = SimplifiedEAPFactory.create(
            eap_registration=eap_registration_1,
            created_by=self.country_admin,
            modified_by=self.country_admin,
            total_budget=5000,
            budget_file=EAPFileFactory._create_file(
                created_by=self.country_admin,
                modified_by=self.country_admin,
            ),
        )
        eap_registration_2.latest_simplified_eap = simplifed_eap_1
        eap_registration_2.save()

        simplifed_eap_snapshot_1 = SimplifiedEAPFactory.create(
            eap_registration=eap_registration_2,
            total_budget=10_000,
            created_by=self.country_admin,
            modified_by=self.country_admin,
            budget_file=EAPFileFactory._create_file(
                created_by=self.country_admin,
                modified_by=self.country_admin,
            ),
            parent_id=simplifed_eap_1.id,
            is_locked=True,
            version=2,
        )

        simplifed_eap_snapshot_2 = SimplifiedEAPFactory.create(
            eap_registration=eap_registration_2,
            total_budget=12_000,
            created_by=self.country_admin,
            modified_by=self.country_admin,
            budget_file=EAPFileFactory._create_file(
                created_by=self.country_admin,
                modified_by=self.country_admin,
            ),
            parent_id=simplifed_eap_snapshot_1.id,
            is_locked=False,
            version=3,
        )
        eap_registration_2.latest_simplified_eap = simplifed_eap_snapshot_2
        eap_registration_2.save()

        url = "/api/v2/active-eap/"
        # Public: anonymous users see only approved/agreement-signed EAPs
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(
            {r["id"] for r in response.data["results"]},
            {eap_registration_1.id, eap_registration_2.id},
        )

        self.authenticate(self.country_admin)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(len(response.data["results"]), 2, response.data["results"])

        # Check requirement_cost values
        # NOTE: it's the latest unlocked snapshot total_budget
        self.assertEqual(
            {
                response.data["results"][0]["requirement_cost"],
                response.data["results"][1]["requirement_cost"],
            },
            {
                full_eap_snapshot_2.total_budget,
                simplifed_eap_snapshot_2.total_budget,
            },
        )

    @mock.patch("eap.serializers.send_eap_share_email.delay")
    def test_share_eap(self, send_eap_share_email):
        eap_registration = EAPRegistrationFactory.create(
            country=self.country,
            eap_type=EAPType.SIMPLIFIED_EAP,
            national_society=self.national_society,
            disaster_type=self.disaster_type,
            partners=[self.partner1.id, self.partner2.id],
            created_by=self.country_admin,
            modified_by=self.country_admin,
            status=EAPStatus.UNDER_REVIEW,
        )
        user1, user2, user3 = UserFactory.create_batch(3)

        url = f"/api/v2/eap-registration/{eap_registration.id}/share/"
        data = {
            "users": [
                user1.id,
                user3.id,
            ],
        }
        self.authenticate(self.country_admin)

        with self.capture_on_commit_callbacks(execute=True):
            response = self.client.post(url, data, format="json")
        self.assertEqual(response.status_code, 200)

        # Check if notification email sent
        send_eap_share_email.assert_called_with(
            eap_registration_id=eap_registration.id,
            recipient_emails=[user1.email, user3.email],
        )

        # Check if the users has been added
        eap_registration.refresh_from_db()
        self.assertEqual(eap_registration.users.count(), 2)

        # Test removing a user
        data = {
            "users": [
                user1.id,
                user2.id,
            ],
        }

        with self.capture_on_commit_callbacks(execute=True):
            response = self.client.post(url, data, format="json")
        self.assertEqual(response.status_code, 200)
        eap_registration.refresh_from_db()
        self.assertEqual(eap_registration.users.count(), 2, response.data)

        # Check notification email sent again with only updated user
        send_eap_share_email.assert_called_with(
            eap_registration_id=eap_registration.id,
            recipient_emails=[user2.email],
        )

        # NOTE: test list of EAP Share Users
        url = "/api/v2/eap-share-users/"
        self.authenticate(self.country_admin)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 1, response.data)
        returned_user_ids = [user["id"] for user in response.data["results"][0]["users_details"]]
        # count should be 2
        self.assertEqual(len(returned_user_ids), 2)

        # NOTE: test with filter by EAP Registration Id
        url = f"/api/v2/eap-share-users/?id={eap_registration.id}"
        self.authenticate(self.country_admin)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 1, response.data)


class EAPSimplifiedTestCase(APITestCase):
    def setUp(self):
        super().setUp()
        self.country = CountryFactory.create(name="country1", iso3="EAP", iso="EA")
        self.national_society = CountryFactory.create(
            name="national_society1",
            iso3="NSC",
            iso="NS",
        )
        self.disaster_type = DisasterTypeFactory.create(name="disaster1")
        self.partner1 = CountryFactory.create(name="partner1", iso3="ZZZ", iso="P1")
        self.partner2 = CountryFactory.create(name="partner2", iso3="AAA", iso="P2")

        # Create permissions
        management.call_command("make_permissions")

        # Create Country Admin User and assign permission
        self.country_admin = UserFactory.create()
        country_admin_permission = Permission.objects.filter(codename="country_admin_%s" % self.national_society.id).first()
        country_group = Group.objects.filter(name="%s Admins" % self.national_society.name).first()

        self.country_admin.user_permissions.add(country_admin_permission)
        self.country_admin.groups.add(country_group)

    def test_list_simplified_eap(self):
        eap_registrations = EAPRegistrationFactory.create_batch(
            5,
            eap_type=EAPType.SIMPLIFIED_EAP,
            country=self.country,
            national_society=self.national_society,
            disaster_type=self.disaster_type,
            partners=[self.partner1.id, self.partner2.id],
            created_by=self.country_admin,
            modified_by=self.country_admin,
        )

        for eap in eap_registrations:
            SimplifiedEAPFactory.create(
                eap_registration=eap,
                created_by=self.country_admin,
                modified_by=self.country_admin,
                budget_file=EAPFileFactory._create_file(
                    created_by=self.country_admin,
                    modified_by=self.country_admin,
                ),
            )

        url = "/api/v2/simplified-eap/"
        self.authenticate(self.country_admin)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data["results"]), 5)

    def test_create_simplified_eap(self):
        url = "/api/v2/simplified-eap/"
        eap_registration = EAPRegistrationFactory.create(
            eap_type=EAPType.SIMPLIFIED_EAP,
            status=EAPStatus.UNDER_DEVELOPMENT,
            country=self.country,
            national_society=self.national_society,
            disaster_type=self.disaster_type,
            partners=[self.partner1.id, self.partner2.id],
            created_by=self.country_admin,
            modified_by=self.country_admin,
        )
        budget_file = EAPFileFactory._create_file(
            created_by=self.country_admin,
            modified_by=self.country_admin,
        )

        image_1 = EAPFileFactory._create_image(
            created_by=self.country_admin,
            modified_by=self.country_admin,
        )
        image_2 = EAPFileFactory._create_image(
            created_by=self.country_admin,
            modified_by=self.country_admin,
        )

        district = DistrictFactory.create(country=self.country)

        data = {
            "eap_registration": eap_registration.id,
            "national_society_contact_name": "National society contact name",
            "national_society_contact_title": "National society contact title",
            "national_society_contact_email": "test@example.com",
            "partner_contacts": [
                {
                    "name": "Partner 1 Contact",
                    "email": "partner1@example.com",
                    "title": "Partner 1 Title",
                },
                {
                    "name": "Partner 2 Contact",
                    "email": "partner2@example.com",
                    "title": "Partner 2 Title",
                },
            ],
            "districts": [
                {
                    "district": district.id,
                    "description": "District description",
                },
            ],
            "prioritized_hazard_and_impact": "Floods with potential heavy impact.",
            "potential_risks": [
                {
                    "risk": "Potential risk 1",
                },
                {
                    "risk": "Potential risk 2",
                },
            ],
            "risks_selected_protocols": "Protocol A and Protocol B.",
            "early_actions": [
                {
                    "action": "Early action 1",
                },
                {
                    "action": "Early action 2",
                },
            ],
            "selected_early_actions": "The early actions selected.",
            "overall_objective_intervention": "To reduce risks through early actions.",
            "potential_geographical_high_risk_areas": "Area 1, Area 2, and Area 3.",
            "trigger_threshold_justification": "Based on historical data and expert analysis.",
            "early_action_capability": "High capability with trained staff.",
            "rcrc_movement_involvement": "Involves multiple RCRC societies.",
            "assisted_through_operation": "5000",
            "budget_file": budget_file.id,
            "hazard_impact_files": [
                {
                    "id": image_1.id,
                    "caption": "Image 1 caption",
                },
                {
                    "id": image_2.id,
                    "caption": "Image 2 caption",
                },
            ],
            "selected_early_actions_files": [
                {
                    "id": image_1.id,
                    "caption": "Image 1 caption for early actions",
                },
                {
                    "id": image_2.id,
                    "caption": "Image 2 caption for early actions",
                },
            ],
            "total_budget": 10000,
            "seap_timeframe": 3,
            "seap_lead_timeframe_unit": TimeFrame.MONTHS,
            "seap_lead_time": 6,
            "activation_timeframe_unit": TimeFrame.MONTHS,
            "activation_timeframe": 12,
            "readiness_budget": 3000,
            "pre_positioning_budget": 4000,
            "early_action_budget": 3000,
            "total_people_targeted": 5000,
            "next_step_towards_full_eap": "Plan to expand.",
            "planned_operations": [
                {
                    "sector": PlannedOperation.Sector.SHELTER_SETTLEMENT_AND_HOUSING,
                    "people_targeted": 10000,
                    "budget_per_sector": 100000,
                    "indicators": [
                        {
                            "title": "indicator 1",
                            "target": 100,
                        },
                        {
                            "title": "indicator 2",
                            "target": 200,
                        },
                    ],
                    "early_action_activities": [
                        {
                            "activity": "early action activity",
                            "timeframe": TimeFrame.YEARS,
                            "time_value": [
                                YearsTimeFrameChoices.ONE_YEAR,
                                YearsTimeFrameChoices.TWO_YEARS,
                            ],
                        }
                    ],
                    "prepositioning_activities": [
                        {
                            "activity": "prepositioning activity",
                            "timeframe": TimeFrame.YEARS,
                            "time_value": [
                                YearsTimeFrameChoices.TWO_YEARS,
                                YearsTimeFrameChoices.THREE_YEARS,
                            ],
                        }
                    ],
                    "readiness_activities": [
                        {
                            "activity": "readiness activity",
                            "timeframe": TimeFrame.YEARS,
                            "time_value": [YearsTimeFrameChoices.FIVE_YEARS],
                        }
                    ],
                }
            ],
            "enabling_approaches": [
                {
                    "approach": EnablingApproach.Approach.SECRETARIAT_SERVICES,
                    "budget_per_approach": 10000,
                    "indicators": [
                        {
                            "title": "indicator enable approach 1",
                            "target": 100,
                        },
                        {
                            "title": "indicator enable approach 2",
                            "target": 200,
                        },
                    ],
                    "early_action_activities": [
                        {
                            "activity": "early action activity",
                            "timeframe": TimeFrame.YEARS,
                            "time_value": [
                                YearsTimeFrameChoices.TWO_YEARS,
                                YearsTimeFrameChoices.THREE_YEARS,
                            ],
                        }
                    ],
                    "prepositioning_activities": [
                        {
                            "activity": "prepositioning activity",
                            "timeframe": TimeFrame.YEARS,
                            "time_value": [YearsTimeFrameChoices.THREE_YEARS],
                        }
                    ],
                    "readiness_activities": [
                        {
                            "activity": "readiness activity",
                            "timeframe": TimeFrame.YEARS,
                            "time_value": [
                                YearsTimeFrameChoices.FIVE_YEARS,
                                YearsTimeFrameChoices.TWO_YEARS,
                            ],
                        }
                    ],
                },
            ],
        }

        self.authenticate(self.country_admin)
        response = self.client.post(url, data, format="json")
        self.assertEqual(response.status_code, 201, response.data)

        self.assertEqual(
            response.data["eap_registration"],
            eap_registration.id,
        )
        self.assertEqual(
            eap_registration.get_eap_type_enum,
            EAPType.SIMPLIFIED_EAP,
        )

        # Check districts (Admin1) saved with their per-selection description
        self.assertEqual(len(response.data["districts"]), 1)
        self.assertEqual(response.data["districts"][0]["district"], district.id)
        self.assertEqual(response.data["districts"][0]["description"], "District description")

        # Check latest simplified EAP in registration
        eap_registration.refresh_from_db()
        self.assertEqual(
            eap_registration.latest_simplified_eap.id,
            response.data["id"],
        )

        # Cannot create Simplified EAP for the same EAP Registration again
        response = self.client.post(url, data, format="json")
        self.assertEqual(response.status_code, 400, response.data)

    def test_update_simplified_eap(self):
        eap_registration = EAPRegistrationFactory.create(
            eap_type=EAPType.SIMPLIFIED_EAP,
            status=EAPStatus.UNDER_DEVELOPMENT,
            country=self.country,
            national_society=self.national_society,
            disaster_type=self.disaster_type,
            partners=[self.partner1.id, self.partner2.id],
            created_by=self.country_admin,
            modified_by=self.country_admin,
        )
        enabling_approach_readiness_operation_activity_1 = OperationActivityFactory.create(
            activity="Readiness Activity 1",
            timeframe=TimeFrame.MONTHS,
            time_value=[MonthsTimeFrameChoices.ONE_MONTH, MonthsTimeFrameChoices.TWO_MONTHS],
        )
        enabling_approach_readiness_operation_activity_2 = OperationActivityFactory.create(
            activity="Readiness Activity 2",
            timeframe=TimeFrame.YEARS,
            time_value=[YearsTimeFrameChoices.ONE_YEAR, YearsTimeFrameChoices.FIVE_YEARS],
        )
        enabling_approach_prepositioning_operation_activity_1 = OperationActivityFactory.create(
            activity="Prepositioning Activity 1",
            timeframe=TimeFrame.MONTHS,
            time_value=[
                MonthsTimeFrameChoices.TWO_MONTHS,
                MonthsTimeFrameChoices.FOUR_MONTHS,
            ],
        )
        enabling_approach_prepositioning_operation_activity_2 = OperationActivityFactory.create(
            activity="Prepositioning Activity 2",
            timeframe=TimeFrame.MONTHS,
            time_value=[
                MonthsTimeFrameChoices.THREE_MONTHS,
                MonthsTimeFrameChoices.SIX_MONTHS,
            ],
        )
        enabling_approach_early_action_operation_activity_1 = OperationActivityFactory.create(
            activity="Early Action Activity 1",
            timeframe=TimeFrame.DAYS,
            time_value=[DaysTimeFrameChoices.FIVE_DAYS, DaysTimeFrameChoices.TEN_DAYS],
        )
        enabling_approach_early_action_operation_activity_2 = OperationActivityFactory.create(
            activity="Early Action Activity 2",
            timeframe=TimeFrame.MONTHS,
            time_value=[
                MonthsTimeFrameChoices.ONE_MONTH,
                MonthsTimeFrameChoices.THREE_MONTHS,
            ],
        )

        # ENABLE APPROACH with activities
        enabling_approach = EnablingApproachFactory.create(
            approach=EnablingApproach.Approach.SECRETARIAT_SERVICES,
            budget_per_approach=5000,
            readiness_activities=[
                enabling_approach_readiness_operation_activity_1.id,
                enabling_approach_readiness_operation_activity_2.id,
            ],
            prepositioning_activities=[
                enabling_approach_prepositioning_operation_activity_1.id,
                enabling_approach_prepositioning_operation_activity_2.id,
            ],
            early_action_activities=[
                enabling_approach_early_action_operation_activity_1.id,
                enabling_approach_early_action_operation_activity_2.id,
            ],
        )
        planned_operation_readiness_operation_activity_1 = OperationActivityFactory.create(
            activity="Readiness Activity 1",
            timeframe=TimeFrame.MONTHS,
            time_value=[MonthsTimeFrameChoices.ONE_MONTH, MonthsTimeFrameChoices.FOUR_MONTHS],
        )
        planned_operation_readiness_operation_activity_2 = OperationActivityFactory.create(
            activity="Readiness Activity 2",
            timeframe=TimeFrame.YEARS,
            time_value=[YearsTimeFrameChoices.ONE_YEAR, YearsTimeFrameChoices.THREE_YEARS],
        )
        planned_operation_prepositioning_operation_activity_1 = OperationActivityFactory.create(
            activity="Prepositioning Activity 1",
            timeframe=TimeFrame.MONTHS,
            time_value=[
                MonthsTimeFrameChoices.TWO_MONTHS,
                MonthsTimeFrameChoices.FOUR_MONTHS,
            ],
        )
        planned_operation_prepositioning_operation_activity_2 = OperationActivityFactory.create(
            activity="Prepositioning Activity 2",
            timeframe=TimeFrame.MONTHS,
            time_value=[
                MonthsTimeFrameChoices.THREE_MONTHS,
                MonthsTimeFrameChoices.SIX_MONTHS,
            ],
        )
        planned_operation_early_action_operation_activity_1 = OperationActivityFactory.create(
            activity="Early Action Activity 1",
            timeframe=TimeFrame.DAYS,
            time_value=[DaysTimeFrameChoices.FIVE_DAYS, DaysTimeFrameChoices.TEN_DAYS],
        )
        planned_operation_early_action_operation_activity_2 = OperationActivityFactory.create(
            activity="Early Action Activity 2",
            timeframe=TimeFrame.MONTHS,
            time_value=[
                MonthsTimeFrameChoices.ONE_MONTH,
                MonthsTimeFrameChoices.THREE_MONTHS,
            ],
        )

        # PLANNED OPERATION with activities
        planned_operation = PlannedOperationFactory.create(
            sector=PlannedOperation.Sector.SHELTER_SETTLEMENT_AND_HOUSING,
            people_targeted=5000,
            budget_per_sector=50000,
            readiness_activities=[
                planned_operation_readiness_operation_activity_1.id,
                planned_operation_readiness_operation_activity_2.id,
            ],
            prepositioning_activities=[
                planned_operation_prepositioning_operation_activity_1.id,
                planned_operation_prepositioning_operation_activity_2.id,
            ],
            early_action_activities=[
                planned_operation_early_action_operation_activity_1.id,
                planned_operation_early_action_operation_activity_2.id,
            ],
        )

        simplified_eap = SimplifiedEAPFactory.create(
            eap_registration=eap_registration,
            created_by=self.country_admin,
            modified_by=self.country_admin,
            seap_lead_timeframe_unit=TimeFrame.MONTHS,
            seap_lead_time=12,
            activation_timeframe=12,
            activation_timeframe_unit=TimeFrame.MONTHS,
            budget_file=EAPFileFactory._create_file(
                created_by=self.country_admin,
                modified_by=self.country_admin,
            ),
            enabling_approaches=[enabling_approach.id],
            planned_operations=[planned_operation.id],
        )
        url = f"/api/v2/simplified-eap/{simplified_eap.id}/"

        data = {
            "modified_at": datetime.now(),
            "eap_registration": eap_registration.id,
            "total_budget": 20000,
            "readiness_budget": 8000,
            "pre_positioning_budget": 7000,
            "early_action_budget": 5000,
            "enabling_approaches": [
                {
                    "id": enabling_approach.id,
                    "approach": EnablingApproach.Approach.NATIONAL_SOCIETY_STRENGTHENING,
                    "budget_per_approach": 8000,
                    "readiness_activities": [
                        {
                            "id": enabling_approach_readiness_operation_activity_1.id,
                            "activity": "Updated Enabling Approach Readiness Activity 1",
                            "timeframe": TimeFrame.MONTHS,
                            "time_value": [MonthsTimeFrameChoices.TWO_MONTHS],
                        }
                    ],
                    "prepositioning_activities": [
                        {
                            "id": enabling_approach_prepositioning_operation_activity_1.id,
                            "activity": "Updated Enabling Approach Prepositioning Activity 1",
                            "timeframe": TimeFrame.MONTHS,
                            "time_value": [MonthsTimeFrameChoices.FOUR_MONTHS],
                        }
                    ],
                    "early_action_activities": [
                        {
                            "id": enabling_approach_early_action_operation_activity_1.id,
                            "activity": "Updated Enabling Approach Early Action Activity 1",
                            "timeframe": TimeFrame.DAYS,
                            "time_value": [DaysTimeFrameChoices.TEN_DAYS],
                        }
                    ],
                },
                # CREATE NEW Enabling Approach
                {
                    "approach": EnablingApproach.Approach.PARTNERSHIP_AND_COORDINATION,
                    "budget_per_approach": 9000,
                    "readiness_activities": [
                        {
                            "activity": "New Enabling Approach Readiness Activity",
                            "timeframe": TimeFrame.MONTHS,
                            "time_value": [
                                MonthsTimeFrameChoices.THREE_MONTHS,
                                MonthsTimeFrameChoices.SIX_MONTHS,
                            ],
                        }
                    ],
                    "prepositioning_activities": [
                        {
                            "activity": "New Enabling Approach Prepositioning Activity",
                            "timeframe": TimeFrame.MONTHS,
                            "time_value": [
                                MonthsTimeFrameChoices.SIX_MONTHS,
                                MonthsTimeFrameChoices.NINE_MONTHS,
                            ],
                        }
                    ],
                    "early_action_activities": [
                        {
                            "activity": "New Enabling Approach Early Action Activity",
                            "timeframe": TimeFrame.DAYS,
                            "time_value": [
                                DaysTimeFrameChoices.EIGHT_DAYS,
                                DaysTimeFrameChoices.SIXTEEN_DAYS,
                            ],
                        }
                    ],
                },
            ],
            "planned_operations": [
                {
                    "id": planned_operation.id,
                    "sector": PlannedOperation.Sector.SHELTER_SETTLEMENT_AND_HOUSING,
                    "people_targeted": 8000,
                    "budget_per_sector": 80000,
                    "indicators": [
                        {
                            "title": "indicator 1",
                            "target": 100,
                        },
                        {
                            "title": "indicator 2",
                            "target": 200,
                        },
                    ],
                    "readiness_activities": [
                        {
                            "id": planned_operation_readiness_operation_activity_1.id,
                            "activity": "Updated Planned Operation Readiness Activity 1",
                            "timeframe": TimeFrame.MONTHS,
                            "time_value": [
                                MonthsTimeFrameChoices.TWO_MONTHS,
                                MonthsTimeFrameChoices.SIX_MONTHS,
                            ],
                        }
                    ],
                    "prepositioning_activities": [
                        {
                            "id": planned_operation_prepositioning_operation_activity_1.id,
                            "activity": "Updated Planned Operation Prepositioning Activity 1",
                            "timeframe": TimeFrame.MONTHS,
                            "time_value": [
                                MonthsTimeFrameChoices.THREE_MONTHS,
                                MonthsTimeFrameChoices.SIX_MONTHS,
                            ],
                        }
                    ],
                    "early_action_activities": [
                        {
                            "id": planned_operation_early_action_operation_activity_1.id,
                            "activity": "Updated Planned Operation Early Action Activity 1",
                            "timeframe": TimeFrame.DAYS,
                            "time_value": [
                                DaysTimeFrameChoices.EIGHT_DAYS,
                                DaysTimeFrameChoices.SIXTEEN_DAYS,
                            ],
                        }
                    ],
                },
                {
                    # CREATE NEW Planned OperationActivity
                    "sector": PlannedOperation.Sector.HEALTH_AND_CARE,
                    "people_targeted": 6000,
                    "budget_per_sector": 60000,
                    "readiness_activities": [
                        {
                            "activity": "New Planned Operation Readiness Activity",
                            "timeframe": TimeFrame.MONTHS,
                            "time_value": [
                                MonthsTimeFrameChoices.THREE_MONTHS,
                                MonthsTimeFrameChoices.SIX_MONTHS,
                            ],
                        }
                    ],
                    "prepositioning_activities": [
                        {
                            "activity": "New Planned Operation Prepositioning Activity",
                            "timeframe": TimeFrame.MONTHS,
                            "time_value": [
                                MonthsTimeFrameChoices.TWO_MONTHS,
                                MonthsTimeFrameChoices.FIVE_MONTHS,
                            ],
                        }
                    ],
                    "early_action_activities": [
                        {
                            "activity": "New Planned Operation Early Action Activity",
                            "timeframe": TimeFrame.DAYS,
                            "time_value": [
                                MonthsTimeFrameChoices.FIVE_MONTHS,
                                MonthsTimeFrameChoices.TWELVE_MONTHS,
                            ],
                        }
                    ],
                },
            ],
        }

        # Authenticate as root user
        self.authenticate(self.root_user)
        response = self.client.patch(url, data, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(
            response.data["eap_registration"],
            eap_registration.id,
        )

        # Check modified_by
        self.assertIsNotNone(response.data["modified_by_details"])
        self.assertEqual(
            response.data["modified_by_details"]["id"],
            self.root_user.id,
        )

        # CHECK ENABLE APPROACH UPDATED
        self.assertEqual(len(response.data["enabling_approaches"]), 2)
        self.assertEqual(
            {
                response.data["enabling_approaches"][0]["id"],
                response.data["enabling_approaches"][0]["approach"],
                response.data["enabling_approaches"][0]["budget_per_approach"],
                # NEW DATA
                response.data["enabling_approaches"][1]["approach"],
                response.data["enabling_approaches"][1]["budget_per_approach"],
            },
            {
                enabling_approach.id,
                data["enabling_approaches"][0]["approach"],
                data["enabling_approaches"][0]["budget_per_approach"],
                # NEW DATA
                data["enabling_approaches"][1]["approach"],
                data["enabling_approaches"][1]["budget_per_approach"],
            },
        )
        self.assertEqual(
            {
                # READINESS ACTIVITY
                response.data["enabling_approaches"][0]["readiness_activities"][0]["id"],
                response.data["enabling_approaches"][0]["readiness_activities"][0]["activity"],
                response.data["enabling_approaches"][0]["readiness_activities"][0]["timeframe"],
                # NEW READINESS ACTIVITY
                response.data["enabling_approaches"][1]["readiness_activities"][0]["activity"],
                response.data["enabling_approaches"][1]["readiness_activities"][0]["timeframe"],
                # PREPOSITIONING ACTIVITY
                response.data["enabling_approaches"][0]["prepositioning_activities"][0]["id"],
                response.data["enabling_approaches"][0]["prepositioning_activities"][0]["activity"],
                response.data["enabling_approaches"][0]["prepositioning_activities"][0]["timeframe"],
                # NEW PREPOSITIONING ACTIVITY
                response.data["enabling_approaches"][1]["prepositioning_activities"][0]["activity"],
                response.data["enabling_approaches"][1]["prepositioning_activities"][0]["timeframe"],
                # EARLY ACTION ACTIVITY
                response.data["enabling_approaches"][0]["early_action_activities"][0]["id"],
                response.data["enabling_approaches"][0]["early_action_activities"][0]["activity"],
                response.data["enabling_approaches"][0]["early_action_activities"][0]["timeframe"],
                # NEW EARLY ACTION ACTIVITY
                response.data["enabling_approaches"][1]["early_action_activities"][0]["activity"],
                response.data["enabling_approaches"][1]["early_action_activities"][0]["timeframe"],
            },
            {
                # READINESS ACTIVITY
                enabling_approach_readiness_operation_activity_1.id,
                data["enabling_approaches"][0]["readiness_activities"][0]["activity"],
                data["enabling_approaches"][0]["readiness_activities"][0]["timeframe"],
                # NEW READINESS ACTIVITY
                data["enabling_approaches"][1]["readiness_activities"][0]["activity"],
                data["enabling_approaches"][1]["readiness_activities"][0]["timeframe"],
                # PREPOSITIONING ACTIVITY
                enabling_approach_prepositioning_operation_activity_1.id,
                data["enabling_approaches"][0]["prepositioning_activities"][0]["activity"],
                data["enabling_approaches"][0]["prepositioning_activities"][0]["timeframe"],
                # NEW PREPOSITIONING Activity
                data["enabling_approaches"][1]["prepositioning_activities"][0]["activity"],
                data["enabling_approaches"][1]["prepositioning_activities"][0]["timeframe"],
                # EARLY ACTION ACTIVITY
                enabling_approach_early_action_operation_activity_1.id,
                data["enabling_approaches"][0]["early_action_activities"][0]["activity"],
                data["enabling_approaches"][0]["early_action_activities"][0]["timeframe"],
                # NEW EARLY ACTION ACTIVITY
                data["enabling_approaches"][1]["early_action_activities"][0]["activity"],
                data["enabling_approaches"][1]["early_action_activities"][0]["timeframe"],
            },
        )

        # CHECK PLANNED OPERATION UPDATED
        self.assertEqual(len(response.data["planned_operations"]), 2)
        self.assertEqual(
            {
                response.data["planned_operations"][0]["id"],
                response.data["planned_operations"][0]["sector"],
                response.data["planned_operations"][0]["people_targeted"],
                response.data["planned_operations"][0]["budget_per_sector"],
                # NEW DATA
                response.data["planned_operations"][1]["sector"],
                response.data["planned_operations"][1]["people_targeted"],
                response.data["planned_operations"][1]["budget_per_sector"],
            },
            {
                planned_operation.id,
                data["planned_operations"][0]["sector"],
                data["planned_operations"][0]["people_targeted"],
                data["planned_operations"][0]["budget_per_sector"],
                # NEW DATA
                data["planned_operations"][1]["sector"],
                data["planned_operations"][1]["people_targeted"],
                data["planned_operations"][1]["budget_per_sector"],
            },
        )

        self.assertEqual(
            {
                # READINESS ACTIVITY
                response.data["planned_operations"][0]["readiness_activities"][0]["id"],
                response.data["planned_operations"][0]["readiness_activities"][0]["activity"],
                response.data["planned_operations"][0]["readiness_activities"][0]["timeframe"],
                # NEW READINESS ACTIVITY
                response.data["planned_operations"][1]["readiness_activities"][0]["activity"],
                response.data["planned_operations"][1]["readiness_activities"][0]["timeframe"],
                # PREPOSITIONING ACTIVITY
                response.data["planned_operations"][0]["prepositioning_activities"][0]["id"],
                response.data["planned_operations"][0]["prepositioning_activities"][0]["activity"],
                response.data["planned_operations"][0]["prepositioning_activities"][0]["timeframe"],
                # NEW PREPOSITIONING ACTIVITY
                response.data["planned_operations"][1]["prepositioning_activities"][0]["activity"],
                response.data["planned_operations"][1]["prepositioning_activities"][0]["timeframe"],
                # EARLY ACTION ACTIVITY
                response.data["planned_operations"][0]["early_action_activities"][0]["id"],
                response.data["planned_operations"][0]["early_action_activities"][0]["activity"],
                response.data["planned_operations"][0]["early_action_activities"][0]["timeframe"],
                # NEW EARLY ACTION ACTIVITY
                response.data["planned_operations"][1]["early_action_activities"][0]["activity"],
                response.data["planned_operations"][1]["early_action_activities"][0]["timeframe"],
            },
            {
                # READINESS ACTIVITY
                planned_operation_readiness_operation_activity_1.id,
                data["planned_operations"][0]["readiness_activities"][0]["activity"],
                data["planned_operations"][0]["readiness_activities"][0]["timeframe"],
                # NEW READINESS ACTIVITY
                data["planned_operations"][1]["readiness_activities"][0]["activity"],
                data["planned_operations"][1]["readiness_activities"][0]["timeframe"],
                # PREPOSITIONING ACTIVITY
                planned_operation_prepositioning_operation_activity_1.id,
                data["planned_operations"][0]["prepositioning_activities"][0]["activity"],
                data["planned_operations"][0]["prepositioning_activities"][0]["timeframe"],
                # NEW PREPOSITIONING ACTIVITY
                data["planned_operations"][1]["prepositioning_activities"][0]["activity"],
                data["planned_operations"][1]["prepositioning_activities"][0]["timeframe"],
                # EARLY ACTION Activity
                planned_operation_early_action_operation_activity_1.id,
                data["planned_operations"][0]["early_action_activities"][0]["activity"],
                data["planned_operations"][0]["early_action_activities"][0]["timeframe"],
                # NEW EARLY ACTION Activity
                data["planned_operations"][1]["early_action_activities"][0]["activity"],
                data["planned_operations"][1]["early_action_activities"][0]["timeframe"],
            },
        )


class EAPStatusTransitionTestCase(APITestCase):
    def setUp(self):
        super().setUp()

        self.country = CountryFactory.create(name="country1", iso3="EAP", iso="EA")
        self.national_society = CountryFactory.create(
            name="national_society1",
            iso3="NSC",
            iso="NS",
        )
        self.disaster_type = DisasterTypeFactory.create(name="disaster1")
        self.partner1 = CountryFactory.create(name="partner1", iso3="ZZZ", iso="ZZ")
        self.partner2 = CountryFactory.create(name="partner2", iso3="AAA", iso="AA")

        self.eap_registration = EAPRegistrationFactory.create(
            country=self.country,
            national_society=self.national_society,
            disaster_type=self.disaster_type,
            eap_type=EAPType.SIMPLIFIED_EAP,
            status=EAPStatus.UNDER_DEVELOPMENT,
            partners=[self.partner1.id, self.partner2.id],
            created_by=self.user,
            modified_by=self.user,
        )
        self.url = f"/api/v2/eap-registration/{self.eap_registration.id}/status/"

    def test_status_transition(self):
        # Create permissions
        management.call_command("make_permissions")

        # Create Country Admin User and assign permission
        self.country_admin = UserFactory.create()
        country_admin_permission = Permission.objects.filter(codename="country_admin_%s" % self.national_society.id).first()
        country_group = Group.objects.filter(name="%s Admins" % self.national_society.name).first()

        self.country_admin.user_permissions.add(country_admin_permission)
        self.country_admin.groups.add(country_group)

        # Create IFRC Admin User and assign permission
        self.ifrc_admin_user = UserFactory.create()
        ifrc_admin_permission = Permission.objects.filter(codename="ifrc_admin").first()
        ifrc_group = Group.objects.filter(name="IFRC Admins").first()
        self.ifrc_admin_user.user_permissions.add(ifrc_admin_permission)
        self.ifrc_admin_user.groups.add(ifrc_group)

        # NOTE: Transition to UNDER REVIEW
        # UNDER_DEVELOPMENT -> UNDER_REVIEW
        data = {
            "status": EAPStatus.UNDER_REVIEW,
        }
        self.authenticate()

        # FAILS: As User is not country admin or IFRC admin or superuser
        response = self.client.post(self.url, data, format="json")
        self.assertEqual(response.status_code, 400)

        # Authenticate as country admin user
        self.authenticate(self.country_admin)

        # FAILS: As no Simplified or Full EAP created yet
        response = self.client.post(self.url, data, format="json")
        self.assertEqual(response.status_code, 400)

        enabling_approach = EnablingApproachFactory.create(
            approach=EnablingApproach.Approach.SECRETARIAT_SERVICES,
            budget_per_approach=5000,
        )

        planned_operation = PlannedOperationFactory.create(
            sector=PlannedOperation.Sector.SHELTER_SETTLEMENT_AND_HOUSING,
            people_targeted=5000,
            budget_per_sector=50000,
        )

        simplified_eap = SimplifiedEAPFactory.create(
            eap_registration=self.eap_registration,
            created_by=self.country_admin,
            modified_by=self.country_admin,
            budget_file=EAPFileFactory._create_file(
                created_by=self.country_admin,
                modified_by=self.country_admin,
            ),
            planned_operations=[planned_operation.id],
            enabling_approaches=[enabling_approach.id],
            potential_risks=[PotentialRisk.objects.create(risk="Potential risk").id],
            early_actions=[EAPAction.objects.create(action="Early action").id],
        )
        self.eap_registration.latest_simplified_eap = simplified_eap
        self.eap_registration.save()

        # SUCCESS: As Simplified EAP exists
        response = self.client.post(self.url, data, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["status"], EAPStatus.UNDER_REVIEW)
        simplified_eap.refresh_from_db()
        self.assertTrue(simplified_eap.is_locked)

        # NOTE: Check if the NS can update after changing to UNDER_REVIEW
        # FAILS: As simplified EAP is in UNDER_REVIEW, cannot update
        self.authenticate(self.country_admin)
        update_data = {
            "total_budget": 15000,
            "readiness_budget": 5000,
            "pre_positioning_budget": 5000,
            "early_action_budget": 5000,
            "modified_at": datetime.now(),
        }
        url = f"/api/v2/simplified-eap/{simplified_eap.id}/"
        response = self.client.patch(url, update_data, format="json")
        self.assertEqual(response.status_code, 400)

        # NOTE: Transition to NS_ADDRESSING_COMMENTS
        # UNDER_REVIEW -> NS_ADDRESSING_COMMENTS
        data = {
            "status": EAPStatus.NS_ADDRESSING_COMMENTS,
        }

        # FAILS: As country admin cannot
        response = self.client.post(self.url, data, format="json")
        self.assertEqual(response.status_code, 400)

        # NOTE: Login as IFRC admin user
        # FAILS: As review_checklist_file is required
        self.authenticate(self.ifrc_admin_user)
        response = self.client.post(self.url, data, format="json")
        self.assertEqual(response.status_code, 400)

        # Uploading review checklist file
        # Create a temporary .xlsx file for testing
        with tempfile.NamedTemporaryFile(suffix=".xlsx") as tmp_file:
            tmp_file.write(b"Test content")
            tmp_file.seek(0)

            data["review_checklist_file"] = tmp_file

            response = self.client.post(self.url, data, format="multipart")
            self.assertEqual(response.status_code, 200, response.data)
            self.assertEqual(response.data["status"], EAPStatus.NS_ADDRESSING_COMMENTS)

            self.eap_registration.refresh_from_db()
            self.assertIsNotNone(
                self.eap_registration.latest_simplified_eap.review_checklist_file,
            )

        # Fails, As NS has to revise the EAP before transitioning to UNDER_REVIEW.
        status_data = {
            "status": EAPStatus.UNDER_REVIEW,
        }
        response = self.client.post(self.url, status_data)
        self.assertEqual(response.status_code, 400, response.data)

        # Fails, As User only can revise after NS_ADDRESSING_COMMENTS, cannot update directly as it's locked
        update_data["modified_at"] = datetime.now()
        response = self.client.patch(url, update_data, format="json")
        self.assertEqual(response.status_code, 400, response.data)

        # NOTE: NS revise which creates a snapshot of simplified eap
        # updates the latest simplified eap with updated checklist file. So, there should be two snapshots of SimplifiedEAP now.
        revise_url = f"/api/v2/simplified-eap/{simplified_eap.id}/revise/"
        self.authenticate(self.country_admin)
        response = self.client.post(revise_url)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertFalse(response.data["is_locked"], response.data)

        # NOTE: Check if snapshot is created or not
        # First SimplifedEAP should be locked
        self.eap_registration.refresh_from_db()
        simplified_eap.refresh_from_db()
        self.assertTrue(simplified_eap.is_locked)

        # Two SimplifiedEAP should be there
        eap_simplified_queryset = SimplifiedEAP.objects.filter(
            eap_registration=self.eap_registration,
        )

        self.assertEqual(
            eap_simplified_queryset.count(),
            2,
            "There should be two snapshots created.",
        )

        # Check version of the latest snapshot
        # Version should be 2
        second_snapshot = eap_simplified_queryset.order_by("-version").first()
        assert second_snapshot is not None, "Second snapshot should not be None."

        self.assertEqual(
            second_snapshot.version,
            2,
            "Latest snapshot version should be 2.",
        )
        # Check for parent_id
        self.assertEqual(
            second_snapshot.parent_id,
            simplified_eap.id,
            "Latest snapshot's parent_id should be the first SimplifiedEAP id.",
        )
        # Snapshot Shouldn't have the updated checklist file
        self.assertFalse(
            second_snapshot.updated_checklist_file,
            "Latest Snapshot shouldn't have the updated checklist file.",
        )
        # Check if the latest_simplified_eap is updated in EAPRegistration
        self.assertEqual(
            self.eap_registration.latest_simplified_eap.id,
            second_snapshot.id,
        )
        # Second snapshot should not be locked.
        self.assertFalse(second_snapshot.is_locked, "Latest snapshot shouldn't be locked."),

        # NOTE: Cannot create revise as this eap has already been revised once.
        revise_url = f"/api/v2/simplified-eap/{simplified_eap.id}/revise/"
        self.authenticate(self.country_admin)
        response = self.client.post(revise_url)
        self.assertEqual(response.status_code, 400, response.data)

        # NOTE: Cannot update in previous snapshot
        url = f"/api/v2/simplified-eap/{simplified_eap.id}/"
        update_data["modified_at"] = datetime.now()
        response = self.client.patch(url, update_data, format="json")
        self.assertEqual(response.status_code, 400, response.data)

        # NOTE: Transition to UNDER_REVIEW
        # NS_ADDRESSING_COMMENTS -> UNDER_REVIEW
        data = {
            "status": EAPStatus.UNDER_REVIEW,
        }

        # FAILS: As updated checklist file is required to go back to UNDER_REVIEW
        self.authenticate(self.country_admin)
        response = self.client.post(self.url, data, format="json")
        self.assertEqual(response.status_code, 400)

        # Upload updated checklist file
        # UPDATES on the second snapshot
        url = f"/api/v2/simplified-eap/{second_snapshot.id}/"
        checklist_file_instance = EAPFileFactory._create_file(
            created_by=self.country_admin,
            modified_by=self.country_admin,
        )
        file_data = {
            "modified_at": datetime.now(),
            "prioritized_hazard_and_impact": "Floods with potential heavy impact.",
            "eap_registration": second_snapshot.eap_registration_id,
            "updated_checklist_file": checklist_file_instance.id,
        }

        response = self.client.patch(url, file_data, format="json")
        self.assertEqual(response.status_code, 200, response.data)

        # SUCCESS:
        self.authenticate(self.country_admin)
        response = self.client.post(self.url, data, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["status"], EAPStatus.UNDER_REVIEW)
        second_snapshot.refresh_from_db()
        self.assertTrue(second_snapshot.is_locked, "Should be locked after transition to UNDER_REVIEW.")

        # AGAIN NOTE: Transition to NS_ADDRESSING_COMMENTS
        # UNDER_REVIEW -> NS_ADDRESSING_COMMENTS
        data = {
            "status": EAPStatus.NS_ADDRESSING_COMMENTS,
        }

        # SUCCESS: As only ifrc admins or superuser can
        self.authenticate(self.ifrc_admin_user)

        # Uploading checklist file
        # Create a temporary .xlsx file for testing
        with tempfile.NamedTemporaryFile(suffix=".xlsx") as tmp_file:
            tmp_file.write(b"Test content")
            tmp_file.seek(0)

            data["review_checklist_file"] = tmp_file

            response = self.client.post(self.url, data, format="multipart")
            self.assertEqual(response.status_code, 200, response.data)
            self.assertEqual(response.data["status"], EAPStatus.NS_ADDRESSING_COMMENTS)

        # Fails, As NS has to revise the EAP before transitioning to UNDER_REVIEW.
        status_data = {
            "status": EAPStatus.UNDER_REVIEW,
        }
        response = self.client.post(self.url, status_data)
        self.assertEqual(response.status_code, 400, response.data)

        # Cannot update as it is in NS_ADDRESSING_COMMENTS, only revise is allowed
        update_data["modified_at"] = datetime.now()
        response = self.client.patch(url, update_data, format="json")
        self.assertEqual(response.status_code, 400, response.data)

        revise_url = f"/api/v2/simplified-eap/{second_snapshot.id}/revise/"
        self.authenticate(self.country_admin)
        response = self.client.post(revise_url)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertFalse(response.data["is_locked"])

        # Check if three snapshots are created now
        self.eap_registration.refresh_from_db()
        eap_simplified_queryset = SimplifiedEAP.objects.filter(
            eap_registration=self.eap_registration,
        )
        self.assertEqual(
            eap_simplified_queryset.count(),
            3,
            "There should be three snapshots created.",
        )

        # Check version of the latest snapshot
        # Version should be 3
        third_snapshot = eap_simplified_queryset.order_by("-version").first()
        assert third_snapshot is not None, "Third snapshot should not be None."

        self.assertEqual(
            third_snapshot.version,
            3,
            "Latest snapshot version should be 3.",
        )
        # Check for parent_id
        self.assertEqual(
            third_snapshot.parent_id,
            second_snapshot.id,
            "Latest snapshot's parent_id should be the second Snapshot id.",
        )

        # Check if the second snapshot is locked.
        second_snapshot.refresh_from_db()
        self.assertTrue(second_snapshot.is_locked)
        # Snapshot Shouldn't have the updated checklist file
        self.assertFalse(
            third_snapshot.updated_checklist_file,
            "Latest snapshot shouldn't have the updated checklist file.",
        )

        # Check if the latest_simplified_eap is updated in EAPRegistration
        self.eap_registration.refresh_from_db()
        self.assertEqual(
            self.eap_registration.latest_simplified_eap.id,
            third_snapshot.id,
        )

        # NOTE: Cannot create another snapshot as this eap has already been revised
        revise_url = f"/api/v2/simplified-eap/{second_snapshot.id}/revise/"
        self.authenticate(self.country_admin)
        response = self.client.post(revise_url)
        self.assertEqual(response.status_code, 400, response.data)

        # NOTE: Cannot update the previous snapshot
        url = f"/api/v2/simplified-eap/{second_snapshot.id}/"
        update_data["modified_at"] = datetime.now()
        response = self.client.patch(url, update_data, format="json")
        self.assertEqual(response.status_code, 400, response.data)

        # NOTE: Again Transition to UNDER_REVIEW
        # NS_ADDRESSING_COMMENTS -> UNDER_REVIEW
        data = {
            "status": EAPStatus.UNDER_REVIEW,
        }

        # Upload updated checklist file
        # UPDATES on the second snapshot
        url = f"/api/v2/simplified-eap/{third_snapshot.id}/"
        file_data = {
            "modified_at": datetime.now(),
            "prioritized_hazard_and_impact": "Floods with potential heavy impact.",
            "risks_selected_protocols": "Protocol A and Protocol B.",
            "selected_early_actions": "The early actions selected.",
            "overall_objective_intervention": "To reduce risks through early actions.",
            "eap_registration": third_snapshot.eap_registration_id,
            "updated_checklist_file": checklist_file_instance.id,
        }

        response = self.client.patch(url, file_data, format="json")
        self.assertEqual(response.status_code, 200)

        # SUCCESS:
        self.authenticate(self.country_admin)
        response = self.client.post(self.url, data, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["status"], EAPStatus.UNDER_REVIEW)

        # NOTE: Transition to TECHNICALLY_VALIDATED
        # UNDER_REVIEW -> TECHNICALLY_VALIDATED
        data = {
            "status": EAPStatus.TECHNICALLY_VALIDATED,
        }

        # Login as NS user
        # FAILS: As only ifrc admins or superuser can
        self.authenticate(self.country_admin)
        response = self.client.post(self.url, data, format="json")
        self.assertEqual(response.status_code, 400)

        # Login as IFRC admin user
        # FAILS: As final_review_checklist_file is required
        self.authenticate(self.ifrc_admin_user)
        response = self.client.post(self.url, data, format="json")
        self.assertEqual(response.status_code, 400)

        # Uploading final review checklist file
        # SUCCESS: As only ifrc admins or superuser can
        with tempfile.NamedTemporaryFile(suffix=".xlsx") as final_review_checklist_file:
            final_review_checklist_file.write(b"Test content")
            final_review_checklist_file.seek(0)

            data["final_review_checklist_file"] = final_review_checklist_file

            response = self.client.post(self.url, data, format="multipart")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["status"], EAPStatus.TECHNICALLY_VALIDATED)
        self.eap_registration.refresh_from_db()
        self.assertIsNotNone(
            self.eap_registration.technically_validated_at,
        )

        # AGAIN NOTE: Transition to NS_ADDRESSING_COMMENTS
        data = {
            "status": EAPStatus.NS_ADDRESSING_COMMENTS,
        }

        # Uploading checklist file
        # Create a temporary .xlsx file for testing
        with tempfile.NamedTemporaryFile(suffix=".xlsx") as tmp_file:
            tmp_file.write(b"Test content")
            tmp_file.seek(0)

            data["review_checklist_file"] = tmp_file

            response = self.client.post(self.url, data, format="multipart")
            self.assertEqual(response.status_code, 200, response.data)
            self.assertEqual(response.data["status"], EAPStatus.NS_ADDRESSING_COMMENTS)

        # Fails, As NS has to revise the EAP before transitioning to UNDER_REVIEW.
        status_data = {
            "status": EAPStatus.UNDER_REVIEW,
        }
        response = self.client.post(self.url, status_data)
        self.assertEqual(response.status_code, 400, response.data)

        revise_url = f"/api/v2/simplified-eap/{third_snapshot.id}/revise/"
        self.authenticate(self.country_admin)
        response = self.client.post(revise_url)
        self.assertEqual(response.status_code, 200)

        # Check if four snapshots are created now
        self.eap_registration.refresh_from_db()
        eap_simplified_queryset = SimplifiedEAP.objects.filter(
            eap_registration=self.eap_registration,
        )
        self.assertEqual(
            eap_simplified_queryset.count(),
            4,
            "There should be four snapshots created.",
        )

        # Check version of the latest snapshot
        # Version should be 4
        fourth_snapshot = eap_simplified_queryset.order_by("-version").first()
        assert fourth_snapshot is not None, "fourth snapshot should not be None."

        self.assertEqual(
            fourth_snapshot.version,
            4,
            "Latest snapshot version should be 4.",
        )
        # Check for parent_id
        self.assertEqual(
            fourth_snapshot.parent_id,
            third_snapshot.id,
            "Latest snapshot's parent_id should be the third Snapshot id.",
        )

        # Check if the second snapshot is locked.
        third_snapshot.refresh_from_db()
        self.assertTrue(third_snapshot.is_locked)
        # Snapshot Shouldn't have the updated checklist file
        self.assertFalse(
            fourth_snapshot.updated_checklist_file,
            "Latest snapshot shouldn't have the updated checklist file.",
        )

        # Check if the latest_simplified_eap is updated in EAPRegistration
        self.eap_registration.refresh_from_db()
        self.assertEqual(
            self.eap_registration.latest_simplified_eap.id,
            fourth_snapshot.id,
        )

        # NOTE: Cannot create another snapshot from locked snapshot
        revise_url = f"/api/v2/simplified-eap/{third_snapshot.id}/revise/"
        self.authenticate(self.country_admin)
        response = self.client.post(revise_url)
        self.assertEqual(response.status_code, 400, response.data)

        # NOTE: NS Updates the latest changes on the fourth snapshot and update checklist file

        # NOTE: Again Transition to UNDER_REVIEW
        # NS_ADDRESSING_COMMENTS -> UNDER_REVIEW
        data = {
            "status": EAPStatus.UNDER_REVIEW,
        }

        # Upload updated checklist file
        # UPDATES on the second snapshot
        url = f"/api/v2/simplified-eap/{fourth_snapshot.id}/"
        file_data = {
            "modified_at": datetime.now(),
            "prioritized_hazard_and_impact": "Floods with potential heavy impact.",
            "risks_selected_protocols": "Protocol A and Protocol B.",
            "selected_early_actions": "The early actions selected.",
            "overall_objective_intervention": "To reduce risks through early actions.",
            "eap_registration": third_snapshot.eap_registration_id,
            "updated_checklist_file": checklist_file_instance.id,
        }

        response = self.client.patch(url, file_data, format="json")
        self.assertEqual(response.status_code, 200)

        # SUCCESS:
        self.authenticate(self.country_admin)
        response = self.client.post(self.url, data, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["status"], EAPStatus.UNDER_REVIEW)

        # NOTE: Transition to TECHNICALLY_VALIDATED
        # UNDER_REVIEW -> TECHNICALLY_VALIDATED
        data = {
            "status": EAPStatus.TECHNICALLY_VALIDATED,
        }

        # Login as NS user
        # FAILS: As only ifrc admins or superuser can
        self.authenticate(self.country_admin)
        response = self.client.post(self.url, data, format="json")
        self.assertEqual(response.status_code, 400)

        # Login as IFRC admin user
        # FAILS: As final_review_checklist_file is required
        self.authenticate(self.ifrc_admin_user)
        response = self.client.post(self.url, data, format="json")
        self.assertEqual(response.status_code, 400)

        # Uploading final review checklist file
        # SUCCESS: As only ifrc admins or superuser can
        with tempfile.NamedTemporaryFile(suffix=".xlsx") as final_review_checklist_file:
            final_review_checklist_file.write(b"Test content")
            final_review_checklist_file.seek(0)

            data["final_review_checklist_file"] = final_review_checklist_file

            response = self.client.post(self.url, data, format="multipart")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["status"], EAPStatus.TECHNICALLY_VALIDATED)
        self.eap_registration.refresh_from_db()
        self.assertIsNotNone(
            self.eap_registration.technically_validated_at,
        )

        # NOTE: Transition to PROJECT_AGREEMENT_SIGNED
        # TECHNICALLY_VALIDATED -> APPROVED
        data = {
            "status": EAPStatus.APPROVED,
        }

        # LOGIN as country admin user
        # FAILS: As only ifrc admins or superuser can
        self.authenticate(self.country_admin)
        response = self.client.post(self.url, data, format="json")
        self.assertEqual(response.status_code, 400)

        # NOTE: Upload Validated budget file
        url = f"/api/v2/eap-registration/{self.eap_registration.id}/upload-validated-budget-file/"
        with tempfile.NamedTemporaryFile(suffix=".xlsx") as tmp_file:
            tmp_file.write(b"Test content")
            tmp_file.seek(0)
            file_data = {"validated_budget_file": tmp_file}
            self.authenticate(self.ifrc_admin_user)
            response = self.client.post(url, file_data, format="multipart")
            self.assertEqual(response.status_code, 200, response.data)

        self.eap_registration.refresh_from_db()
        self.assertIsNotNone(
            self.eap_registration.validated_budget_file,
        )

        # LOGIN as IFRC admin user
        # SUCCESS: As only ifrc admins or superuser can
        self.assertIsNone(self.eap_registration.approved_at)
        self.authenticate(self.ifrc_admin_user)
        response = self.client.post(self.url, data, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["status"], EAPStatus.APPROVED)
        # Check is the approved timeline is added
        self.eap_registration.refresh_from_db()
        self.assertIsNotNone(self.eap_registration.approved_at)

        # NOTE: Check as if user cannot update after APPROVED_AT
        # FAILS As simplified EAP is in APPROVED, cannot updated
        url = f"/api/v2/simplified-eap/{simplified_eap.id}/"
        response = self.client.patch(url, update_data, format="json")
        self.assertEqual(response.status_code, 400, response.data)

        # NOTE: Transition to PROJECT_AGREEMENT_SIGNED
        # APPROVED -> PROJECT_AGREEMENT_SIGNED
        data = {
            "status": EAPStatus.PROJECT_AGREEMENT_SIGNED,
        }

        # LOGIN as country admin user
        # FAILS: As only ifrc admins or superuser can
        self.authenticate(self.country_admin)
        response = self.client.post(self.url, data, format="json")
        self.assertEqual(response.status_code, 400)

        # LOGIN as IFRC admin user
        # SUCCESS: As only ifrc admins or superuser can
        self.assertIsNone(self.eap_registration.project_agreement_signed_at)
        self.authenticate(self.ifrc_admin_user)
        response = self.client.post(self.url, data, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["status"], EAPStatus.PROJECT_AGREEMENT_SIGNED)
        # Check is the project_agreement_signed_at timeline is added
        self.eap_registration.refresh_from_db()
        self.assertIsNotNone(self.eap_registration.project_agreement_signed_at)

        # Check as if NS user cannot update after PROJECT_AGREEMENT_SIGNED
        # FAILS As simplified EAP is in PROJECT_AGREEMENT_SIGNED, cannot update
        self.authenticate(self.country_admin)
        url = f"/api/v2/simplified-eap/{simplified_eap.id}/"
        response = self.client.patch(url, update_data, format="json")
        self.assertEqual(response.status_code, 400, response.data)

    @mock.patch("eap.serializers.chain")
    @mock.patch("eap.serializers.group")
    @mock.patch("eap.serializers.send_feedback_email")
    @mock.patch("eap.serializers.send_technical_validation_email")
    @mock.patch("eap.serializers.send_feedback_email_for_resubmitted_eap")
    @mock.patch("eap.serializers.send_approved_email")
    @mock.patch("eap.serializers.send_project_agreement_signed_email")
    def test_status_transitions_trigger_email(
        self,
        send_project_agreement_signed_email,
        send_approved_email,
        send_feedback_email_for_resubmitted_eap,
        send_technical_validation_email,
        send_feedback_email,
        mock_group,
        mock_chain,
    ):
        mock_chain.return_value.apply_async = mock.Mock()
        # Create permissions
        management.call_command("make_permissions")

        self.country_admin = UserFactory.create()
        country_admin_permission = Permission.objects.filter(codename="country_admin_%s" % self.national_society.id).first()
        country_group = Group.objects.filter(name="%s Admins" % self.national_society.name).first()

        self.country_admin.user_permissions.add(country_admin_permission)
        self.country_admin.groups.add(country_group)

        # Create IFRC Admin User and assign permission
        self.ifrc_admin_user = UserFactory.create()
        ifrc_admin_permission = Permission.objects.filter(codename="ifrc_admin").first()
        ifrc_group = Group.objects.filter(name="IFRC Admins").first()
        self.ifrc_admin_user.user_permissions.add(ifrc_admin_permission)
        self.ifrc_admin_user.groups.add(ifrc_group)

        eap_registration = EAPRegistrationFactory.create(
            country=self.country,
            national_society=self.national_society,
            disaster_type=self.disaster_type,
            eap_type=EAPType.SIMPLIFIED_EAP,
            status=EAPStatus.UNDER_DEVELOPMENT,
            partners=[self.partner1.id, self.partner2.id],
            created_by=self.country_admin,
            modified_by=self.country_admin,
        )

        enabling_approach = EnablingApproachFactory.create(
            approach=EnablingApproach.Approach.SECRETARIAT_SERVICES,
            budget_per_approach=5000,
        )

        planned_operation = PlannedOperationFactory.create(
            sector=PlannedOperation.Sector.SHELTER_SETTLEMENT_AND_HOUSING,
            people_targeted=5000,
            budget_per_sector=50000,
        )
        simplified_eap = SimplifiedEAPFactory.create(
            eap_registration=eap_registration,
            created_by=self.country_admin,
            modified_by=self.country_admin,
            budget_file=EAPFileFactory._create_file(
                created_by=self.country_admin,
                modified_by=self.country_admin,
            ),
            planned_operations=[planned_operation.id],
            enabling_approaches=[enabling_approach.id],
            potential_risks=[PotentialRisk.objects.create(risk="Potential risk").id],
            early_actions=[EAPAction.objects.create(action="Early action").id],
        )
        eap_registration.latest_simplified_eap = simplified_eap
        eap_registration.save()

        url = f"/api/v2/eap-registration/{eap_registration.id}/status/"

        # UNDER_DEVELOPMENT -> UNDER_REVIEW
        data = {"status": EAPStatus.UNDER_REVIEW}
        self.authenticate(self.country_admin)
        with self.capture_on_commit_callbacks(execute=True):
            response = self.client.post(url, data, format="json")
        self.assert_200(response)

        self.assertTrue(mock_chain.called)
        self.assertTrue(mock_chain.return_value.apply_async.called)
        mock_chain.reset_mock()

        eap_registration.refresh_from_db()
        self.assertEqual(response.data["status"], EAPStatus.UNDER_REVIEW)

        # UNDER_REVIEW -> NS_ADDRESSING_COMMENTS
        data = {
            "status": EAPStatus.NS_ADDRESSING_COMMENTS,
        }
        # Login as IFRC admin user
        self.authenticate(self.ifrc_admin_user)

        # Upload checklist and change status in a single request
        with tempfile.NamedTemporaryFile(suffix=".xlsx") as tmp_file:
            tmp_file.write(b"Test content")
            tmp_file.seek(0)

            data = {
                "status": EAPStatus.NS_ADDRESSING_COMMENTS,
                "review_checklist_file": tmp_file,
            }
            with self.capture_on_commit_callbacks(execute=True):
                response = self.client.post(url, data, format="multipart")

        self.assert_200(response)
        eap_registration.refresh_from_db()
        self.assertEqual(response.data["status"], EAPStatus.NS_ADDRESSING_COMMENTS)
        send_feedback_email.delay.assert_called_once_with(eap_registration.id)
        send_feedback_email.delay.reset_mock()

        # Revise the eap which create a snapshot.
        revise_url = f"/api/v2/simplified-eap/{simplified_eap.id}/revise/"
        self.authenticate(self.ifrc_admin_user)
        response = self.client.post(revise_url)
        self.assert_200(response)

        # -----------------------------
        # Check snapshots after the status change
        # -----------------------------
        snapshot = SimplifiedEAP.objects.filter(eap_registration=eap_registration).order_by("-version").first()
        assert snapshot is not None, "Snapshot should exist now"
        assert snapshot.version == 2, "Snapshot version should be 2"
        eap_registration.latest_simplified_eap = snapshot
        eap_registration.save()

        # NS_ADDRESSING_COMMENTS -> UNDER_REVIEW
        # Upload updated checklist file
        # UPDATES on the second snapshot
        snapshot_url = f"/api/v2/simplified-eap/{snapshot.id}/"
        checklist_file_instance = EAPFileFactory._create_file(
            created_by=self.country_admin,
            modified_by=self.country_admin,
        )
        file_data = {
            "modified_at": datetime.now(),
            "prioritized_hazard_and_impact": "Floods with potential heavy impact.",
            "eap_registration": snapshot.eap_registration_id,
            "updated_checklist_file": checklist_file_instance.id,
        }
        self.authenticate(self.country_admin)
        response = self.client.patch(snapshot_url, file_data, format="json")
        self.assert_200(response)

        data = {"status": EAPStatus.UNDER_REVIEW}
        self.authenticate(self.country_admin)

        with self.capture_on_commit_callbacks(execute=True):
            response = self.client.post(url, data, format="json")
        self.assert_200(response)
        eap_registration.refresh_from_db()
        self.assertEqual(response.data["status"], EAPStatus.UNDER_REVIEW)

        self.assertTrue(mock_chain.called)
        self.assertTrue(mock_chain.return_value.apply_async.called)
        mock_chain.reset_mock()

        # AGAIN NOTE: Transition to NS_ADDRESSING_COMMENTS
        # UNDER_REVIEW -> NS_ADDRESSING_COMMENTS
        # Login as IFRC admin user
        self.authenticate(self.ifrc_admin_user)

        # Upload checklist and change status in a single request
        with tempfile.NamedTemporaryFile(suffix=".xlsx") as tmp_file:
            tmp_file.write(b"Test content")
            tmp_file.seek(0)

            data = {
                "status": EAPStatus.NS_ADDRESSING_COMMENTS,
                "review_checklist_file": tmp_file,
            }

            with self.capture_on_commit_callbacks(execute=True):
                response = self.client.post(url, data, format="multipart")

        self.assert_200(response)
        eap_registration.refresh_from_db()
        self.assertEqual(response.data["status"], EAPStatus.NS_ADDRESSING_COMMENTS)
        send_feedback_email_for_resubmitted_eap.delay.assert_called_once_with(eap_registration.id)
        send_feedback_email_for_resubmitted_eap.delay.reset_mock()

        # Revise the eap which create a snapshot.
        revise_url = f"/api/v2/simplified-eap/{snapshot.id}/revise/"
        self.authenticate(self.ifrc_admin_user)
        response = self.client.post(revise_url)
        self.assert_200(response)

        # -----------------------------
        # Check snapshots after the status change
        # -----------------------------
        snapshot = SimplifiedEAP.objects.filter(eap_registration=eap_registration).order_by("-version").first()
        assert snapshot is not None, "Snapshot should exist now"
        assert snapshot.version == 3, "Snapshot version should be 3"
        eap_registration.latest_simplified_eap = snapshot
        eap_registration.save()

        # NOTE: Again Transition to UNDER_REVIEW
        # NS_ADDRESSING_COMMENTS -> UNDER_REVIEW
        snapshot_url = f"/api/v2/simplified-eap/{snapshot.id}/"
        checklist_file_instance = EAPFileFactory._create_file(
            created_by=self.country_admin,
            modified_by=self.country_admin,
        )
        file_data = {
            "modified_at": datetime.now(),
            "prioritized_hazard_and_impact": "Floods with potential heavy impact.",
            "eap_registration": snapshot.eap_registration_id,
            "updated_checklist_file": checklist_file_instance.id,
        }
        self.authenticate(self.country_admin)
        response = self.client.patch(snapshot_url, file_data, format="json")
        self.assert_200(response)

        data = {"status": EAPStatus.UNDER_REVIEW}
        self.authenticate(self.country_admin)
        with self.capture_on_commit_callbacks(execute=True):
            response = self.client.post(url, data, format="json")
        self.assert_200(response)
        eap_registration.refresh_from_db()
        self.assertEqual(response.data["status"], EAPStatus.UNDER_REVIEW)

        self.assertTrue(mock_chain.called)
        self.assertTrue(mock_chain.return_value.apply_async.called)
        mock_chain.reset_mock()

        # Transition UNDER_REVIEW -> TECHNICALLY_VALIDATED
        data = {"status": EAPStatus.TECHNICALLY_VALIDATED}
        self.authenticate(self.ifrc_admin_user)
        with tempfile.NamedTemporaryFile(suffix=".xlsx") as final_review_checklist_file:
            final_review_checklist_file.write(b"Test content")
            final_review_checklist_file.seek(0)

            data["final_review_checklist_file"] = final_review_checklist_file

            with self.capture_on_commit_callbacks(execute=True):
                response = self.client.post(url, data, format="multipart")
        self.assert_200(response)
        self.assertEqual(response.data["status"], EAPStatus.TECHNICALLY_VALIDATED)
        eap_registration.refresh_from_db()
        send_technical_validation_email.delay.assert_called_once_with(eap_registration.id)
        send_technical_validation_email.delay.reset_mock()

        # Transition TECHNICALLY_VALIDATED ->  NS_ADDRESSING_COMMENTS
        # Login as IFRC admin user
        self.authenticate(self.ifrc_admin_user)

        # Upload checklist and change status in a single request
        with tempfile.NamedTemporaryFile(suffix=".xlsx") as tmp_file:
            tmp_file.write(b"Test content")
            tmp_file.seek(0)

            data = {
                "status": EAPStatus.NS_ADDRESSING_COMMENTS,
                "review_checklist_file": tmp_file,
            }

            with self.capture_on_commit_callbacks(execute=True):
                response = self.client.post(url, data, format="multipart")

        self.assert_200(response)
        eap_registration.refresh_from_db()
        self.assertEqual(response.data["status"], EAPStatus.NS_ADDRESSING_COMMENTS)
        send_feedback_email_for_resubmitted_eap.delay.assert_called_once_with(eap_registration.id)
        send_feedback_email_for_resubmitted_eap.delay.reset_mock()

        # Revise the eap which create a snapshot.
        revise_url = f"/api/v2/simplified-eap/{snapshot.id}/revise/"
        self.authenticate(self.ifrc_admin_user)
        response = self.client.post(revise_url)
        self.assert_200(response)

        # -----------------------------
        # Check snapshots after the status change
        # -----------------------------
        snapshot = SimplifiedEAP.objects.filter(eap_registration=eap_registration).order_by("-version").first()
        assert snapshot is not None, "Snapshot should exist now"
        assert snapshot.version == 4, "Snapshot version should be 4"
        simplified_eap.refresh_from_db()
        eap_registration.latest_simplified_eap = snapshot
        eap_registration.save()

        # NS_ADDRESSING_COMMENTS -> UNDER_REVIEW
        # Upload updated checklist file
        # UPDATES on the second snapshot
        snapshot_url = f"/api/v2/simplified-eap/{snapshot.id}/"
        checklist_file_instance = EAPFileFactory._create_file(
            created_by=self.country_admin,
            modified_by=self.country_admin,
        )
        file_data = {
            "modified_at": datetime.now(),
            "prioritized_hazard_and_impact": "Floods with potential heavy impact.",
            "eap_registration": snapshot.eap_registration_id,
            "updated_checklist_file": checklist_file_instance.id,
        }
        self.authenticate(self.country_admin)
        response = self.client.patch(snapshot_url, file_data, format="json")
        self.assert_200(response)

        data = {"status": EAPStatus.UNDER_REVIEW}
        self.authenticate(self.country_admin)
        with self.capture_on_commit_callbacks(execute=True):
            response = self.client.post(url, data, format="json")
        self.assert_200(response)
        eap_registration.refresh_from_db()
        self.assertEqual(response.data["status"], EAPStatus.UNDER_REVIEW)

        self.assertTrue(mock_chain.called)
        self.assertTrue(mock_chain.return_value.apply_async.called)
        mock_chain.reset_mock()

        # Again Transition UNDER_REVIEW -> TECHNICALLY_VALIDATED
        data = {"status": EAPStatus.TECHNICALLY_VALIDATED}
        self.authenticate(self.ifrc_admin_user)
        with tempfile.NamedTemporaryFile(suffix=".xlsx") as final_review_checklist_file:
            final_review_checklist_file.write(b"Test content")
            final_review_checklist_file.seek(0)

            data["final_review_checklist_file"] = final_review_checklist_file

            with self.capture_on_commit_callbacks(execute=True):
                response = self.client.post(url, data, format="multipart")
        self.assert_200(response)
        eap_registration.refresh_from_db()
        self.assertEqual(response.data["status"], EAPStatus.TECHNICALLY_VALIDATED)
        send_technical_validation_email.delay.assert_called_once_with(eap_registration.id)
        send_technical_validation_email.delay.reset_mock()

        # Transition TECHNICALLY_VALIDATED -> APPROVED
        # Upload validated budget file
        data = {"status": EAPStatus.APPROVED}
        upload_url = f"/api/v2/eap-registration/{eap_registration.id}/upload-validated-budget-file/"
        with tempfile.NamedTemporaryFile(suffix=".xlsx") as tmp_file:
            tmp_file.write(b"Test content")
            tmp_file.seek(0)
            file_data = {"validated_budget_file": tmp_file}
            self.authenticate(self.ifrc_admin_user)
            response = self.client.post(upload_url, file_data, format="multipart")
            self.assert_200(response)

        # Now change status -> APPROVED
        status_url = f"/api/v2/eap-registration/{eap_registration.id}/status/"
        data = {"status": EAPStatus.APPROVED}

        with self.capture_on_commit_callbacks(execute=True):
            response = self.client.post(status_url, data, format="json")
        self.assert_200(response)
        self.assertEqual(response.data["status"], EAPStatus.APPROVED)
        eap_registration.refresh_from_db()

        self.assertTrue(mock_chain.called)
        self.assertTrue(mock_group.called)
        self.assertTrue(mock_chain.return_value.apply_async.called)

        tasks = mock_group.call_args[0][0]
        self.assertEqual(len(tasks), 1)

        mock_chain.reset_mock()
        mock_group.reset_mock()

        # Transition APPROVED -> PROJECT_AGREEMENT_SIGNED
        data = {"status": EAPStatus.PROJECT_AGREEMENT_SIGNED}
        with self.capture_on_commit_callbacks(execute=True):
            response = self.client.post(url, data, format="json")
        self.assert_200(response)
        self.assertEqual(response.data["status"], EAPStatus.PROJECT_AGREEMENT_SIGNED)
        eap_registration.refresh_from_db()
        send_project_agreement_signed_email.delay.assert_called_once_with(eap_registration.id)


class EAPPDFExportTestCase(APITestCase):
    def setUp(self):
        super().setUp()
        self.country = CountryFactory.create(
            name="country1",
            iso3="EAP",
            iso="EA",
        )
        self.national_society = CountryFactory.create(
            name="national_society1",
            iso3="NSC",
            iso="NS",
        )
        self.disaster_type = DisasterTypeFactory.create(name="disaster1")
        self.partner1 = CountryFactory.create(name="partner1", iso3="ZZZ", iso="ZZ")
        self.partner2 = CountryFactory.create(name="partner2", iso3="AAA", iso="AA")

        self.user = UserFactory.create()
        self.url = "/api/v2/pdf-export/"

    @mock.patch("api.serializers.generate_export_pdf.delay")
    def test_simplified_eap_export(self, mock_generate_url):
        eap_registration = EAPRegistrationFactory.create(
            eap_type=EAPType.SIMPLIFIED_EAP,
            country=self.country,
            national_society=self.national_society,
            disaster_type=self.disaster_type,
            partners=[self.partner1.id, self.partner2.id],
            created_by=self.user,
            modified_by=self.user,
        )
        simplified_eap = SimplifiedEAPFactory.create(
            eap_registration=eap_registration,
            created_by=self.user,
            modified_by=self.user,
            national_society_contact_title="NS Title Example",
            budget_file=EAPFileFactory._create_file(
                created_by=self.user,
                modified_by=self.user,
            ),
        )
        eap_registration.latest_simplified_eap = simplified_eap
        eap_registration.save()

        data = {
            "export_type": Export.ExportType.SIMPLIFIED_EAP,
            "export_id": eap_registration.id,
            "is_pga": False,
        }

        self.authenticate(self.user)

        with self.capture_on_commit_callbacks(execute=True):
            response = self.client.post(self.url, data, format="json")
        self.assert_201(response)
        self.assertIsNotNone(response.data["id"], response.data)

        expected_url = f"{settings.GO_WEB_INTERNAL_URL}/eap/{eap_registration.id}/export/simplified/"
        self.assertEqual(response.data["url"], expected_url)
        self.assertEqual(response.data["status"], Export.ExportStatus.PENDING)

        self.assertEqual(mock_generate_url.called, True)
        title = f"{self.national_society.name}-{self.disaster_type.name}"
        mock_generate_url.assert_called_once_with(
            response.data["id"],
            title,
            django_get_language(),
        )

        # Test Export Snapshot

        # create a new snapshot
        simplfied_eap_snapshot = simplified_eap.generate_snapshot()
        assert simplfied_eap_snapshot.version == 2, "Snapshot version should be 2"

        data = {
            "export_type": Export.ExportType.SIMPLIFIED_EAP,
            "export_id": eap_registration.id,
            "version": 2,
        }

        with self.capture_on_commit_callbacks(execute=True):
            response = self.client.post(self.url, data, format="json")
        self.assert_201(response)
        self.assertIsNotNone(response.data["id"], response.data)

        expected_url = f"{settings.GO_WEB_INTERNAL_URL}/eap/{eap_registration.id}/export/simplified/?version=2"
        self.assertEqual(response.data["url"], expected_url)

    @mock.patch("api.serializers.generate_export_pdf.delay")
    def test_full_eap_export(self, mock_generate_url):
        eap_registration = EAPRegistrationFactory.create(
            eap_type=EAPType.FULL_EAP,
            country=self.country,
            national_society=self.national_society,
            disaster_type=self.disaster_type,
            created_by=self.user,
            modified_by=self.user,
        )

        full_eap = FullEAPFactory.create(
            eap_registration=eap_registration,
            created_by=self.user,
            modified_by=self.user,
            budget_file=EAPFileFactory._create_file(
                created_by=self.user,
                modified_by=self.user,
            ),
        )

        eap_registration.latest_full_eap = full_eap
        eap_registration.save()

        data = {
            "export_type": Export.ExportType.FULL_EAP,
            "export_id": eap_registration.id,
            "is_pga": False,
        }

        self.authenticate(self.user)

        with self.capture_on_commit_callbacks(execute=True):
            response = self.client.post(self.url, data, format="json")
        self.assert_201(response)
        self.assertIsNotNone(response.data["id"], response.data)
        expected_url = f"{settings.GO_WEB_INTERNAL_URL}/eap/{eap_registration.id}/export/full/"
        self.assertEqual(response.data["url"], expected_url)
        self.assertEqual(response.data["status"], Export.ExportStatus.PENDING)

        self.assertEqual(mock_generate_url.called, True)
        title = f"{self.national_society.name}-{self.disaster_type.name}"
        mock_generate_url.assert_called_once_with(
            response.data["id"],
            title,
            django_get_language(),
        )

    @mock.patch("api.serializers.generate_export_pdf.delay")
    def test_diff_export_eap(self, mock_generate_url):
        eap_registration = EAPRegistrationFactory.create(
            eap_type=EAPType.SIMPLIFIED_EAP,
            country=self.country,
            national_society=self.national_society,
            disaster_type=self.disaster_type,
            created_by=self.user,
            modified_by=self.user,
        )

        simplified_eap = SimplifiedEAPFactory.create(
            eap_registration=eap_registration,
            created_by=self.user,
            modified_by=self.user,
            budget_file=EAPFileFactory._create_file(
                created_by=self.user,
                modified_by=self.user,
            ),
        )

        eap_registration.latest_simplified_eap = simplified_eap
        eap_registration.save()

        self.authenticate(self.user)
        data = {
            "export_type": Export.ExportType.SIMPLIFIED_EAP,
            "export_id": eap_registration.id,
            "diff": True,
        }

        with self.capture_on_commit_callbacks(execute=True):
            response = self.client.post(self.url, data, format="json")
        self.assert_201(response)
        self.assertIsNotNone(response.data["id"], response.data)

        expected_url = f"{settings.GO_WEB_INTERNAL_URL}/eap/{eap_registration.id}/export/simplified/?diff=true"
        self.assertEqual(response.data["url"], expected_url)

        self.assertEqual(mock_generate_url.called, True)
        title = f"{self.national_society.name}-{self.disaster_type.name}"
        mock_generate_url.assert_called_once_with(
            response.data["id"],
            title,
            django_get_language(),
        )


class EAPFullTestCase(APITestCase):
    def setUp(self):
        super().setUp()
        self.country = CountryFactory.create(name="country1", iso3="EAP")
        self.national_society = CountryFactory.create(
            name="national_society1",
            iso3="NSC",
        )
        self.disaster_type = DisasterTypeFactory.create(name="disaster1")

        # Create permissions
        management.call_command("make_permissions")

        # Create Country Admin User and assign permission
        self.country_admin = UserFactory.create()
        country_admin_permission = Permission.objects.filter(codename="country_admin_%s" % self.national_society.id).first()
        country_group = Group.objects.filter(name="%s Admins" % self.national_society.name).first()

        self.country_admin.user_permissions.add(country_admin_permission)
        self.country_admin.groups.add(country_group)

    def test_list_full_eap(self):
        # Create EAP Registrations
        eap_registrations = EAPRegistrationFactory.create_batch(
            5,
            eap_type=EAPType.FULL_EAP,
            country=self.country,
            national_society=self.national_society,
            disaster_type=self.disaster_type,
            created_by=self.country_admin,
            modified_by=self.country_admin,
        )

        for eap in eap_registrations:
            FullEAPFactory.create(
                eap_registration=eap,
                created_by=self.country_admin,
                modified_by=self.country_admin,
                budget_file=EAPFileFactory._create_file(
                    created_by=self.user,
                    modified_by=self.user,
                ),
            )

        url = "/api/v2/full-eap/"
        self.authenticate(self.country_admin)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(len(response.data["results"]), 5)

    def test_create_full_eap(self):
        url = "/api/v2/full-eap/"

        # Create EAP Registration
        eap_registration = EAPRegistrationFactory.create(
            eap_type=EAPType.FULL_EAP,
            status=EAPStatus.UNDER_DEVELOPMENT,
            country=self.country,
            national_society=self.national_society,
            disaster_type=self.disaster_type,
            created_by=self.country_admin,
            modified_by=self.country_admin,
        )

        budget_file_instance = EAPFileFactory._create_file(
            created_by=self.country_admin,
            modified_by=self.country_admin,
        )
        forecast_table_file = EAPFileFactory._create_file(
            created_by=self.country_admin,
            modified_by=self.country_admin,
        )

        image_1 = EAPFileFactory._create_image(
            created_by=self.country_admin,
            modified_by=self.country_admin,
        )
        image_2 = EAPFileFactory._create_image(
            created_by=self.country_admin,
            modified_by=self.country_admin,
        )

        district = DistrictFactory.create(country=self.country)

        data = {
            "eap_registration": eap_registration.id,
            "national_society_contact_name": "National society contact name",
            "national_society_contact_title": "National society contact title",
            "national_society_contact_email": "test@example.com",
            "districts": [
                {
                    "district": district.id,
                    "description": "District description",
                },
            ],
            "early_actions": [
                {
                    "action": "Early action 1",
                },
                {
                    "action": "Early action 2",
                },
            ],
            "prioritized_impacts": [
                {
                    "impact": "Prioritized impact 1",
                },
                {
                    "impact": "Prioritized impact 2",
                },
            ],
            "partner_contacts": [
                {
                    "name": "Partner 1 Contact",
                    "email": "partner1@example.com",
                    "title": "Partner 1 Title",
                    "phone_number": "+1234567890",
                },
                {
                    "name": "Partner 2 Contact",
                    "email": "partner2@example.com",
                    "title": "Partner 2 Title",
                },
            ],
            "budget_file": budget_file_instance.id,
            "forecast_table_file": forecast_table_file.id,
            "hazard_selection_files": [
                {
                    "id": image_1.id,
                    "caption": "Image 1 caption",
                },
                {
                    "id": image_2.id,
                    "caption": "Image 2 caption",
                },
            ],
            "exposed_element_and_vulnerability_factor_files": [
                {
                    "id": image_1.id,
                    "caption": "Image 1 caption",
                },
                {
                    "id": image_2.id,
                    "caption": "Image 2 caption",
                },
            ],
            "prioritized_impact_files": [
                {
                    "id": image_1.id,
                },
                {
                    "id": image_2.id,
                },
            ],
            "forecast_selection_files": [
                {
                    "id": image_1.id,
                },
                {
                    "id": image_2.id,
                    "caption": "Image caption",
                },
            ],
            "total_budget": 10000,
            "objective": "FUll eap objective",
            "lead_time": 5,
            "lead_timeframe_unit": TimeFrame.DAYS,
            "expected_submission_time": "2024-12-31",
            "readiness_budget": 3000,
            "pre_positioning_budget": 4000,
            "early_action_budget": 3000,
            "total_people_targeted": 10000,
            "key_actors": [
                {
                    "partner": self.national_society.name,
                    "description": "Key actor 1 description",
                },
                {
                    "partner": self.country.name,
                    "description": "Key actor 1 description",
                },
            ],
            "is_worked_with_government": True,
            "worked_with_government_description": "Worked with government description",
            "is_technical_working_groups": True,
            "technical_working_group_title": "Technical working group title",
            "technical_working_groups_in_place_description": "Technical working groups in place description",
            "hazard_selection": "Flood",
            "exposed_element_and_vulnerability_factor": "Exposed elements and vulnerability factors",
            "prioritized_impact": "Prioritized impacts",
            "trigger_statement": "Triggering statement",
            "forecast_selection": "Rainfall forecast",
            "definition_and_justification_impact_level": "Definition and justification of impact levels",
            "identification_of_the_intervention_area": "Identification of the intervention areas",
            "early_action_selection_process": "Early action selection process",
            "evidence_base": "Evidence base",
            "usefulness_of_actions": "Usefulness of actions",
            "feasibility": "Feasibility text",
            "early_action_implementation_process": "Early action implementation process",
            "trigger_activation_system": "Trigger activation system",
            "selection_of_target_population": "Selection of target population",
            "stop_mechanism": "Stop mechanism",
            "meal": "meal description",
            "operational_administrative_capacity": "Operational and administrative capacity",
            "strategies_and_plans": "Strategies and plans",
            "advance_financial_capacity": "Advance financial capacity",
            # BUDGET DETAILS
            "budget_description": "Budget description",
            "readiness_cost_description": "Readiness cost description",
            "prepositioning_cost_description": "Prepositioning cost description",
            "early_action_cost_description": "Early action cost description",
            "eap_endorsement": "EAP endorsement text",
            "planned_operations": [
                {
                    "sector": PlannedOperation.Sector.SHELTER_SETTLEMENT_AND_HOUSING,
                    "people_targeted": 10000,
                    "budget_per_sector": 100000,
                    "indicators": [
                        {
                            "title": "indicator 1",
                            "target": 100,
                        },
                        {
                            "title": "indicator 2",
                            "target": 200,
                        },
                    ],
                    "early_action_activities": [
                        {
                            "activity": "early action activity",
                            "timeframe": TimeFrame.YEARS,
                            "activation_one": True,
                            "activation_two": False,
                            "time_value": [
                                YearsTimeFrameChoices.ONE_YEAR,
                                YearsTimeFrameChoices.TWO_YEARS,
                            ],
                        }
                    ],
                    "prepositioning_activities": [
                        {
                            "activity": "prepositioning activity",
                            "activation_one": True,
                            "activation_two": False,
                        }
                    ],
                    "readiness_activities": [
                        {
                            "activity": "readiness activity",
                            "timeframe": TimeFrame.YEARS,
                            "time_value": [YearsTimeFrameChoices.FIVE_YEARS],
                        }
                    ],
                }
            ],
            "enabling_approaches": [
                {
                    "approach": EnablingApproach.Approach.SECRETARIAT_SERVICES,
                    "budget_per_approach": 10000,
                    "indicators": [
                        {
                            "title": "indicator enable approach 1",
                            "target": 300,
                        },
                        {
                            "title": "indicator enable approach 2",
                            "target": 400,
                        },
                    ],
                    "early_action_activities": [
                        {
                            "activity": "early action activity",
                            "timeframe": TimeFrame.YEARS,
                            "activation_one": True,
                            "activation_two": False,
                            "time_value": [
                                YearsTimeFrameChoices.TWO_YEARS,
                                YearsTimeFrameChoices.THREE_YEARS,
                            ],
                        }
                    ],
                    "prepositioning_activities": [
                        {
                            "activity": "prepositioning activity",
                            "activation_one": True,
                            "activation_two": False,
                        }
                    ],
                    "readiness_activities": [
                        {
                            "activity": "readiness activity",
                            "timeframe": TimeFrame.YEARS,
                            "time_value": [
                                YearsTimeFrameChoices.FIVE_YEARS,
                                YearsTimeFrameChoices.TWO_YEARS,
                            ],
                        }
                    ],
                },
            ],
        }

        self.authenticate(self.country_admin)
        response = self.client.post(url, data, format="json")
        self.assertEqual(response.status_code, 201, response.data)

        self.assertEqual(
            response.data["eap_registration"],
            eap_registration.id,
        )
        self.assertEqual(
            eap_registration.get_eap_type_enum,
            EAPType.FULL_EAP,
        )
        self.assertFalse(
            response.data["is_locked"],
            "Newly created Full EAP should not be locked.",
        )

        # Check districts (Admin1) saved with their per-selection description
        self.assertEqual(len(response.data["districts"]), 1)
        self.assertEqual(response.data["districts"][0]["district"], district.id)
        self.assertEqual(response.data["districts"][0]["description"], "District description")

        # Check latest simplified EAP in registration
        eap_registration.refresh_from_db()
        self.assertEqual(
            eap_registration.latest_full_eap.id,
            response.data["id"],
        )

        # Cannot create Full EAP for the same EAP Registration again
        response = self.client.post(url, data, format="json")
        self.assertEqual(response.status_code, 400, response.data)

    def test_update_full_eap(self):
        # Create EAP Registration
        eap_registration = EAPRegistrationFactory.create(
            eap_type=EAPType.FULL_EAP,
            country=self.country,
            status=EAPStatus.UNDER_DEVELOPMENT,
            national_society=self.national_society,
            disaster_type=self.disaster_type,
            created_by=self.country_admin,
            modified_by=self.country_admin,
        )

        full_eap = FullEAPFactory.create(
            eap_registration=eap_registration,
            created_by=self.country_admin,
            modified_by=self.country_admin,
            budget_file=EAPFileFactory._create_file(
                created_by=self.country_admin,
                modified_by=self.country_admin,
            ),
        )

        url = f"/api/v2/full-eap/{full_eap.id}/"
        data = {
            "modified_at": datetime.now(),
            "total_budget": 20000,
            "key_actors": [
                {
                    "partner": self.national_society.name,
                    "description": "Key actor 1 description",
                },
                {
                    "partner": self.country.name,
                    "description": "Key actor 1 description",
                },
            ],
        }
        self.authenticate(self.root_user)
        response = self.client.patch(url, data, format="json")
        self.assertEqual(response.status_code, 200, response.data)

        self.assertIsNotNone(response.data["modified_by_details"])
        self.assertEqual(
            {
                response.data["total_budget"],
                response.data["modified_by_details"]["id"],
            },
            {
                data["total_budget"],
                self.root_user.id,
            },
        )


class TestSnapshotEAP(APITestCase):
    def setUp(self):
        super().setUp()
        self.country = CountryFactory.create(name="country1", iso3="EAP")
        self.national_society = CountryFactory.create(
            name="national_society1",
            iso3="NSC",
        )
        self.disaster_type = DisasterTypeFactory.create(name="disaster1")
        self.user = UserFactory.create()
        self.registration = EAPRegistrationFactory.create(
            country=self.country,
            national_society=self.national_society,
            disaster_type=self.disaster_type,
            created_by=self.user,
            modified_by=self.user,
        )

    def test_snapshot_full_eap(self):
        # Create M2M objects
        enabling_approach = EnablingApproachFactory.create(
            approach=EnablingApproach.Approach.SECRETARIAT_SERVICES,
            budget_per_approach=5000,
        )
        hazard_selection_image_1 = EAPFileFactory._create_file(
            created_by=self.user,
            modified_by=self.user,
        )
        hazard_selection_image_2 = EAPFileFactory._create_file(
            created_by=self.user,
            modified_by=self.user,
        )
        key_actor_1 = KeyActorFactory.create(
            partner=self.national_society.name,
            description="Key actor 1 description",
        )

        key_actor_2 = KeyActorFactory.create(
            partner=self.country.name,
            description="Key actor 1 description",
        )

        early_action_1 = EAPAction.objects.create(action="Early action 1")
        early_action_2 = EAPAction.objects.create(action="Early action 2")

        selected_district = Admin1.objects.create(
            district=DistrictFactory.create(country=self.country),
            description="District description",
        )

        planned_operation = PlannedOperationFactory.create(
            sector=PlannedOperation.Sector.SHELTER_SETTLEMENT_AND_HOUSING,
            people_targeted=5000,
            budget_per_sector=50000,
            readiness_activities=[
                OperationActivityFactory.create(
                    activity="Activity 1",
                    timeframe=TimeFrame.MONTHS,
                    time_value=[MonthsTimeFrameChoices.ONE_MONTH, MonthsTimeFrameChoices.FOUR_MONTHS],
                ).id,
            ],
            prepositioning_activities=[
                OperationActivityFactory.create(
                    activity="Activity 2",
                    timeframe=TimeFrame.MONTHS,
                    time_value=[MonthsTimeFrameChoices.TWO_MONTHS],
                ).id,
            ],
        )

        # Base instance
        original = FullEAPFactory.create(
            eap_registration=self.registration,
            total_budget=5000,
            budget_file=EAPFileFactory._create_file(
                created_by=self.user,
                modified_by=self.user,
            ),
            created_by=self.user,
            modified_by=self.user,
        )
        original.key_actors.add(key_actor_1, key_actor_2)
        original.enabling_approaches.add(enabling_approach)
        original.planned_operations.add(planned_operation)
        original.hazard_selection_files.add(hazard_selection_image_1, hazard_selection_image_2)
        original.early_actions.add(early_action_1, early_action_2)
        original.districts.add(selected_district)
        original.review_checklist_file = "eap/files/review-checklist.xlsx"
        original.save(update_fields=["review_checklist_file"])

        # Generate snapshot
        snapshot = original.generate_snapshot()

        # PK changed
        self.assertNotEqual(snapshot.pk, original.pk)

        # Check version
        self.assertEqual(snapshot.version, original.version + 1)

        # Fields copied
        self.assertEqual(
            {
                snapshot.total_budget,
                snapshot.eap_registration,
                snapshot.created_by,
                snapshot.modified_by,
                snapshot.budget_file,
            },
            {
                original.total_budget,
                original.eap_registration,
                original.created_by,
                original.modified_by,
                original.budget_file,
            },
        )

        # M2M deeply cloned on approach
        orig_approaches = list(original.enabling_approaches.all())
        snapshot_approaches = list(snapshot.enabling_approaches.all())
        self.assertEqual(len(orig_approaches), len(snapshot_approaches))

        self.assertNotEqual(orig_approaches[0].pk, snapshot)

        # M2M planned operations deeply cloned
        orig_operations = list(original.planned_operations.all())
        snapshot_operations = list(snapshot.planned_operations.all())
        self.assertEqual(len(orig_operations), len(snapshot_operations))
        self.assertNotEqual(orig_operations[0].pk, snapshot_operations[0].pk)

        self.assertEqual(
            orig_operations[0].sector,
            snapshot_operations[0].sector,
        )

        # M2M operation activities deeply cloned
        orig_readiness_activities = list(orig_operations[0].readiness_activities.all())
        snapshot_readiness_activities = list(snapshot_operations[0].readiness_activities.all())
        self.assertEqual(len(orig_readiness_activities), len(snapshot_readiness_activities))

        self.assertNotEqual(
            orig_readiness_activities[0].pk,
            snapshot_readiness_activities[0].pk,
        )
        self.assertEqual(
            orig_readiness_activities[0].activity,
            snapshot_readiness_activities[0].activity,
        )

        # M2M hazard selection images copied
        orig_hazard_images = list(original.hazard_selection_files.all())
        snapshot_hazard_images = list(snapshot.hazard_selection_files.all())
        self.assertEqual(len(orig_hazard_images), len(snapshot_hazard_images))
        self.assertEqual(
            orig_hazard_images[0].pk,
            snapshot_hazard_images[0].pk,
        )

        # M2M districts deeply cloned (each selection carries its own description)
        orig_districts = list(original.districts.order_by("id"))
        snapshot_districts = list(snapshot.districts.order_by("id"))
        self.assertEqual(len(orig_districts), len(snapshot_districts))
        self.assertNotEqual(orig_districts[0].pk, snapshot_districts[0].pk)
        self.assertEqual(
            orig_districts[0].district_id,
            snapshot_districts[0].district_id,
        )
        self.assertEqual(
            orig_districts[0].description,
            snapshot_districts[0].description,
        )

        # M2M Actors deeply cloned
        orig_actors = list(original.key_actors.order_by("id"))
        snapshot_actors = list(snapshot.key_actors.order_by("id"))
        self.assertEqual(len(orig_actors), len(snapshot_actors))
        self.assertNotEqual(orig_actors[0].pk, snapshot_actors[0].pk)
        self.assertEqual(
            orig_actors[0].partner,
            snapshot_actors[0].partner,
        )
        self.assertEqual(
            orig_actors[0].description,
            snapshot_actors[0].description,
        )

        # M2M early actions deeply cloned
        # NOTE: EAPAction has no default ordering, so order explicitly before comparing.
        orig_early_actions = list(original.early_actions.order_by("id"))
        snapshot_early_actions = list(snapshot.early_actions.order_by("id"))
        self.assertEqual(len(orig_early_actions), len(snapshot_early_actions))
        self.assertNotEqual(orig_early_actions[0].pk, snapshot_early_actions[0].pk)
        self.assertEqual(
            orig_early_actions[0].action,
            snapshot_early_actions[0].action,
        )

        # review_checklist_file is reset on new snapshot
        self.assertTrue(original.review_checklist_file)
        self.assertFalse(snapshot.review_checklist_file)

        # Assert previous_id for all M2M objects
        # NOTE: these M2Ms have no default ordering, so pair them by id rather than by
        # whatever order the database happens to return.
        for orig, snap in zip(original.key_actors.order_by("id"), snapshot.key_actors.order_by("id")):
            self.assertEqual(snap.previous_id, orig.pk)

        for orig, snap in zip(original.enabling_approaches.order_by("id"), snapshot.enabling_approaches.order_by("id")):
            self.assertEqual(snap.previous_id, orig.pk)

        for orig, snap in zip(original.early_actions.order_by("id"), snapshot.early_actions.order_by("id")):
            self.assertEqual(snap.previous_id, orig.pk)

        for orig, snap in zip(original.districts.order_by("id"), snapshot.districts.order_by("id")):
            self.assertEqual(snap.previous_id, orig.pk)

        for orig_op, snap_op in zip(original.planned_operations.order_by("id"), snapshot.planned_operations.order_by("id")):
            self.assertEqual(snap_op.previous_id, orig_op.pk)
            for orig_act, snap_act in zip(
                orig_op.readiness_activities.order_by("id"), snap_op.readiness_activities.order_by("id")
            ):
                self.assertEqual(snap_act.previous_id, orig_act.pk)


class EAPGlobalFileTestCase(APITestCase):
    def setUp(self):
        super().setUp()
        self.url = "/api/v2/eap/global-files/"

    def test_get_template_files_invalid_param(self):
        self.authenticate()
        response = self.client.get(f"{self.url}invalid_type/")
        self.assert_400(response)
        self.assertIn("detail", response.data)

    def test_get_budget_template(self):
        self.authenticate()
        response = self.client.get(f"{self.url}budget_template/")
        self.assert_200(response)
        self.assertIn("url", response.data)
        self.assertTrue(response.data["url"].endswith("files/eap/budget_template.xlsm"))

    def test_get_forecast_table_template(self):
        self.authenticate()
        response = self.client.get(f"{self.url}forecast_table/")
        self.assert_200(response)
        self.assertIn("url", response.data)
        self.assertTrue(response.data["url"].endswith("files/eap/forecasts_table.docx"))

    def test_get_theory_of_change_template(self):
        self.authenticate()
        response = self.client.get(f"{self.url}theory_of_change_table/")
        self.assert_200(response)
        self.assertIn("url", response.data)
        self.assertTrue(response.data["url"].endswith("files/eap/theory_of_change_table.docx"))

    def test_get_template_files_unauthenticated(self):
        response = self.client.get(f"{self.url}budget_template/")
        self.assert_401(response)


class EmailRecipientModelTest(APITestCase):
    def setUp(self):
        self.region = RegionFactory.create(
            name=2,
            label="Asia Pacific Test",
        )

    def test_valid_dref_anticipatory_without_region(self):
        obj = EmailRecipientFactory(
            title="Test Recipient",
            type=EmailRecipient.EmailType.DREF_ANTICIPATORY,
            region=None,
            email="test1@example.com",
        )
        obj.full_clean()  # should not raise

    def test_invalid_dref_anticipatory_with_region(self):
        obj = EmailRecipientFactory(
            title="Test Recipient",
            type=EmailRecipient.EmailType.DREF_ANTICIPATORY,
            region=self.region,
            email="test2@example.com",
        )
        with self.assertRaises(ValidationError):
            obj.full_clean()

    def test_valid_global_team_without_region(self):
        obj = EmailRecipientFactory(
            title="Test Recipient",
            type=EmailRecipient.EmailType.DREF_AA_GLOBAL_TEAM,
            region=None,
            email="test3@example.com",
        )
        obj.full_clean()

    def test_invalid_global_team_with_region(self):
        obj = EmailRecipientFactory(
            title="Test Recipient",
            type=EmailRecipient.EmailType.DREF_AA_GLOBAL_TEAM,
            region=self.region,
            email="test4@example.com",
        )
        with self.assertRaises(ValidationError):
            obj.full_clean()

    def test_valid_regional_coordinator_with_region(self):
        obj = EmailRecipientFactory(
            title="Test Recipient",
            type=EmailRecipient.EmailType.REGIONAL_COORDINATOR,
            region=self.region,
            email="test5@example.com",
        )
        obj.full_clean()

    def test_invalid_regional_coordinator_without_region(self):
        obj = EmailRecipientFactory.create(
            title="Test Recipient",
            type=EmailRecipient.EmailType.REGIONAL_COORDINATOR,
            region=None,
            email="test6@example.com",
        )
        with self.assertRaises(ValidationError):
            obj.full_clean()

    def test_unique_constraint(self):
        EmailRecipientFactory.create(
            title="Test Recipient",
            type=EmailRecipient.EmailType.DREF_ANTICIPATORY,
            email="duplicate@example.com",
        )

        duplicate = EmailRecipient(
            title="Test Recipient 2",
            type=EmailRecipient.EmailType.DREF_ANTICIPATORY,
            email="duplicate@example.com",
        )

        # full_clean won't catch DB constraint, so test save
        with self.assertRaises(IntegrityError):
            duplicate.save()


class EAPVisibilityTestCase(APITestCase):
    """A user only sees and edits the EAPs of their own National Society."""

    def setUp(self):
        super().setUp()
        self.region_1 = RegionFactory.create(name=RegionName.ASIA_PACIFIC)
        self.region_2 = RegionFactory.create(name=RegionName.EUROPE)

        self.ns_1 = CountryFactory.create(name="ns-1", iso3="NS1", iso="N1", region=self.region_1)
        self.ns_2 = CountryFactory.create(name="ns-2", iso3="NS2", iso="N2", region=self.region_2)
        self.disaster_type = DisasterTypeFactory.create(name="disaster1")

        management.call_command("make_permissions")

        self.ns_1_admin = self._create_admin("country_admin_%s" % self.ns_1.id, "%s Admins" % self.ns_1.name)
        self.ns_2_admin = self._create_admin("country_admin_%s" % self.ns_2.id, "%s Admins" % self.ns_2.name)
        self.region_1_admin = self._create_admin("region_admin_%s" % self.region_1.id, "%s Regional Admins" % self.region_1.name)

        # NOTE: self.ifrc_user from the base test case is a superuser, so use a plain user
        # holding only the ifrc_admin permission to cover the non-superuser path.
        self.ifrc_admin = UserFactory.create()
        self.ifrc_admin.user_permissions.add(Permission.objects.get(codename="ifrc_admin"))

        self.shared_user = UserFactory.create()
        self.outsider = UserFactory.create()

        self.eap_1 = self._create_eap(self.ns_1, self.ns_1_admin)
        self.eap_2 = self._create_eap(self.ns_2, self.ns_2_admin)
        self.eap_1.users.add(self.shared_user)

    def _create_admin(self, codename, group_name):
        user = UserFactory.create()
        user.user_permissions.add(Permission.objects.filter(codename=codename).first())
        user.groups.add(Group.objects.filter(name=group_name).first())
        return user

    def _create_eap(self, national_society, created_by):
        return EAPRegistrationFactory.create(
            country=national_society,
            national_society=national_society,
            disaster_type=self.disaster_type,
            eap_type=EAPType.SIMPLIFIED_EAP,
            created_by=created_by,
            modified_by=created_by,
        )

    def _list_ids(self, user, url="/api/v2/eap-registration/"):
        self.authenticate(user)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200, response.data)
        return {result["id"] for result in response.data["results"]}

    def test_registration_visibility_per_role(self):
        both = {self.eap_1.id, self.eap_2.id}
        for user, expected in [
            (self.ns_1_admin, {self.eap_1.id}),
            (self.ns_2_admin, {self.eap_2.id}),
            (self.region_1_admin, {self.eap_1.id}),
            (self.shared_user, {self.eap_1.id}),
            (self.outsider, set()),
            (self.ifrc_admin, both),
            (self.root_user, both),
        ]:
            with self.subTest(user=user.id):
                self.assertEqual(self._list_ids(user), expected)

        # Out of scope means 404, not 403, so ids cannot be probed
        self.authenticate(self.ns_2_admin)
        self.assertEqual(self.client.get(f"/api/v2/eap-registration/{self.eap_1.id}/").status_code, 404)

        # active-eap is not scoped: approved/active EAPs are visible to every authenticated user
        EAPRegistration.objects.filter(id__in=both).update(status=EAPStatus.PROJECT_AGREEMENT_SIGNED)
        self.assertEqual(self._list_ids(self.ns_1_admin, "/api/v2/active-eap/"), both)
        self.assertEqual(self._list_ids(self.outsider, "/api/v2/active-eap/"), both)

    def test_application_visibility_follows_registration(self):
        simplified_eap = SimplifiedEAPFactory.create(
            eap_registration=self.eap_1,
            created_by=self.ns_1_admin,
            modified_by=self.ns_1_admin,
            budget_file=EAPFileFactory._create_file(created_by=self.ns_1_admin, modified_by=self.ns_1_admin),
        )
        FullEAPFactory.create(
            eap_registration=self.eap_2,
            created_by=self.ns_2_admin,
            modified_by=self.ns_2_admin,
            budget_file=EAPFileFactory._create_file(created_by=self.ns_2_admin, modified_by=self.ns_2_admin),
        )

        self.assertEqual(self._list_ids(self.shared_user, "/api/v2/simplified-eap/"), {simplified_eap.id})
        self.assertEqual(self._list_ids(self.shared_user, "/api/v2/full-eap/"), set())

        self.authenticate(self.ns_2_admin)
        self.assertEqual(self.client.get(f"/api/v2/simplified-eap/{simplified_eap.id}/").status_code, 404)

    def test_creator_and_shared_user_can_update(self):
        url = f"/api/v2/eap-registration/{self.eap_1.id}/"

        self.authenticate(self.shared_user)
        response = self.client.patch(url, {"disaster_sub_type": "by shared"}, format="json")
        self.assertEqual(response.status_code, 200, response.data)

        # The creator keeps access even once their country admin group is revoked
        self.ns_1_admin.groups.clear()
        self.ns_1_admin.user_permissions.clear()
        self.authenticate(self.ns_1_admin)
        response = self.client.patch(url, {"disaster_sub_type": "by creator"}, format="json")
        self.assertEqual(response.status_code, 200, response.data)

        self.authenticate(self.outsider)
        response = self.client.patch(url, {"disaster_sub_type": "nope"}, format="json")
        self.assertEqual(response.status_code, 404, response.data)

        self.eap_1.refresh_from_db()
        self.assertEqual(self.eap_1.disaster_sub_type, "by creator")

    def test_submit_for_review_allows_everyone_with_write_access(self):
        # NOTE: Both "submit for review" transitions share this check. They used to differ -
        # the resubmit path omitted region admins, so the same person could submit a new EAP
        # but not resubmit it after IFRC comments.
        for user, expected in [
            (self.ns_1_admin, True),
            (self.region_1_admin, True),
            (self.shared_user, True),
            (self.ifrc_admin, True),
            (self.root_user, True),
            (self.ns_2_admin, False),
            (self.outsider, False),
        ]:
            with self.subTest(user=user.id):
                self.assertIs(has_submit_permission(user, self.eap_1), expected)

    @mock.patch("eap.serializers.send_eap_share_email.delay")
    def test_share_requires_access(self, send_eap_share_email):
        url = f"/api/v2/eap-registration/{self.eap_1.id}/share/"
        data = {"users": [self.outsider.id]}

        for user in [self.outsider, self.ns_2_admin]:
            with self.subTest(user=user.id):
                self.authenticate(user)
                response = self.client.post(url, data, format="json")
                self.assertEqual(response.status_code, 404, response.data)
        self.assertFalse(self.eap_1.users.filter(id=self.outsider.id).exists())

        for user in [self.shared_user, self.region_1_admin, self.ifrc_admin]:
            with self.subTest(user=user.id):
                self.authenticate(user)
                response = self.client.post(url, data, format="json")
                self.assertEqual(response.status_code, 200, response.data)

    def test_creating_application_requires_access(self):
        # NOTE: has_object_permission is not called on create, and creating an application locks
        # the registration, so an unauthorised create would brick the National Society's EAP.
        data = {
            "eap_registration": self.eap_1.id,
            "national_society_contact_name": "Name",
            "national_society_contact_title": "Title",
            "national_society_contact_email": "contact@example.com",
            "seap_timeframe": 1,
            "potential_risks": [],
            "early_actions": [],
        }

        for user in [self.outsider, self.ns_2_admin]:
            with self.subTest(user=user.id):
                self.authenticate(user)
                response = self.client.post("/api/v2/simplified-eap/", data, format="json")
                self.assertEqual(response.status_code, 403, response.data)

        self.assertFalse(SimplifiedEAP.objects.filter(eap_registration=self.eap_1).exists())

        self.authenticate(self.ns_1_admin)
        response = self.client.post("/api/v2/simplified-eap/", data, format="json")
        self.assertEqual(response.status_code, 201, response.data)
