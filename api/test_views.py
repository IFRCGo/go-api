import datetime
import os
import re
import uuid
from datetime import timedelta
from unittest.mock import patch

import pytest
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_datetime

import api.models as models
from api.factories.country import CountryFactory
from api.factories.disaster_type import DisasterTypeFactory
from api.factories.event import (
    AppealFactory,
    AppealType,
    EventContactFactory,
    EventFactory,
    EventFeaturedDocumentFactory,
    EventLinkFactory,
)
from api.factories.field_report import FieldReportFactory
from api.factories.region import RegionFactory
from api.models import AppealStatus, EventStage, Profile, VisibilityChoices
from deployments.factories.user import UserFactory
from dref.factories.dref import (
    DrefFactory,
    DrefFinalReportFactory,
    DrefOperationalUpdateFactory,
    DrefSummaryFactory,
    IdentifiedNeedFactory,
)
from dref.models import Dref, DrefFile, DrefSummary
from main import error_codes
from main.test_case import APITestCase
from per.factories import OpsLearningFactory
from registrations.models import Pending


@pytest.mark.skipif(
    os.getenv("DJANGO_DEBUG", "false").lower() == "true",
    reason="Works only on Staging and Production where Power BI is configured",
)
class AuthPowerBITest(APITestCase):
    def setUp(self):
        self.url = reverse("auth_power_bi")

    def test_not_authenticated_returns_401(self):
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, 401)
        self.assertIn("error_code", resp.json())

    def test_authenticated_returns_ok(self):
        user = User.objects.create_user(username="alice", password="pass1234")
        # self.client.login(username="alice", password="pass1234")  # session auth, if needed in the future
        # Use token authentication instead of session auth
        self.authenticate(user=user)
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data.get("detail"), "ok")
        self.assertEqual(data.get("user"), user.username)

    def test_authenticated_returns_mock_values_shape(self):
        user = User.objects.create_user(username="bob", password="pass1234")
        self.assertEqual("bob", user.username)
        # Use token authentication instead of session auth
        self.authenticate(user=user)

        # Force mock path regardless of settings by returning no MI token
        with patch("api.views._pbi_token_via_managed_identity", return_value=None):
            resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, 200)
        data = resp.json()

        # embed_token: 16 hex chars
        self.assertIsInstance(data.get("embed_token"), str)
        self.assertTrue(re.fullmatch(r"[0-9a-f]{16}", data["embed_token"]))
        # embed_url: 10-char random string
        self.assertIsInstance(data.get("embed_url"), str)
        self.assertEqual(len(data["embed_url"]), 10)
        # report_id: positive int
        self.assertIsInstance(data.get("report_id"), int)
        self.assertGreater(data["report_id"], 0)

    def test_authenticated_powerbi_values_when_configured(self):
        user = User.objects.create_user(username="carol", password="pass1234")
        self.assertEqual("carol", user.username)
        # Use token authentication instead of session auth
        self.authenticate(user=user)

        expected = {
            "embed_url": "https://app.powerbi.com/reportEmbed?reportId=rep-123",
            "report_id": "rep-123",
            "embed_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9",  # dummy string
            "expires_at": "2099-01-01T00:00:00Z",
        }

        with override_settings(POWERBI_WORKSPACE_ID="ws-abc"):
            with (
                patch("api.views._pbi_token_via_managed_identity", return_value="access-token") as p_token,
                patch(
                    "api.views._pbi_get_embed_info",
                    return_value=(expected["embed_url"], expected["report_id"], expected["embed_token"], expected["expires_at"]),
                ) as p_info,
            ):
                # Pass report_id via query parameter per new behavior
                resp = self.client.get(f"{self.url}?report_id={expected['report_id']}")

        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data.get("embed_url"), expected["embed_url"])
        self.assertEqual(data.get("report_id"), expected["report_id"])
        self.assertEqual(data.get("embed_token"), expected["embed_token"])
        self.assertEqual(data.get("user"), "carol")
        # helpers were called
        p_token.assert_called_once()
        p_info.assert_called_once_with("access-token", "ws-abc", expected["report_id"])


class SecureFileFieldTest(APITestCase):
    def is_valid_uuid(self, uuid_to_test):
        try:
            # Validate if the directory name is a valid UUID (hex)
            uuid_obj = uuid.UUID(uuid_to_test, version=4)
        except ValueError:
            return False
        return uuid_obj.hex == uuid_to_test

    def test_filefield_uuid_directory_and_filename(self):
        # Mocking a file upload with SimpleUploadedFile
        original_filename = "test_file.txt"
        mock_file = SimpleUploadedFile(original_filename, b"file_content", content_type="text/plain")
        # Create an instance of MyModel and save it with the mocked file
        instance = DrefFile.objects.create(file=mock_file)
        # Check the uploaded file name
        uploaded_file_name = instance.file.name
        # Example output: uploads/5f9d54c8b5a34d3e8fdc4e4f43e2f82a/test_file.txt

        # Extract UUID directory part and filename part
        directory_name, file_name = uploaded_file_name.split("/")[-2:]
        # Check that the directory name is a valid UUID (hexadecimal)
        self.assertTrue(self.is_valid_uuid(directory_name))
        # Check that the file name retains the original name
        self.assertEqual(file_name, original_filename)


class GuestUserPermissionTest(APITestCase):
    def setUp(self):
        # Create guest user
        self.guest_user = User.objects.create(username="guest")
        guest_profile = Profile.objects.get(user=self.guest_user)
        guest_profile.limit_access_to_guest = True
        guest_profile.save()

        # Create go user
        self.go_user = User.objects.create(username="go-user", is_superuser=True, is_staff=True)
        go_user_profile = Profile.objects.get(user=self.go_user)
        go_user_profile.limit_access_to_guest = False
        go_user_profile.save()

        # Create public field reports
        event_pub = EventFactory.create(visibility=VisibilityChoices.PUBLIC, parent_event=None)
        self.public_field_report = FieldReportFactory.create(event=event_pub, visibility=VisibilityChoices.PUBLIC)
        FieldReportFactory.create_batch(3, event=event_pub, visibility=VisibilityChoices.PUBLIC)
        # Create non-public field reports
        event_non_pub = EventFactory.create(visibility=VisibilityChoices.IFRC, parent_event=None)
        FieldReportFactory.create_batch(5, event=event_non_pub, visibility=VisibilityChoices.IFRC)

        self.ops_learning = OpsLearningFactory.create(is_validated=True)

    def test_guest_user_permission(self):
        body = {}
        id = 1  # NOTE: id is used just to test api that requires id, it doesnot indicate real id. It can be any number.
        field_report_id = self.public_field_report.id
        ops_learning_id = self.ops_learning.id

        guest_apis = [
            "/api/v2/add_subscription/",
            "/api/v2/del_subscription/",
            "/api/v2/external-token/",
        ]
        guest_get_apis = [
            "/api/v2/user/me/",
            "/api/v2/field-report/",
            f"/api/v2/field-report/{field_report_id}/",
            "/api/v2/language/",
            f"/api/v2/language/{id}/",
            "/api/v2/event/",
            "/api/v2/ops-learning/",
            f"/api/v2/ops-learning/{ops_learning_id}/",
        ]

        go_post_apis = [
            "/api/v2/dref/",
            "/api/v2/dref-final-report/",
            f"/api/v2/dref-final-report/{id}/approve/",
            "/api/v2/dref-op-update/",
            f"/api/v2/dref-op-update/{id}/approve/",
            "/api/v2/dref-share/",
            f"/api/v2/dref/{id}/approve/",
            "/api/v2/flash-update/",
            "/api/v2/flash-update-file/multiple/",
            "/api/v2/local-units/",
            f"/api/v2/local-units/{id}/validate/",
            "/api/v2/pdf-export/",
            "/api/v2/per-assessment/",
            "/api/v2/per-document-upload/",
            "/api/v2/per-file/multiple/",
            "/api/v2/per-prioritization/",
            "/api/v2/per-work-plan/",
            "/api/v2/ops-learning/",
            "/api/v2/project/",
            "/api/v2/dref-files/",
            "/api/v2/dref-files/multiple/",
            "/api/v2/field-report/",
            "/api/v2/flash-update-file/",
            "/api/v2/per-file/",
            "/api/v2/share-flash-update/",
            "/api/v2/add_cronjob_log/",
            "/api/v2/profile/",
            "/api/v2/subscription/",
            "/api/v2/user/",
        ]

        get_apis = [
            "/api/v2/dref/",
            "/api/v2/dref-files/",
            "/api/v2/dref-final-report/",
            f"/api/v2/dref-final-report/{id}/",
            "/api/v2/dref-op-update/",
            f"/api/v2/dref/{id}/",
            "/api/v2/flash-update/",
            "/api/v2/flash-update-file/",
            f"/api/v2/flash-update/{id}/",
            "/api/v2/local-units/",
            f"/api/v2/local-units/{id}/",
            f"/api/v2/pdf-export/{id}/",
            "/api/v2/per-assessment/",
            f"/api/v2/per-assessment/{id}/",
            "/api/v2/per-document-upload/",
            f"/api/v2/per-document-upload/{id}/",
            "/api/v2/per-file/",
            "/api/v2/per-overview/",
            f"/api/v2/per-overview/{id}/",
            "/api/v2/per-prioritization/",
            f"/api/v2/per-prioritization/{id}/",
            "/api/v2/per-work-plan/",
            f"/api/v2/per-work-plan/{id}/",
            "/api/v2/profile/",
            f"/api/v2/profile/{id}/",
            f"/api/v2/share-flash-update/{id}/",
            "/api/v2/subscription/",
            f"/api/v2/subscription/{id}/",
            "/api/v2/users/",
            f"/api/v2/users/{id}/",
            "/api/v2/per-stats/",
            "/api/v2/per-options/",
            "/api/v2/per-process-status/",
            "/api/v2/aggregated-per-process-status/",
            "/api/v2/completed-dref/",
            "/api/v2/active-dref/",
            "/api/v2/dref-share-user/",
            "/api/v2/personnel_deployment/",
            f"/api/v2/delegation-office/{id}/",
            # Exports
            f"/api/v2/export-flash-update/{1}/",
        ]

        # NOTE: With custom Content Negotiation: Look for main.utils.SpreadSheetContentNegotiation
        get_custom_negotiation_apis = [
            f"/api/v2/export-per/{1}/",
        ]

        go_post_apis_req_additional_perm = [
            "/api/v2/per-overview/",
            f"/api/v2/user/{id}/accepted_license_terms/",
        ]

        def _success_check(response):  # NOTE: Only handles json responses
            self.assertNotIn(response.status_code, [401, 403], response.content)
            self.assertNotIn(response.json().get("error_code"), [401, 403], response.content)

        def _failure_check(response, check_json_error_code=True):
            self.assertIn(response.status_code, [401, 403], response.content)
            if check_json_error_code:
                self.assertIn(response.json()["error_code"], [401, 403], response.content)

        # check for unauthenticated user
        # Unauthenticated user should be able to view public field reports
        field_report_pub_response = self.client.get("/api/v2/field-report/")
        _success_check(field_report_pub_response)
        self.assertEqual(len(field_report_pub_response.json()["results"]), 4)

        # Unauthenticated user should be not be able to do post operations in field reports
        field_report_pub_response = self.client.post("/api/v2/field-report/", json=body)
        _failure_check(field_report_pub_response, check_json_error_code=False)

        # Unauthenticated user should be able to view public events
        event_pub_response = self.client.get("/api/v2/event/")
        _success_check(event_pub_response)
        self.assertEqual(len(event_pub_response.json()["results"]), 1)

        # Unauthenticated user should be able to view operational learning
        ops_learning_response = self.client.get("/api/v2/ops-learning/")
        _success_check(ops_learning_response)

        # Unauthenticated user should not be able to do post operations in operational learning
        ops_learning_response = self.client.post("/api/v2/ops-learning/", json=body)
        _failure_check(ops_learning_response, check_json_error_code=False)

        # authenticate guest user
        self.authenticate(user=self.guest_user)

        for api_url in get_custom_negotiation_apis:
            headers = {
                "Accept": "text/html",
            }
            response = self.client.get(api_url, headers=headers, stream=True)
            _failure_check(response, check_json_error_code=False)

        # # Guest user should not be able to access get apis that requires IsAuthenticated permission
        for api_url in get_apis:
            response = self.client.get(api_url)
            _failure_check(response)

        # # Guest user should not be able to hit post apis.
        for api_url in go_post_apis + go_post_apis_req_additional_perm:
            response = self.client.post(api_url, json=body)
            _failure_check(response)

        # Guest user should be able to access guest post apis
        for api_url in guest_apis:
            response = self.client.post(api_url, json=body)
            _success_check(response)

        # Guest user should be able to access guest get apis
        for api_url in guest_get_apis:
            response = self.client.get(api_url)
            _success_check(response)

        # Guest user should be able to view only public field reports
        field_report_pub_response = self.client.get("/api/v2/field-report/")
        _success_check(field_report_pub_response)
        self.assertEqual(len(field_report_pub_response.json()["results"]), 4)

        # Guest user should be able to view public events
        event_pub_response = self.client.get("/api/v2/event/")
        _success_check(event_pub_response)
        self.assertEqual(len(event_pub_response.json()["results"]), 1)

        # authenticate ifrc go user
        # Go user should be able to access go_post_apis
        self.authenticate(user=self.go_user)
        for api_url in go_post_apis:
            response = self.client.post(api_url, json=body)
            _success_check(response)

        for api_url in get_apis:
            response = self.client.get(api_url)
            _success_check(response)

        # Go user should be able to view both public + non-public field reports
        field_report_response = self.client.get("/api/v2/field-report/")
        _success_check(field_report_response)
        self.assertEqual(len(field_report_response.json()["results"]), 9)

        # Go user should be able to view both public + non-pubic events
        event_response = self.client.get("/api/v2/event/")
        _success_check(event_response)
        self.assertEqual(len(event_response.json()["results"]), 2)


class AuthTokenTest(APITestCase):
    def setUp(self):
        user = User.objects.create(username="jo")
        user.set_password("12345678")
        user.save()

    def test_get_auth(self):
        body = {
            "username": "jo",
            "password": "12345678",
        }
        headers = {"CONTENT_TYPE": "application/json"}
        response = self.client.post("/get_auth_token", body, format="json", headers=headers).json()
        self.assertIsNotNone(response.get("token"))
        self.assertIsNotNone(response.get("expires"))

    def test_get_auth_deactivated_user(self):
        user = User.objects.create(username="deactivated", email="deactivated@example.com", is_active=False)
        user.set_password("12345678")
        user.save()

        headers = {"CONTENT_TYPE": "application/json"}

        # Correct credentials, but the account is deactivated.
        response = self.client.post(
            "/get_auth_token",
            {"username": "deactivated", "password": "12345678"},
            format="json",
            headers=headers,
        )
        self.assertEqual(response.status_code, 400)
        data = response.json()
        self.assertEqual(data.get("error_code"), error_codes.USER_DEACTIVATED)
        self.assertIn("deactivated", data.get("error_message"))

        # Works with the email too.
        response = self.client.post(
            "/get_auth_token",
            {"username": "deactivated@example.com", "password": "12345678"},
            format="json",
            headers=headers,
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json().get("error_code"), error_codes.USER_DEACTIVATED)

        # Wrong password on a deactivated account should still look like a generic failure.
        response = self.client.post(
            "/get_auth_token",
            {"username": "deactivated", "password": "wrong-password"},
            format="json",
            headers=headers,
        )
        self.assertEqual(response.status_code, 400)
        self.assertIsNone(response.json().get("error_code"))

    def test_get_auth_pending_user(self):
        user = User.objects.create(username="pending", email="pending@example.com", is_active=False)
        user.set_password("12345678")
        user.save()
        pending = Pending.objects.create(user=user, token="a" * 32)

        headers = {"CONTENT_TYPE": "application/json"}
        body = {"username": "pending", "password": "12345678"}

        response = self.client.post("/get_auth_token", body, format="json", headers=headers)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json().get("error_code"), error_codes.USER_EMAIL_NOT_VERIFIED)

        pending.email_verified = True
        pending.save()
        response = self.client.post("/get_auth_token", body, format="json", headers=headers)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json().get("error_code"), error_codes.USER_PENDING_APPROVAL)


class CountryKeyFigureApiTest(APITestCase):

    def test_country_key_figure_list(self):
        country = CountryFactory()
        models.CountryKeyFigure.objects.create(
            country=country, figure="10", deck="deck", source="source", visibility=VisibilityChoices.PUBLIC
        )
        resp = self.client.get("/api/v2/country_key_figure/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["results"][0]["country"], country.id)


class EventApiTest(APITestCase):

    def test_event_featured_document_api(self):
        event = EventFactory()
        EventFeaturedDocumentFactory.create_batch(5, event=event)
        resp = self.client.get(f"/api/v2/event/{event.id}/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.json()["featured_documents"]), 5)

    def test_event_link_api(self):
        event = EventFactory()
        EventLinkFactory.create_batch(5, event=event)
        resp = self.client.get(f"/api/v2/event/{event.id}/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.json()["links"]), 5)


class EventOrderingTestCase(APITestCase):
    """
    /api/v2/event/ must return a deterministic order even when the requested
    ordering column is empty or duplicated across rows.
    """

    def test_requested_ordering_falls_back_to_disaster_start_date_and_id_on_ties(self):
        # All 3 share num_affected=None, so the requested ordering alone can't
        # disambiguate them; the (-disaster_start_date, id) fallback should.
        e1 = EventFactory.create(num_affected=None, disaster_start_date="2024-01-01", parent_event=None)
        e2 = EventFactory.create(num_affected=None, disaster_start_date="2024-03-01", parent_event=None)
        e3 = EventFactory.create(num_affected=None, disaster_start_date="2024-02-01", parent_event=None)

        response = self.client.get("/api/v2/event/?ordering=num_affected&limit=10")
        self.assertEqual(response.status_code, 200)

        ids = [item["id"] for item in response.data["results"]]
        relevant_ids = [i for i in ids if i in {e1.id, e2.id, e3.id}]
        self.assertEqual(relevant_ids, [e2.id, e3.id, e1.id])

    def test_ordering_is_deterministic_without_an_explicit_ordering_param(self):
        e1 = EventFactory.create(disaster_start_date="2024-01-01", parent_event=None)
        e2 = EventFactory.create(disaster_start_date="2024-03-01", parent_event=None)

        response = self.client.get("/api/v2/event/?limit=10")
        self.assertEqual(response.status_code, 200)

        ids = [item["id"] for item in response.data["results"]]
        self.assertLess(ids.index(e2.id), ids.index(e1.id))


class SituationReportTypeTest(APITestCase):

    fixtures = ["DisasterTypes"]

    def test_sit_rep_types(self):
        type1 = models.SituationReportType.objects.create(type="Lyric")
        type2 = models.SituationReportType.objects.create(type="Epic")
        dtype1 = models.DisasterType.objects.get(pk=1)
        event1 = models.Event.objects.create(name="disaster1", summary="test disaster1", dtype=dtype1)

        models.SituationReport.objects.create(name="test1", event=event1, type=type1, visibility=3)
        models.SituationReport.objects.create(name="test2", event=event1, type=type2, visibility=3)
        models.SituationReport.objects.create(name="test3", event=event1, type=type2, visibility=3)

        # Filter by event
        response = self.client.get("/api/v2/situation_report/?limit=100&event=%s" % event1.id)
        self.assertEqual(response.status_code, 200)
        count = response.json()["count"]
        self.assertEqual(count, 3)

        # Filter by event and type
        response = self.client.get("/api/v2/situation_report/?limit=100&event=%s&type=%s" % (event1.id, type2.id))
        self.assertEqual(response.status_code, 200)
        count = response.json()["count"]
        self.assertEqual(count, 2)


class FieldReportTest(APITestCase):

    fixtures = ["DisasterTypes", "Actions"]

    def test_create_and_update(self):
        user = UserFactory(username="jo")
        region = models.Region.objects.create(name=1)
        country1 = models.Country.objects.create(name="abc", region=region)
        country2 = models.Country.objects.create(name="xyz")
        source1 = models.SourceType.objects.create(name="source1")
        source2 = models.SourceType.objects.create(name="source2")
        body = {
            "countries": [country1.id, country2.id],
            "dtype": 7,
            "title": "test",
            "description": "this is a test description",
            "bulletin": "3",
            "num_assisted": 100,
            "visibility": models.VisibilityChoices.IFRC,
            "sources": [
                {"stype": source1.id, "spec": "A source"},
                {"stype": source2.id, "spec": "Another source"},
            ],
            "actions_taken": [
                {"organization": "NTLS", "summary": "actions taken", "actions": ["37", "30", "39"]},
            ],
            "dref": "2",
            "appeal": "1",
            "contacts": [{"ctype": "Originator", "name": "jo", "title": "head", "email": "123"}],
            "user": user.id,
        }
        self.client.force_authenticate(user=user)
        response = self.client.post("/api/v2/field-report/", body, format="json").json()
        old_respone_id = response["id"]
        created = models.FieldReport.objects.get(pk=old_respone_id)

        self.assertEqual(created.countries.count(), 2)
        # one region attached automatically
        self.assertEqual(created.regions.count(), 1)

        self.assertEqual(created.sources.count(), 2)
        source_types = list([source.stype.name for source in created.sources.all()])
        self.assertTrue("source1" in source_types)
        self.assertTrue("source2" in source_types)

        self.assertEqual(created.actions_taken.count(), 1)
        actions = list([action.id for action in created.actions_taken.first().actions.all()])
        self.assertTrue(37 in actions)
        self.assertTrue(30 in actions)
        self.assertTrue(39 in actions)

        self.assertEqual(created.contacts.count(), 1)
        self.assertEqual(created.visibility, models.VisibilityChoices.IFRC)
        self.assertEqual(created.dtype.id, 7)
        self.assertEqual(created.title, "test")
        # Translated field test
        self.assertEqual(created.title_en, "test")

        # created an emergency automatically
        self.assertEqual(created.event.name, response["summary"])
        # event_pk = created.event.id

        # body['countries'] = [country2.id]
        # body['summary'] = 'test [updated]'
        # body['sources'] = [
        #     {'stype': source1.id, 'spec': 'something'},
        #     {'stype': source2.id, 'spec': 'other'},
        # ]
        # body['actions_taken'] = []
        # body['visibility'] = models.VisibilityChoices.PUBLIC
        # self.client.force_authenticate(user=user)
        # response = self.client.patch(f'/api/v2/field-report/{old_respone_id}/', body)
        # print(response.content)
        # updated = models.FieldReport.objects.get(pk=old_respone_id)

        # self.assertEqual(updated.countries.count(), 1)
        # self.assertEqual(updated.countries.first().name, 'xyz')
        # # region automatically removed
        # self.assertEqual(updated.regions.count(), 0)

        # self.assertEqual(updated.sources.count(), 2)
        # source_types = list([source.stype.name for source in updated.sources.all()])
        # self.assertTrue('Vanilla' in source_types)
        # self.assertTrue('Chocolate' in source_types)

        # self.assertEqual(updated.actions_taken.count(), 0)
        # self.assertEqual(updated.contacts.count(), 1)
        # self.assertEqual(updated.visibility, models.VisibilityChoices.PUBLIC)
        # # emergency still attached
        # self.assertEqual(updated.event.id, event_pk)
        # # Translated field test
        # # (Since with with self.capture_on_commit_callbacks(execute=True) is not used so translation has not been triggered)
        # self.assertEqual(updated.summary_en, 'test [updated]')
        # self.assertEqual(updated.description_en, 'this is a test description')
        # self.assertEqual(updated.summary_es, '')  # This has been reset
        # self.assertEqual(
        #     updated.description_es,
        #     self.aws_translator._fake_translation('this is a test description', 'es', 'en'),
        # )  # This has not been reset

        # body['summary'] = 'test [updated again]'
        # with self.capture_on_commit_callbacks(execute=True):
        #     response = self.client.put(f'/api/v2/update_field_report/{created.id}/', body, format='json').json()
        # updated = models.FieldReport.objects.get(pk=response['id'])
        # self.assertEqual(updated.summary_en, 'test [updated again]')
        # self.assertEqual(
        #     updated.summary_es,
        #     self.aws_translator._fake_translation('test [updated again]', 'es', 'en'),
        # )

        # # Check with GET (with different accept-language)
        # for lang, _ in settings.LANGUAGES:
        #     response = self.client.get(f'/api/v2/field_report/{created.id}/', HTTP_ACCEPT_LANGUAGE=lang)
        #     self.assert_200(response)
        #     self.assertEqual(
        #         response.json()['summary'],
        #         self.aws_translator._fake_translation(body['summary'], lang, 'en') if lang != 'en' else body['summary'],
        #     )


class FieldReportEventCreationTest(APITestCase):

    def setUp(self):
        self.user = UserFactory()
        self.region = RegionFactory.create(name=1)
        self.country1 = CountryFactory(name="test abc", region=self.region)
        self.country2 = CountryFactory(name="test xyz", region=self.region)
        self.disaster_type = DisasterTypeFactory.create(name="disaster 1")
        self.url = "/api/v2/field-report/"

    # Test 1 without external source
    def test_event_creation(self):
        data = {
            "countries": [self.country1.id, self.country2.id],
            "dtype": self.disaster_type.id,
            "summary": "test",
            "description": "this is a test description",
            "num_assisted": 100,
            "visibility": 2,
        }
        self.client.force_authenticate(self.user)
        response = self.client.post(
            self.url,
            data=data,
            format="json",
        )
        self.assert_201(response)
        field_report_id = response.data["id"]

        field_report = models.FieldReport.objects.get(id=field_report_id)
        self.assertIsNotNone(field_report.event)

        event = field_report.event
        self.assertEqual(event.name, field_report.summary)
        self.assertEqual(event.dtype, field_report.dtype)
        self.assertTrue(event.auto_generated)

        self.assertIn(self.country1, event.countries.all())
        self.assertIn(self.country2, event.countries.all())
        self.assertIn(self.region, event.regions.all())

        self.assertIsNone(event.auto_generated_external_source)
        self.assertIsNone(event.auto_generated_external_source_id)

    # Test with external source
    def test_event_creation_with_external_source(self):

        external_source_id = str(uuid.uuid4())
        data = {
            "countries": [self.country1.id, self.country2.id],
            "dtype": self.disaster_type.id,
            "summary": "test",
            "description": "this is a test description",
            "num_assisted": 100,
            "visibility": 2,
            "external_source": "mrcs",
            "external_source_id": external_source_id,
        }
        self.client.force_authenticate(self.user)
        response = self.client.post(
            self.url,
            data=data,
            format="json",
        )
        self.assert_201(response)
        field_report_id = response.data["id"]
        field_report = models.FieldReport.objects.get(id=field_report_id)

        self.assertIsNotNone(field_report.event)

        event = field_report.event
        self.assertEqual(event.name, field_report.summary)
        self.assertTrue(event.auto_generated)

        self.assertEqual(event.auto_generated_external_source, "mrcs")
        self.assertEqual(event.auto_generated_external_source_id, external_source_id)

        self.assertIn(self.country1, event.countries.all())
        self.assertIn(self.country2, event.countries.all())
        self.assertIn(self.region, event.regions.all())

    def test_event_creation_hides_map_for_country_under_review(self):
        models.CountryOfFieldReportToReview.objects.create(country=self.country1)
        data = {
            "countries": [self.country1.id],
            "dtype": self.disaster_type.id,
            "summary": "test",
            "description": "this is a test description",
            "num_assisted": 100,
            "visibility": models.VisibilityChoices.IFRC_NS,
        }
        self.client.force_authenticate(self.user)
        response = self.client.post(
            self.url,
            data=data,
            format="json",
        )
        self.assert_201(response)
        field_report = models.FieldReport.objects.get(id=response.data["id"])
        event = field_report.event
        self.assertIsNotNone(event)
        # Geography is still copied as usual ...
        self.assertIn(self.country1, event.countries.all())
        # ... but the map is hidden by default since the country is under review.
        self.assertTrue(event.hide_field_report_map)

    def test_review_country_rejects_non_ifrc_ns_visibility(self):
        models.CountryOfFieldReportToReview.objects.create(country=self.country1)
        data = {
            "countries": [self.country1.id, self.country2.id],
            "dtype": self.disaster_type.id,
            "summary": "test",
            "visibility": models.VisibilityChoices.PUBLIC,
        }
        self.client.force_authenticate(self.user)
        response = self.client.post(self.url, data=data, format="json")
        self.assert_400(response)
        self.assertIn("visibility", response.json()["errors"])
        self.assertFalse(models.FieldReport.objects.exists())

    def test_review_country_rejects_visibility_change_on_update(self):
        models.CountryOfFieldReportToReview.objects.create(country=self.country1)
        # IFRC_NS reports are only visible to users from the report's country
        self.user.profile.country = self.country1
        self.user.profile.save(update_fields=["country"])
        data = {
            "countries": [self.country1.id],
            "dtype": self.disaster_type.id,
            "summary": "test",
            "visibility": models.VisibilityChoices.IFRC_NS,
        }
        self.client.force_authenticate(self.user)
        response = self.client.post(self.url, data=data, format="json")
        self.assert_201(response)
        report_id = response.data["id"]
        response = self.client.patch(
            f"{self.url}{report_id}/",
            data={"visibility": models.VisibilityChoices.PUBLIC},
            format="json",
        )
        self.assert_400(response)
        self.assertEqual(models.FieldReport.objects.get(id=report_id).visibility, models.VisibilityChoices.IFRC_NS)

    def test_event_creation_does_not_hide_map_for_country_not_under_review(self):
        data = {
            "countries": [self.country1.id],
            "dtype": self.disaster_type.id,
            "summary": "test",
            "description": "this is a test description",
            "num_assisted": 100,
            "visibility": 2,
        }
        self.client.force_authenticate(self.user)
        response = self.client.post(
            self.url,
            data=data,
            format="json",
        )
        self.assert_201(response)
        field_report = models.FieldReport.objects.get(id=response.data["id"])
        event = field_report.event
        self.assertIsNotNone(event)
        self.assertFalse(event.hide_field_report_map)


class VisibilityTest(APITestCase):
    def test_country_snippet_visibility(self):
        country = models.Country.objects.create(name="1")
        # create membership and IFRC snippets
        models.CountrySnippet.objects.create(country=country, visibility=models.VisibilityChoices.MEMBERSHIP)
        models.CountrySnippet.objects.create(country=country, visibility=models.VisibilityChoices.IFRC)
        response = self.client.get("/api/v2/country_snippet/").json()
        # no snippets available to anonymous user
        self.assertEqual(response["count"], 0)

        # perform the request with an authenticated user
        user = UserFactory(username="foo")
        self.client.force_authenticate(user=user)
        response = self.client.get("/api/v2/country_snippet/").json()
        # one snippets available to anonymous user
        self.assertEqual(response["count"], 1)

        # perform the request with an ifrc user
        user2 = UserFactory(username="bar")
        user2.user_permissions.add(self.ifrc_permission)
        self.client.force_authenticate(user=user2)
        response = self.client.get("/api/v2/country_snippet/").json()
        self.assertEqual(response["count"], 2)

        # perform the request with a superuser
        super_user = UserFactory(username="baz", email="foo@baz.com", password="12345678")
        super_user.is_superuser = True
        super_user.save()

        self.client.force_authenticate(user=super_user)
        response = self.client.get("/api/v2/country_snippet/").json()
        self.assertEqual(response["count"], 2)

        self.client.force_authenticate(user=None)


# class FieldReportsVisibilityTestCase(APITestCase):
#     fixtures = ['DisasterTypes',]
#     def setUp(self):
#         user = User.objects.create(username='foo')
#         User.objects.create_superuser(username='bar', email='foo@bar.com', password='12345678')
#         event = models.Event.objects.create(
#             dtype=models.DisasterType.objects.get(pk=1),
#             name='test event for FRs',
#             disaster_start_date=datetime.now()
#         )
#         models.FieldReport.objects.create(
#             dtype=models.DisasterType.objects.get(pk=1),
#             summary='membership field report',
#             bulletin='3',
#             visibility=1, # MEMBERSHIP
#             dref='2',
#             user=user,
#             event_id=event.id,
#         )
#         models.FieldReport.objects.create(
#             dtype=models.DisasterType.objects.get(pk=1),
#             summary='ifrc field report',
#             bulletin='3',
#             visibility=2, # IFRC
#             dref='2',
#             user=user,
#             event_id=event.id,
#         )
#         models.FieldReport.objects.create(
#             dtype=models.DisasterType.objects.get(pk=1),
#             summary='public field report',
#             bulletin='3',
#             visibility=3, # PUBLIC
#             dref='2',
#             user=user,
#             event_id=event.id,
#         )

#     def test_field_reports_visibility(self):
#         user = User.objects.get(username='foo')
#         user2 = User.objects.get(username='bar')

#         # perform the request without a user
#         # this user should see FRs with PUBLIC visibility
#         response = self.client.get('/api/v2/event/6').json()

#         self.assertEqual(len(response['field_reports']), 1)
#         self.assertEqual(response['field_reports'][0]['summary'], 'public field report')

#         # perform the request with an authenticated user
#         # this user should see FRs with MEMBERSHIP and PUBLIC visibility
#         self.client.force_authenticate(user=user)
#         response = self.client.get('/api/v2/event/6').json()

#         self.assertEqual(len(response['field_reports']), 2)

#         # perform the request with a superuser
#         # this user should see all FRs
#         self.client.force_authenticate(user=user2)
#         response = self.client.get('/api/v2/event/6').json()

#         self.assertEqual(len(response['field_reports']), 3)


class ActionTestCase(APITestCase):

    def test_action_api(self):
        EVENT = models.ActionType.EVENT
        EARLY_WARNING = models.ActionType.EARLY_WARNING
        NTLS = models.ActionOrg.NATIONAL_SOCIETY
        PNS = models.ActionOrg.FOREIGN_SOCIETY

        models.Action.objects.create(name="Test1", field_report_types=[EVENT, EARLY_WARNING], organizations=[NTLS, PNS])
        models.Action.objects.create(name="Test2", field_report_types=[EARLY_WARNING], organizations=[])
        response = self.client.get("/api/v2/action/").json()
        self.assertEqual(response["count"], 2)
        res1 = response["results"][0]
        self.assertEqual(res1["name"], "Test1")
        self.assertEqual(res1["field_report_types"], [EVENT, EARLY_WARNING])
        self.assertEqual(res1["organizations"], [NTLS, PNS])
        res2 = response["results"][1]
        self.assertEqual(res2["organizations"], [])
        self.assertEqual(res2["field_report_types"], [EARLY_WARNING])


class HistoricalEventTest(APITestCase):

    fixtures = ["DisasterTypes"]

    def test_historical_events(self):
        region1 = models.Region.objects.create(name=1)
        region2 = models.Region.objects.create(name=2)
        country1 = models.Country.objects.create(name="Nepal", iso3="NPL", region=region1)
        country2 = models.Country.objects.create(name="India", iso3="IND", region=region2)
        dtype1 = models.DisasterType.objects.get(pk=1)
        dtype2 = models.DisasterType.objects.get(pk=2)
        EventFactory.create(
            name="test1",
            dtype=dtype1,
        )
        event1 = EventFactory.create(name="test0", dtype=dtype1, num_affected=10000, countries=[country1])
        event2 = EventFactory.create(name="test2", dtype=dtype2, num_affected=99999, countries=[country2])
        event3 = EventFactory.create(name="test2", dtype=dtype2, num_affected=None, countries=[country2])
        appeal1 = AppealFactory.create(
            event=event1, dtype=dtype1, num_beneficiaries=9000, amount_requested=10000, amount_funded=1899999
        )
        AppealFactory.create(event=event2, dtype=dtype2, num_beneficiaries=90023, amount_requested=100440, amount_funded=12299999)
        AppealFactory.create(event=event3, dtype=dtype2, num_beneficiaries=91000, amount_requested=10000888, amount_funded=678888)
        response = self.client.get("/api/v2/go-historical/").json()
        self.assertEqual(response["count"], 3)  # should give event that have appeal associated with and num_affected=null
        self.assertEqual(sorted([event1.id, event2.id, event3.id]), sorted([data["id"] for data in response["results"]]))

        # test for filter by country iso3
        response = self.client.get(f"/api/v2/go-historical/?iso3={country1.iso3}").json()
        self.assertEqual(response["count"], 1)
        self.assertEqual(response["results"][0]["id"], event1.id)
        self.assertEqual(response["results"][0]["appeals"][0]["id"], appeal1.id)

        # test for region filter by
        response = self.client.get(f"/api/v2/go-historical/?region={region1.id}").json()
        self.assertEqual(response["count"], 1)
        self.assertEqual(response["results"][0]["id"], event1.id)


class Admin2Test(APITestCase):

    def test_admin2_api(self):
        region = models.Region.objects.create(name=1)
        country = models.Country.objects.create(name="Nepal", iso3="NPL", region=region)
        admin1_1 = models.District.objects.create(name="admin1 1", code="NPL01", country=country)
        admin1_2 = models.District.objects.create(name="admin1 2", code="NPL02", country=country)
        models.Admin2.objects.create(name="test 1", admin1=admin1_1, code="1")
        models.Admin2.objects.create(name="test 2", admin1=admin1_2, code="2")

        # test fetching all admin2-s
        response = self.client.get("/api/v2/admin2/").json()
        self.assertEqual(response["count"], 2)

        # test filtering by district
        response = self.client.get(f"/api/v2/admin2/?admin1={admin1_1.id}").json()
        self.assertEqual(response["count"], 1)
        self.assertEqual(response["results"][0]["name"], "test 1")

    def test_admin2_deprecation(self):
        region = models.Region.objects.create(name=1)
        country = models.Country.objects.create(name="Nepal", iso3="NPL", region=region)
        admin1_1 = models.District.objects.create(name="admin1 1", code="NPL01", country=country)
        admin1_2 = models.District.objects.create(name="admin1 2", code="NPL02", country=country)
        admin2_1 = models.Admin2.objects.create(name="test 1", admin1=admin1_1, code="1")
        admin2_2 = models.Admin2.objects.create(name="test 2", admin1=admin1_2, code="2")
        admin2_3 = models.Admin2.objects.create(name="test 3", admin1=admin1_2, code="3")

        # test fetching all admin2-s
        response = self.client.get("/api/v2/admin2/").json()
        self.assertEqual(response["count"], 3)

        admin2_2.is_deprecated = True
        admin2_2.save()
        response = self.client.get("/api/v2/admin2/").json()
        # 2 instead of 3, because 1 admin2 area became deprecated: api does not show it.
        self.assertEqual(response["count"], 2)

        # Tear down
        admin2_2.is_deprecated = False
        admin2_2.save()
        response = self.client.get("/api/v2/admin2/").json()
        self.assertEqual(response["count"], 3)

        admin2_1.is_deprecated = True
        admin2_2.is_deprecated = True
        admin2_1.save()
        admin2_2.save()
        # 2 admin2-s are deprecated, so 3-2 = 1
        response = self.client.get("/api/v2/admin2/").json()
        self.assertEqual(response["count"], 1)

        # Tear down
        admin2_1.is_deprecated = False
        admin2_2.is_deprecated = False
        admin2_1.save()
        admin2_2.save()
        response = self.client.get("/api/v2/admin2/").json()
        self.assertEqual(response["count"], 3)

        admin2_1.is_deprecated = True
        admin2_2.is_deprecated = True
        admin2_3.is_deprecated = True
        admin2_1.save()
        admin2_2.save()
        admin2_3.save()
        # All admin2-s are deprecated
        response = self.client.get("/api/v2/admin2/").json()
        self.assertEqual(response["count"], 0)

        # Tear down
        admin2_1.is_deprecated = False
        admin2_2.is_deprecated = False
        admin2_3.is_deprecated = False
        admin2_1.save()
        admin2_2.save()
        admin2_3.save()
        response = self.client.get("/api/v2/admin2/").json()
        self.assertEqual(response["count"], 3)

        admin1_2.is_deprecated = True
        admin1_2.save()
        response = self.client.get("/api/v2/admin2/").json()
        # There are 2 admin2-s in this district, so 3-2 = 1
        self.assertEqual(response["count"], 1)

        # Tear down
        admin1_2.is_deprecated = False
        admin1_2.save()
        response = self.client.get("/api/v2/admin2/").json()
        self.assertEqual(response["count"], 3)

        admin1_1.is_deprecated = True
        admin1_1.save()
        response = self.client.get("/api/v2/admin2/").json()
        # There is only 1 admin2-s in this district, so 3-1 = 2
        self.assertEqual(response["count"], 2)

        # Tear down
        admin1_1.is_deprecated = False
        admin1_1.save()
        response = self.client.get("/api/v2/admin2/").json()
        self.assertEqual(response["count"], 3)

        country.is_deprecated = True
        country.save()
        response = self.client.get("/api/v2/admin2/").json()
        # There are 3 admin2-s in this country, so 3-3 = 0
        self.assertEqual(response["count"], 0)

        # Tear down
        country.is_deprecated = False
        country.save()
        response = self.client.get("/api/v2/admin2/").json()
        self.assertEqual(response["count"], 3)


class DistrictTest(APITestCase):
    def test_district_deprecation(self):
        region = models.Region.objects.create(name=1)
        country = models.Country.objects.create(name="Nepal", iso3="NPL", region=region)
        admin1_1 = models.District.objects.create(name="admin1 1", code="NPL01", country=country)
        admin1_2 = models.District.objects.create(name="admin1 2", code="NPL02", country=country)

        # test fetching all districts
        response = self.client.get("/api/v2/district/").json()
        self.assertEqual(response["count"], 2)

        admin1_2.is_deprecated = True
        admin1_2.save()
        response = self.client.get("/api/v2/district/").json()
        # one district deprecated, 2-1 = 1
        self.assertEqual(response["count"], 1)

        # Tear down
        admin1_2.is_deprecated = False
        admin1_2.save()
        response = self.client.get("/api/v2/district/").json()
        self.assertEqual(response["count"], 2)

        admin1_1.is_deprecated = True
        admin1_2.is_deprecated = True
        admin1_1.save()
        admin1_2.save()
        response = self.client.get("/api/v2/district/").json()
        # two districts deprecated, 2-2 = 0
        self.assertEqual(response["count"], 0)

        # Tear down
        admin1_1.is_deprecated = False
        admin1_2.is_deprecated = False
        admin1_1.save()
        admin1_2.save()
        response = self.client.get("/api/v2/district/").json()
        self.assertEqual(response["count"], 2)

        country.is_deprecated = True
        country.save()
        response = self.client.get("/api/v2/district/").json()
        # There are 2 districts in this country, so 2-2 = 0
        self.assertEqual(response["count"], 0)

        # Tear down
        country.is_deprecated = False
        country.save()
        response = self.client.get("/api/v2/district/").json()
        self.assertEqual(response["count"], 2)


class GlobalEnumEndpointTest(APITestCase):
    def test_200_response(self):
        response = self.client.get("/api/v2/global-enums/")
        self.assert_200(response)
        self.assertIsNotNone(response.json())


class AppealTest(APITestCase):
    fixtures = ["DisasterTypes"]

    def test_appeal_key_figure(self):
        # Calculate dynamic dates relative to today
        today = timezone.now().date()
        four_months_ago = today - timedelta(days=120)
        three_months_ago = today - timedelta(days=90)
        two_months_ago = today - timedelta(days=60)
        one_month_ago = today - timedelta(days=30)

        region1 = models.Region.objects.create(name=1)
        region2 = models.Region.objects.create(name=2)
        country1 = models.Country.objects.create(name="Nepal", iso3="NPL", region=region1)
        country2 = models.Country.objects.create(name="India", iso3="IND", region=region2)
        dtype1 = models.DisasterType.objects.get(pk=1)
        dtype2 = models.DisasterType.objects.get(pk=2)
        event1 = EventFactory.create(
            name="test1",
            dtype=dtype1,
        )
        event2 = EventFactory.create(name="test0", dtype=dtype1, num_affected=10000, countries=[country1])
        event3 = EventFactory.create(name="test2", dtype=dtype2, num_affected=99999, countries=[country2])
        AppealFactory.create(
            event=event1,
            dtype=dtype1,
            num_beneficiaries=9000,
            amount_requested=10000,
            amount_funded=1899999,
            code=12,
            start_date=four_months_ago,
            end_date=four_months_ago,
            atype=AppealType.APPEAL,
            country=country1,
        )
        AppealFactory.create(
            event=event2,
            dtype=dtype2,
            num_beneficiaries=90023,
            amount_requested=100440,
            amount_funded=12299999,
            code=123,
            start_date=three_months_ago,
            end_date=three_months_ago,
            atype=AppealType.DREF,
            country=country1,
        )
        AppealFactory.create(
            event=event3,
            dtype=dtype2,
            num_beneficiaries=91000,
            amount_requested=10000888,
            amount_funded=678888,
            code=1234,
            start_date=two_months_ago,
            end_date=two_months_ago,
            atype=AppealType.APPEAL,
            country=country1,
        )
        AppealFactory.create(
            event=event3,
            dtype=dtype2,
            num_beneficiaries=91000,
            amount_requested=10000888,
            amount_funded=678888,
            code=12345,
            start_date=one_month_ago,
            end_date=one_month_ago,
            atype=AppealType.APPEAL,
            country=country1,
        )
        url = f"/api/v2/country/{country1.id}/figure/"
        self.client.force_authenticate(self.user)
        response = self.client.get(url)
        self.assert_200(response)
        self.assertIsNotNone(response.json())
        self.assertEqual(response.data["active_drefs"], 1)
        self.assertEqual(response.data["active_appeals"], 3)


class RegionSnippetVisibilityTest(APITestCase):
    def setUp(self):
        super().setUp()
        # Create a region and countries to support IFRC_NS intersection logic
        self.region = models.Region.objects.create(name=2)
        self.country_public = models.Country.objects.create(name="Publand", iso3="PUB", region=self.region)
        self.country_private = models.Country.objects.create(name="Privland", iso3="PRI", region=self.region)

        # Snippets with different visibilities
        self.snip_public = models.RegionSnippet.objects.create(
            region=self.region,
            snippet="<p>Public snippet</p>",
            visibility=models.VisibilityChoices.PUBLIC,
        )
        self.snip_ifrc = models.RegionSnippet.objects.create(
            region=self.region,
            snippet="<p>IFRC only snippet</p>",
            visibility=models.VisibilityChoices.IFRC,
        )
        self.snip_membership = models.RegionSnippet.objects.create(
            region=self.region,
            snippet="<p>Membership snippet</p>",
            visibility=models.VisibilityChoices.MEMBERSHIP,
        )
        self.snip_ifrc_ns = models.RegionSnippet.objects.create(
            region=self.region,
            snippet="<p>IFRC & NS snippet</p>",
            visibility=models.VisibilityChoices.IFRC_NS,
        )

    def _get_snippet_ids(self, response_json):
        return sorted([s["id"] for s in response_json.get("snippets", [])])

    def test_anonymous_sees_only_public(self):
        resp = self.client.get(f"/api/v2/region/{self.region.id}/")
        self.assertEqual(resp.status_code, 200)
        ids = self._get_snippet_ids(resp.json())
        self.assertEqual(ids, [self.snip_public.id])

    def test_guest_user_sees_only_public(self):
        guest = User.objects.create_user(username="guest", password="x")
        guest.profile.limit_access_to_guest = True
        guest.profile.save()
        self.client.force_authenticate(user=guest)
        resp = self.client.get(f"/api/v2/region/{self.region.id}/")
        self.assertEqual(resp.status_code, 200)
        ids = self._get_snippet_ids(resp.json())
        self.assertEqual(ids, [self.snip_public.id])

    def test_authenticated_non_ifrc_excludes_ifrc(self):
        user = User.objects.create_user(username="regular", password="x")
        self.client.force_authenticate(user=user)
        resp = self.client.get(f"/api/v2/region/{self.region.id}/")
        self.assertEqual(resp.status_code, 200)
        ids = self._get_snippet_ids(resp.json())
        # IFRC (2) excluded; IFRC_NS (4) excluded because no country relation; membership (1) included
        self.assertEqual(sorted(ids), sorted([self.snip_public.id, self.snip_membership.id]))

    def test_authenticated_non_ifrc_with_country_gets_ifrc_ns(self):
        user = User.objects.create_user(username="ns_user", password="x")
        # Attach country relation via Profile (simplest) or UserCountry
        user.profile.country = self.country_public
        user.profile.save()
        self.client.force_authenticate(user=user)
        resp = self.client.get(f"/api/v2/region/{self.region.id}/")
        self.assertEqual(resp.status_code, 200)
        ids = self._get_snippet_ids(resp.json())
        # IFRC only excluded; IFRC_NS now included due to region country intersection
        self.assertEqual(sorted(ids), sorted([self.snip_public.id, self.snip_membership.id, self.snip_ifrc_ns.id]))

    def test_ifrc_user_sees_all(self):
        ifrc_user = User.objects.create_user(username="ifrc_admin", password="x")
        # Grant IFRC permission to classify user as IFRC
        ifrc_user.user_permissions.add(self.ifrc_permission)
        ifrc_user.save()
        self.client.force_authenticate(user=ifrc_user)
        resp = self.client.get(f"/api/v2/region/{self.region.id}/")
        self.assertEqual(resp.status_code, 200)
        ids = self._get_snippet_ids(resp.json())
        self.assertEqual(
            sorted(ids),
            sorted(
                [
                    self.snip_public.id,
                    self.snip_ifrc.id,
                    self.snip_membership.id,
                    self.snip_ifrc_ns.id,
                ]
            ),
        )


class EmergencyViewTestCase(APITestCase):
    def setUp(self):
        super().setUp()
        self.disaster_type = DisasterTypeFactory.create(
            name="Flood",
        )

        self.event1 = EventFactory.create(
            dtype=self.disaster_type,
            source=models.Event.EventSource.GDACS,
            slug="test1",
            parent_event=None,
        )
        self.contact = EventContactFactory.create(
            event=self.event1,
        )

        self.field_report = FieldReportFactory.create(
            event=self.event1,
            created_at=datetime.datetime(2024, 1, 1, 0, 0, 0, tzinfo=datetime.timezone.utc),
            updated_at=datetime.datetime(2026, 1, 1, 0, 0, 0, tzinfo=datetime.timezone.utc),
            fr_num=50,
        )
        self.event2 = EventFactory.create(
            dtype=self.disaster_type,
            source=models.Event.EventSource.WHO,
            slug="test2",
            parent_event=None,
        )

        self.event3 = EventFactory.create(
            dtype=self.disaster_type,
            source=models.Event.EventSource.APPEAL_ADMIN,
            slug="test3",
            parent_event=None,
        )
        self.appeal2 = AppealFactory.create(
            event=self.event3,
            dtype=self.disaster_type,
            num_beneficiaries=9000,
            amount_requested=10000,
            amount_funded=1899999,
        )

    def test_retrive_emergency_detail(self):
        url = f"/api/v2/emergency/{self.event1.id}/"
        response = self.client.get(url)
        self.assert_200(response)
        self.assertEqual(response.data["id"], self.event1.id)
        self.assertEqual(response.data["slug"], self.event1.slug)
        self.assertEqual(response.data["name"], self.event1.name)
        self.assertEqual(response.data["source"], models.Event.EventSource.GDACS)

        # Stage check
        self.assertEqual(response.data["stage"], EventStage.FIELD_REPORT, response.data)
        self.assertEqual(response.data["field_report"]["id"], self.field_report.id, response.data)

    def test_retrive_emergency_detail_by_slug(self):
        url = f"/api/v2/emergency/{self.event1.slug}/"
        response = self.client.get(url)
        self.assert_200(response)
        self.assertEqual(response.data["id"], self.event1.id)
        self.assertEqual(response.data["slug"], self.event1.slug)
        self.assertEqual(response.data["name"], self.event1.name)

    def test_retrive_emergency_detail_by_unknown_slug(self):
        url = "/api/v2/emergency/unknown-slug/"
        response = self.client.get(url)
        self.assert_404(response)

    def test_retrive_emergency_detail_visibility(self):
        country = CountryFactory.create(name="ns-country", iso3="NSC", iso="NS")
        ifrc_event = EventFactory.create(dtype=self.disaster_type, visibility=VisibilityChoices.IFRC)
        ifrc_ns_event = EventFactory.create(dtype=self.disaster_type, visibility=VisibilityChoices.IFRC_NS, countries=[country])
        membership_event = EventFactory.create(dtype=self.disaster_type, visibility=VisibilityChoices.MEMBERSHIP)

        ifrc_url = f"/api/v2/emergency/{ifrc_event.id}/"
        ifrc_ns_url = f"/api/v2/emergency/{ifrc_ns_event.id}/"
        membership_url = f"/api/v2/emergency/{membership_event.id}/"

        # Anonymous user: only public
        self.assert_404(self.client.get(ifrc_url))
        self.assert_404(self.client.get(ifrc_ns_url))
        self.assert_404(self.client.get(membership_url))

        # Guest user: only public
        guest_user = User.objects.create_user(username="guest", password="x")
        guest_user.profile.limit_access_to_guest = True
        guest_user.profile.save()
        self.authenticate(guest_user)
        self.assert_404(self.client.get(membership_url))

        # Non-IFRC user without country: no IFRC, no IFRC_NS
        self.authenticate(self.user)
        self.assert_404(self.client.get(ifrc_url))
        self.assert_404(self.client.get(ifrc_ns_url))
        self.assert_200(self.client.get(membership_url))

        # Non-IFRC user with event country: IFRC_NS allowed
        ns_user = User.objects.create_user(username="ns_user", password="x")
        ns_user.profile.country = country
        ns_user.profile.save()
        self.authenticate(ns_user)
        self.assert_404(self.client.get(ifrc_url))
        self.assert_200(self.client.get(ifrc_ns_url))

        # IFRC user: everything
        self.authenticate(self.ifrc_user)
        self.assert_200(self.client.get(ifrc_url))
        self.assert_200(self.client.get(ifrc_ns_url))


class EmergencyStageTestCase(APITestCase):
    """
    Tests for the stage annotation and stage-specific nested serializer
    fields (field_report / appeal / dref) on GET /api/v2/emergency/<id>/
    """

    def setUp(self):
        super().setUp()
        self.disaster_type = DisasterTypeFactory.create(name="Flood")
        self.country = CountryFactory.create(name="country1", iso3="DEP", iso="DE")

    def _url(self, event):
        return f"/api/v2/emergency/{event.id}/"

    def _get(self, event):
        return self.client.get(self._url(event))

    def _approved_dref(self, event):
        return DrefFactory.create(
            event=event,
            status=Dref.Status.APPROVED,
            disaster_type=self.disaster_type,
            country=self.country,
        )

    def _approved_ops_update(self, dref):
        return DrefOperationalUpdateFactory.create(
            dref=dref,
            status=Dref.Status.APPROVED,
            disaster_type=self.disaster_type,
            country=self.country,
        )

    def _approved_final_report(self, dref):
        return DrefFinalReportFactory.create(
            dref=dref,
            status=Dref.Status.APPROVED,
            disaster_type=self.disaster_type,
            country=self.country,
        )

    def _active_emergency_appeal(self, event):
        return AppealFactory.create(
            event=event,
            dtype=self.disaster_type,
            status=AppealStatus.ACTIVE,
            atype=AppealType.APPEAL,
        )

    def test_stage_is_none(self):
        event = EventFactory.create(
            dtype=self.disaster_type,
            source=models.Event.EventSource.MANUAL_INPUT,
        )

        data = self._get(event).data

        self.assertIsNone(data["stage"])
        self.assertIsNone(data["stage_display"])
        self.assertIsNone(data["field_report"])
        self.assertIsNone(data["appeal"])
        self.assertIsNone(data["dref"])

    def test_stage_field_report(self):
        event = EventFactory.create(dtype=self.disaster_type, source=models.Event.EventSource.MANUAL_INPUT)
        field_report = FieldReportFactory.create(event=event)

        data = self._get(event).data

        self.assertEqual(data["stage"], EventStage.FIELD_REPORT)
        self.assertEqual(data["stage_display"], EventStage(EventStage.FIELD_REPORT).label)
        self.assertEqual(data["field_report"]["id"], field_report.id)
        self.assertIsNone(data["appeal"])
        self.assertIsNone(data["dref"])

    def test_stage_field_report_returns_latest_by_updated_at_and_fr_num(self):
        """
        When multiple field reports exist, the one ordered by
        (-updated_at, -fr_num) should be returned.
        """
        event = EventFactory.create(dtype=self.disaster_type)
        first_fr = FieldReportFactory.create(
            event=event,
            dtype=self.disaster_type,
            created_at=datetime.datetime(2024, 1, 1, tzinfo=datetime.UTC),
            updated_at=datetime.datetime(2024, 6, 1, tzinfo=datetime.UTC),
            fr_num=1,
        )

        latest_fr = FieldReportFactory.create(
            event=event,
            dtype=self.disaster_type,
            created_at=datetime.datetime(2025, 1, 1, tzinfo=datetime.UTC),
            updated_at=datetime.datetime(2026, 1, 1, tzinfo=datetime.UTC),
            fr_num=2,
        )

        data = self._get(event).data

        self.assertIsNotNone(data["field_report"], data)
        self.assertEqual(data["field_report"]["id"], latest_fr.id)
        self.assertEqual(data["stage"], EventStage.FIELD_REPORT)
        self.assertEqual(parse_datetime(data["first_field_report_created_at"]), first_fr.created_at)
        self.assertEqual(parse_datetime(data["latest_field_report_created_at"]), latest_fr.created_at)

    def test_stage_dref_application(self):
        event = EventFactory.create(dtype=self.disaster_type)
        dref = self._approved_dref(event)
        DrefOperationalUpdateFactory.create(
            dref=dref,
            status=Dref.Status.DRAFT,
            disaster_type=self.disaster_type,
            country=self.country,
        )

        data = self._get(event).data

        self.assertEqual(
            data["stage"],
            EventStage.DREF_APPLICATION.value,
        )

        self.assertEqual(
            data["stage_display"],
            EventStage(EventStage.DREF_APPLICATION).label,
        )

        self.assertEqual(data["dref"]["id"], dref.id)
        self.assertIsNone(data["dref"]["operational_update_details"])
        self.assertIsNone(data["dref"]["final_report_details"])
        self.assertIsNone(data["field_report"])
        self.assertIsNone(data["appeal"])

        # After Final report create
        dref_final_report = DrefFinalReportFactory.create(
            dref=dref,
            status=Dref.Status.APPROVED,
            disaster_type=self.disaster_type,
            country=self.country,
        )
        data = self._get(event).data

        self.assertEqual(
            data["stage"],
            EventStage.DREF_FINAL_REPORT.value,
        )
        self.assertEqual(
            data["stage_display"],
            EventStage(EventStage.DREF_FINAL_REPORT).label,
        )
        self.assertEqual(data["dref"]["id"], dref.id)
        self.assertIsNone(data["dref"]["operational_update_details"])
        self.assertIsNone(data["field_report"])
        self.assertIsNone(data["appeal"])
        self.assertIsNotNone(data["dref"]["final_report_details"])
        self.assertEqual(data["dref"]["final_report_details"]["id"], dref_final_report.id)

    def test_stage_dref_operational_update(self):
        event = EventFactory.create(dtype=self.disaster_type)
        dref = self._approved_dref(event)
        ops_update = self._approved_ops_update(dref)

        data = self._get(event).data

        self.assertEqual(data["stage"], EventStage.DREF_OPERATIONAL_UPDATE)
        self.assertEqual(data["dref"]["id"], dref.id)
        self.assertEqual(data["dref"]["operational_update_details"]["id"], ops_update.id)
        self.assertIsNone(data["field_report"])
        self.assertIsNone(data["appeal"])

    def test_stage_dref_final_report(self):
        event = EventFactory.create(dtype=self.disaster_type)
        dref = self._approved_dref(event)
        final_report = self._approved_final_report(dref)

        data = self._get(event).data

        self.assertEqual(data["stage"], EventStage.DREF_FINAL_REPORT)
        self.assertEqual(data["stage_display"], EventStage(EventStage.DREF_FINAL_REPORT).label)
        self.assertEqual(data["dref"]["id"], dref.id)
        self.assertEqual(data["dref"]["final_report_details"]["id"], final_report.id)
        self.assertIsNone(data["field_report"])
        self.assertIsNone(data["appeal"])

    def test_dref_needs_identified_is_exposed_on_application_and_final_report(self):
        event = EventFactory.create(dtype=self.disaster_type)
        need = IdentifiedNeedFactory.create()
        dref = DrefFactory.create(
            event=event,
            status=Dref.Status.APPROVED,
            disaster_type=self.disaster_type,
            country=self.country,
            needs_identified=[need],
        )

        data = self._get(event).data
        self.assertEqual([n["id"] for n in data["dref"]["needs_identified"]], [need.id])

        final_report_need = IdentifiedNeedFactory.create()
        final_report = DrefFinalReportFactory.create(
            dref=dref,
            status=Dref.Status.APPROVED,
            disaster_type=self.disaster_type,
            country=self.country,
            needs_identified=[final_report_need],
        )

        data = self._get(event).data
        self.assertEqual(data["dref"]["final_report_details"]["id"], final_report.id)
        self.assertEqual(
            [n["id"] for n in data["dref"]["final_report_details"]["needs_identified"]],
            [final_report_need.id],
        )

    def test_stage_emergency_appeal(self):
        event = EventFactory.create(
            dtype=self.disaster_type,
            source=models.Event.EventSource.MANUAL_INPUT,
        )
        appeal = self._active_emergency_appeal(event)

        data = self._get(event).data

        self.assertEqual(data["stage"], EventStage.EMERGENCY_APPEAL)
        self.assertEqual(data["stage_display"], EventStage(EventStage.EMERGENCY_APPEAL).label)
        self.assertEqual(data["appeal"]["id"], appeal.id)
        self.assertIsNone(data["field_report"])
        self.assertIsNone(data["dref"])

        # If Field report is created
        first_fr = FieldReportFactory.create(
            event=event,
            dtype=self.disaster_type,
            created_at=datetime.datetime(2024, 1, 1, tzinfo=datetime.UTC),
            updated_at=datetime.datetime(2024, 6, 1, tzinfo=datetime.UTC),
            fr_num=1,
        )
        latest_fr = FieldReportFactory.create(
            event=event,
            dtype=self.disaster_type,
            created_at=datetime.datetime(2025, 1, 1, tzinfo=datetime.UTC),
            updated_at=datetime.datetime(2026, 1, 1, tzinfo=datetime.UTC),
            fr_num=2,
        )

        data = self._get(event).data
        # Emergency appeal stage should take priority over field report stage
        # BUT Fields Report dates for latest and first should be present
        self.assertEqual(data["stage"], EventStage.EMERGENCY_APPEAL)

        self.assertEqual(parse_datetime(data["first_field_report_created_at"]), first_fr.created_at)
        self.assertEqual(parse_datetime(data["latest_field_report_created_at"]), latest_fr.created_at)

    def test_inactive_appeal_does_not_trigger_emergency_appeal_stage(self):
        """An appeal that is not ACTIVE should not resolve to EMERGENCY_APPEAL."""
        event = EventFactory.create(dtype=self.disaster_type)
        AppealFactory.create(
            event=event,
            dtype=self.disaster_type,
            status=AppealStatus.ARCHIVED,
            atype=AppealType.APPEAL,
        )

        data = self._get(event).data
        self.assertNotEqual(data["stage"], EventStage.EMERGENCY_APPEAL)

        # CLOSED one also considered but ACTIVE takes over
        AppealFactory.create(
            event=event,
            dtype=self.disaster_type,
            status=AppealStatus.CLOSED,
            atype=AppealType.APPEAL,
        )
        data = self._get(event).data
        self.assertEqual(data["stage"], EventStage.EMERGENCY_APPEAL)
        self.assertEqual(data["appeal"]["status"], AppealStatus.CLOSED)

        self._active_emergency_appeal(event)
        data = self._get(event).data
        self.assertEqual(data["stage"], EventStage.EMERGENCY_APPEAL)

        # Active should take priority over closed and archived
        self.assertEqual(data["appeal"]["status"], AppealStatus.ACTIVE)

    def test_emergency_appeal_takes_priority_over_entire_dref_chain(self):
        event = EventFactory.create(dtype=self.disaster_type)
        dref = self._approved_dref(event)
        self._approved_ops_update(dref)
        self._approved_final_report(dref)
        self._active_emergency_appeal(event)

        data = self._get(event).data

        self.assertEqual(data["stage"], EventStage.EMERGENCY_APPEAL)

    def test_dref_final_report_takes_priority_over_ops_update_and_application(self):
        event = EventFactory.create(dtype=self.disaster_type)
        dref = self._approved_dref(event)
        self._approved_ops_update(dref)
        self._approved_final_report(dref)

        data = self._get(event).data

        self.assertEqual(data["stage"], EventStage.DREF_FINAL_REPORT)

    def test_dref_ops_update_takes_priority_over_dref_application(self):
        event = EventFactory.create(dtype=self.disaster_type)
        dref = self._approved_dref(event)
        self._approved_ops_update(dref)

        data = self._get(event).data

        self.assertEqual(data["stage"], EventStage.DREF_OPERATIONAL_UPDATE)

        # Create DRAFT Final report, stage should still be DREF_OPERATIONAL_UPDATE until Final report is APPROVED
        DrefFinalReportFactory.create(
            dref=dref,
            status=Dref.Status.DRAFT,
            disaster_type=self.disaster_type,
            country=self.country,
        )
        data = self._get(event).data
        self.assertEqual(data["stage"], EventStage.DREF_OPERATIONAL_UPDATE)
        self.assertIsNone(data["appeal"])
        self.assertIsNone(data["field_report"])
        self.assertIsNone(data["dref"]["final_report_details"])

    def test_dref_application_takes_priority_over_field_report(self):
        event = EventFactory.create(dtype=self.disaster_type)
        FieldReportFactory.create(event=event)
        dref = self._approved_dref(event)

        data = self._get(event).data

        self.assertEqual(data["stage"], EventStage.DREF_APPLICATION)

        # Create DRAFT ops update, stage should still be DREF Application until ops update is APPROVED
        DrefOperationalUpdateFactory.create(
            dref=dref,
            status=Dref.Status.DRAFT,
            disaster_type=self.disaster_type,
            country=self.country,
        )
        data = self._get(event).data
        self.assertEqual(data["stage"], EventStage.DREF_APPLICATION)
        self.assertIsNone(data["appeal"])
        self.assertIsNone(data["field_report"])

        # Create DRAFT Final report, stage should still be DREF Aplication until Final report is APPROVED
        DrefFinalReportFactory.create(
            dref=dref,
            status=Dref.Status.DRAFT,
            disaster_type=self.disaster_type,
            country=self.country,
        )
        data = self._get(event).data

        self.assertEqual(data["stage"], EventStage.DREF_APPLICATION)
        self.assertIsNone(data["appeal"])
        self.assertIsNone(data["field_report"])
        self.assertIsNone(data["dref"]["final_report_details"])

    def fallback_to_dref_appeal_for_no_approved_dref(self):
        """
        If no approved DREF application exists, but an ACTIVE appeal dref type exists, stage should resolve to DREF_APPEAL_ONLY
        and not DREF.
        """
        event = EventFactory.create(dtype=self.disaster_type)
        AppealFactory.create(
            event=event,
            dtype=self.disaster_type,
            status=AppealStatus.ACTIVE,
            atype=AppealType.DREF,
        )

        data = self._get(event).data

        self.assertEqual(data["stage"], EventStage.EMERGENCY_APPEAL)
        self.assertIsNone(data["dref"])
        self.assertIsNone(data["field_report"])
        self.assertIsNotNone(data["appeal"])

        # If Field report is created
        first_fr = FieldReportFactory.create(
            event=event,
            dtype=self.disaster_type,
            created_at=datetime.datetime(2024, 1, 1, tzinfo=datetime.UTC),
            updated_at=datetime.datetime(2024, 6, 1, tzinfo=datetime.UTC),
            fr_num=1,
        )
        latest_fr = FieldReportFactory.create(
            event=event,
            dtype=self.disaster_type,
            created_at=datetime.datetime(2025, 1, 1, tzinfo=datetime.UTC),
            updated_at=datetime.datetime(2026, 1, 1, tzinfo=datetime.UTC),
            fr_num=2,
        )

        data = self._get(event).data
        self.assertEqual(data["stage"], EventStage.DREF_APPEAL_ONLY)

        self.assertEqual(parse_datetime(data["first_field_report_created_at"]), first_fr.created_at)
        self.assertEqual(parse_datetime(data["latest_field_report_created_at"]), latest_fr.created_at)

    def test_field_report_with_timeline_field_reports(self):
        event = EventFactory.create(dtype=self.disaster_type)
        FieldReportFactory.create_batch(
            3,
            event=event,
            dtype=self.disaster_type,
        )
        data = self._get(event).data
        self.assertEqual(data["stage"], EventStage.FIELD_REPORT, data)
        self.assertIsNotNone(data["field_report"], data)
        self.assertEqual(len(data["timeline_field_reports"]), 3)

    def test_dref_operational_update_with_timeline_ops_updates(self):
        event = EventFactory.create(dtype=self.disaster_type)
        dref = self._approved_dref(event)
        DrefOperationalUpdateFactory.create_batch(
            3,
            dref=dref,
            status=Dref.Status.APPROVED,
            disaster_type=self.disaster_type,
            country=self.country,
        )
        data = self._get(event).data
        self.assertEqual(data["stage"], EventStage.DREF_OPERATIONAL_UPDATE, data)

        dref_data = data.get("dref")
        self.assertIsNotNone(dref_data, data)

        self.assertEqual(len(dref_data["timeline_operational_updates"]), 3)

        # NOTE: if Final report is created, stage should be DREF_FINAL_REPORT and previous operational updates should also show
        DrefFinalReportFactory.create(
            dref=dref,
            status=Dref.Status.APPROVED,
            disaster_type=self.disaster_type,
            country=self.country,
        )
        data = self._get(event).data
        self.assertEqual(data["stage"], EventStage.DREF_FINAL_REPORT)
        dref_data = data.get("dref")
        self.assertIsNotNone(dref_data)
        self.assertIsNotNone(dref_data["final_report_details"])
        self.assertEqual(len(dref_data["timeline_operational_updates"]), 3)

    def test_dref_summary_fields_present_when_summary_exists(self):
        event = EventFactory.create(dtype=self.disaster_type)
        dref = self._approved_dref(event)
        DrefSummaryFactory.create(
            dref=dref,
            status=DrefSummary.SummaryStatus.SUCCESS,
            situational_overview="overview text",
            operational_strategy="strategy text",
            people_centered_approach="approach text",
            challenges_identified="challenges text",
            lessons_learned="lessons text",
        )

        data = self._get(event).data

        self.assertEqual(data["stage"], EventStage.DREF_APPLICATION)
        summary = data["dref"]["summary"]
        self.assertIsNotNone(summary)
        self.assertEqual(summary["status"], DrefSummary.SummaryStatus.SUCCESS)
        self.assertEqual(summary["situational_overview"], "overview text")
        self.assertEqual(summary["operational_strategy"], "strategy text")
        self.assertEqual(summary["people_centered_approach"], "approach text")
        self.assertEqual(summary["challenges_identified"], "challenges text")
        self.assertEqual(summary["lessons_learned"], "lessons text")
        self.assertEqual(summary["source"], DrefSummary.SourceModel.DREF)
        self.assertEqual(summary["source_display"], DrefSummary.SourceModel.DREF.label)
        self.assertEqual(summary["source_id"], dref.id)

    def test_dref_summary_is_none_when_no_summary_exists(self):
        event = EventFactory.create(dtype=self.disaster_type)
        self._approved_dref(event)

        data = self._get(event).data

        self.assertEqual(data["stage"], EventStage.DREF_APPLICATION)
        self.assertIsNone(data["dref"]["summary"])


class AggregateByTimeTest(APITestCase):
    url = "/api/v1/aggregate/"

    def setUp(self):
        super().setUp()
        start_date = timezone.now()
        AppealFactory.create(start_date=start_date, atype=models.AppealType.DREF, amount_funded=10, num_beneficiaries=5)
        AppealFactory.create(start_date=start_date, atype=models.AppealType.DREF, amount_funded=20, num_beneficiaries=7)
        AppealFactory.create(start_date=start_date, atype=models.AppealType.APPEAL, amount_funded=100, num_beneficiaries=50)

    def test_appeal_sums_with_atype_filter(self):
        response = self.client.get(
            self.url,
            {
                "model_type": "appeal",
                "filter_atype": models.AppealType.DREF,
                "sum_amount_funded": "amount_funded",
                "sum_beneficiaries": "num_beneficiaries",
            },
        )
        self.assert_200(response)
        self.assertEqual(sum(row["count"] for row in response.data), 2)
        self.assertEqual(sum(row["amount_funded"] for row in response.data), 30)
        self.assertEqual(sum(row["beneficiaries"] for row in response.data), 12)

    def test_undeclared_params_are_ignored(self):
        FieldReportFactory.create()
        response = self.client.get(
            self.url,
            {
                "model_type": "fieldreport",
                "filter_user__isnull": "true",
                "filter_user__password__startswith": "x",
                "sum_user__id": "user__id",
            },
        )
        self.assert_200(response)
        self.assertEqual(sum(row["count"] for row in response.data), 1)
        self.assertEqual(set(response.data[0].keys()), {"timespan", "count", "beneficiaries", "amount_funded"})

    def test_invalid_params(self):
        for params in [
            {},
            {"model_type": "user"},
            {"model_type": "appeal", "start_date": "2020/01/01"},
            {"model_type": "appeal", "sum_amount_funded": "id"},
            {"model_type": "event", "filter_atype": models.AppealType.DREF},
        ]:
            with self.subTest(params=params):
                self.assert_400(self.client.get(self.url, params))
