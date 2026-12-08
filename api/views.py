import base64
import json
import os
import secrets
from datetime import date, datetime, timedelta
from datetime import timezone as datetime_timezone
from urllib.parse import urlparse

import requests
from azure.identity import DefaultAzureCredential, ManagedIdentityCredential
from django.conf import settings
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.models import User
from django.db.models import Case, Count, F, Q, Sum, When
from django.db.models.fields import IntegerField
from django.db.models.functions import TruncMonth, TruncYear
from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.utils.crypto import get_random_string
from django.utils.http import url_has_allowed_host_and_scheme
from django.views import View
from django.views.generic.edit import FormView
from drf_spectacular.utils import (
    OpenApiParameter,
    OpenApiTypes,
    extend_schema,
    extend_schema_view,
)
from haystack.query import SQ, SearchQuerySet
from rest_framework import authentication, permissions
from rest_framework.authtoken.models import Token
from rest_framework.response import Response
from rest_framework.views import APIView

from api.forms import LoginForm
from api.models import Country, District, Region, RegionName
from api.serializers import (
    AggregateByDtypeSerializer,
    AggregateByTimeSeriesInputSerializer,
    AggregateByTimeSeriesSerializer,
    AggregateHeaderFiguresInputSerializer,
    AggregateHeaderFiguresSerializer,
    AreaAggregateSerializer,
    ProjectPrimarySectorsSerializer,
    ProjectSecondarySectorsSerializer,
    SearchInputSerializer,
    SearchSerializer,
)
from deployments.models import (
    ERU,
    ERUType,
    Heop,
    Personnel,
    Project,
    Sector,
    SectorTag,
    Statuses,
)
from flash_update.models import FlashUpdate
from main import error_codes
from main.permissions import DenyGuestUserPermission
from notifications.models import Subscription, SurgeAlert, SurgeAlertStatus
from notifications.notification import send_notification
from registrations.models import Pending, Recovery
from registrations.utils import is_valid_domain

from .esconnection import ES_CLIENT
from .indexes import ES_PAGE_NAME
from .logger import logger
from .models import (
    Appeal,
    AppealHistory,
    AppealType,
    CronJob,
    Event,
    FieldReport,
    Snippet,
    VisibilityChoices,
)
from .utils import is_user_ifrc, strip_diacritics

# TODO: re-enable ^ once the frontend can consume these predefined search links.
# get_country_specific_search_urls,
# get_predefined_search_urls,


def bad_request(message, error_code=None):
    body = {"statusCode": 400, "error_message": message}
    if error_code is not None:
        body["error_code"] = error_code
    return JsonResponse(body, status=400)


def bad_http_request(header, message):
    return HttpResponse("<h2>%s</h2><p>%s</p>" % (header, message), status=400)


def unauthorized(message="You must be logged in"):
    return JsonResponse({"statusCode": 401, "error_message": message}, status=401)


class UpdateSubscriptionPreferences(APIView):
    authentication_classes = (authentication.TokenAuthentication,)
    permissions_classes = (permissions.IsAuthenticated,)

    def post(self, request):
        errors, created = Subscription.sync_user_subscriptions(self.request.user, request.data, True)  # deletePrevious
        if len(errors):
            return Response({"status": 400, "data": "Could not create one or more subscription(s), aborting"})
        return Response({"data": "Success"})


class AddSubscription(APIView):
    authentication_classes = (authentication.TokenAuthentication,)
    permissions_classes = (permissions.IsAuthenticated,)

    def post(self, request):
        # do not delete previous ones, add only 1 subscription
        errors, created = Subscription.sync_user_subscriptions(self.request.user, request.data, False)
        if len(errors):
            return Response({"status": 400, "data": "Could not add subscription, aborting"})
        return Response({"data": "Success"})


class DelSubscription(APIView):
    authentication_classes = (authentication.TokenAuthentication,)
    permissions_classes = (permissions.IsAuthenticated,)

    def post(self, request):
        errors = Subscription.del_user_subscriptions(self.request.user, request.data)
        if len(errors):
            return Response({"status": 400, "data": "Could not remove subscription, aborting"})
        return Response({"data": "Success"})


class EsPageHealth(APIView):
    def get(self, request):
        health = ES_CLIENT.cluster.health()
        return JsonResponse(health)


class EsPageSearch(APIView):
    def get(self, request):
        page_type = request.GET.get("type", None)
        phrase = request.GET.get("keyword", None)
        if phrase is None:
            return bad_request("Must include a `keyword`")
        index = ES_PAGE_NAME
        query = {"multi_match": {"query": phrase, "fields": ["keyword^3", "body", "name"], "operator": "and"}}

        sort = [
            {"date": {"order": "desc", "missing": "_first"}},
            "_score",
        ]

        if page_type is not None:
            query = {"bool": {"filter": {"term": {"type": page_type}}, "must": {"multi_match": query["multi_match"]}}}

        results = ES_CLIENT.search(
            index=index, doc_type="page", body=json.dumps({"query": query, "sort": sort, "from": 0, "size": 10})
        )
        return JsonResponse(results["hits"])


@extend_schema_view(get=extend_schema(parameters=[SearchInputSerializer], responses=SearchSerializer))
class HayStackSearch(APIView):

    def get(self, request):
        phrase = request.GET.get("keyword", None)
        if phrase is None:
            return bad_request("Must include a `keyword`")

        if phrase:
            phrase = phrase.lower()
            if self.request.user.is_authenticated:
                if is_user_ifrc(self.request.user):
                    project_response = (
                        SearchQuerySet()
                        .models(Project)
                        .filter(SQ(event_name__content=phrase) | SQ(name__content=phrase) | SQ(iso3__contains=phrase))
                        .order_by("-_score")
                    )
                    emergency_response = (
                        SearchQuerySet()
                        .models(Event)
                        .filter(
                            SQ(name__content=phrase)
                            | SQ(iso3__content=phrase)
                            | SQ(countries__content=phrase)
                            | SQ(appeals_code__content=phrase)
                            | SQ(glide__content=phrase)
                        )
                        .order_by("-_score")
                    )
                    fieldreport_response = (
                        SearchQuerySet()
                        .models(FieldReport)
                        .filter(SQ(name__content=phrase) | SQ(iso3__content=phrase))
                        .order_by("-_score")
                    )
                    surge_deployments = (
                        SearchQuerySet()
                        .models(ERU)
                        .filter(SQ(event_name__content=phrase) | SQ(country__contains=phrase) | SQ(iso3__contains=phrase))
                        .order_by("-_score")
                    )
                    rapid_response_deployments = (
                        SearchQuerySet()
                        .models(Personnel)
                        .filter(
                            (
                                SQ(deploying_country_name__contains=phrase)
                                | SQ(deployed_to_country_name__contains=phrase)
                                | SQ(event_name__content=phrase)
                            )
                            & SQ(end_date__gt=datetime.now())
                        )
                        .order_by("-_score")
                    )
                    surge_alert_response = (
                        SearchQuerySet()
                        .models(SurgeAlert)
                        .filter(
                            (SQ(event_name__content=phrase) | SQ(country_name__contains=phrase) | SQ(iso3__contains=phrase))
                            & SQ(status=str(SurgeAlertStatus.OPEN))
                        )
                        .order_by("-_score")
                    )
                else:
                    project_response = (
                        SearchQuerySet()
                        .models(Project)
                        .filter(
                            (SQ(event_name__content=phrase) | SQ(name__content=phrase) | SQ(iso3__contains=phrase))
                            & ~SQ(visibility="IFRC Only")
                        )
                        .order_by("-_score")
                    )
                    emergency_response = (
                        SearchQuerySet()
                        .models(Event)
                        .filter(
                            (
                                SQ(name__content=phrase)
                                | SQ(country__iso3__content=phrase)
                                | SQ(countries__content=phrase)
                                | SQ(appeals_code__content=phrase)
                                | SQ(glide__content=phrase)
                            )
                            & ~SQ(visibility="IFRC Only")
                        )
                        .order_by("-_score")
                    )
                    fieldreport_response = (
                        SearchQuerySet()
                        .models(FieldReport)
                        .filter((SQ(name__content=phrase) | SQ(iso3__content=phrase)) & ~SQ(visibility="IFRC Only"))
                        .order_by("-_score")
                    )
                    surge_deployments = (
                        SearchQuerySet()
                        .models(ERU)
                        .filter(
                            SQ(event_name__content=phrase)
                            | SQ(country__contains=phrase)
                            | SQ(iso3__contains=phrase) & ~SQ(visibility="IFRC Only")
                        )
                        .order_by("-_score")
                    )
                    rapid_response_deployments = (
                        SearchQuerySet()
                        .models(Personnel)
                        .filter(
                            (
                                SQ(deploying_country_name__contains=phrase)
                                | SQ(deployed_to_country_name__contains=phrase)
                                | SQ(event_name__content=phrase)
                            )
                            & ~SQ(visibility="IFRC Only")
                            & SQ(end_date__gt=datetime.now())
                        )
                        .order_by("-_score")
                    )
                    surge_alert_response = (
                        SearchQuerySet()
                        .models(SurgeAlert)
                        .filter(
                            (SQ(event_name__content=phrase) | SQ(country_name__contains=phrase) | SQ(iso3__contains=phrase))
                            & ~SQ(visibility="IFRC Only")
                            & SQ(status=str(SurgeAlertStatus.OPEN))
                        )
                        .order_by("-_score")
                    )

            else:
                project_response = (
                    SearchQuerySet()
                    .models(Project)
                    .filter(
                        (SQ(event_name__content=phrase) | SQ(name__content=phrase) | SQ(iso3__contains=phrase))
                        & SQ(visibility="Public")
                    )
                    .order_by("-_score")
                )
                emergency_response = (
                    SearchQuerySet()
                    .models(Event)
                    .filter(
                        (
                            SQ(name__content=phrase)
                            | SQ(iso3__content=phrase)
                            | SQ(appeals_code__content=phrase)
                            | SQ(glide__content=phrase)
                        )
                        & SQ(visibility="Public")
                    )
                    .order_by("-_score")
                )
                fieldreport_response = (
                    SearchQuerySet()
                    .models(FieldReport)
                    .filter((SQ(name__content=phrase) | SQ(iso3__content=phrase)) & SQ(visibility="Public"))
                    .order_by("-_score")
                )
                surge_deployments = (
                    SearchQuerySet()
                    .models(ERU)
                    .filter(
                        SQ(event_name__content=phrase)
                        | SQ(country__contains=phrase)
                        | SQ(iso3__contains=phrase) & SQ(visibility="Public")
                    )
                    .order_by("-_score")
                )
                rapid_response_deployments = (
                    SearchQuerySet()
                    .models(Personnel)
                    .filter(
                        (
                            SQ(deploying_country_name__contains=phrase)
                            | SQ(deployed_to_country_name__contains=phrase)
                            | SQ(event_name__content=phrase)
                        )
                        & SQ(visibility="Public")
                        & SQ(end_date__gt=datetime.now())
                    )
                    .order_by("-_score")
                )
                surge_alert_response = (
                    SearchQuerySet()
                    .models(SurgeAlert)
                    .filter(
                        (SQ(event_name__content=phrase) | SQ(country_name__contains=phrase) | SQ(iso3__contains=phrase))
                        & SQ(visibility="Public")
                        & SQ(status=str(SurgeAlertStatus.OPEN))
                    )
                    .order_by("-_score")
                )

            # Region only has 5 fixed values, so match directly against the choice labels instead of fuzzy ES
            # matching (edge-ngram queries falsely matched e.g. "afghanistan" to "Africa" via a shared 2-letter prefix).
            matching_region_values = [value for value, label in RegionName.choices if phrase in str(label).lower()]
            regions_qs = list(Region.objects.filter(name__in=matching_region_values))

            country_response = (
                SearchQuerySet()
                .models(Country)
                .filter(SQ(name__contains=phrase, independent="true", is_deprecated="false") | SQ(iso3__contains=phrase))
                .order_by("-_score")
            )

            # Accent-insensitive fallback: ES wildcard matching won't match an unaccented query like "turkiye"
            # against the indexed "Türkiye" token. Only ~250 countries exist, so a plain Python scan is cheap
            # and avoids maintaining a hardcoded alias dictionary for accented country/society names.
            countries_result = [
                {
                    "id": int(data.id.split(".")[-1]),
                    "name": data.name,
                    "society_name": data.society_name,
                    "iso3": data.iso3,
                    "score": data.score,
                }
                for data in country_response[:50]
            ]
            matched_country_ids = {country["id"] for country in countries_result}
            normalized_phrase = strip_diacritics(phrase)
            for country in Country.objects.filter(independent=True, is_deprecated=False).exclude(id__in=matched_country_ids):
                if normalized_phrase in strip_diacritics((country.name or "").lower()) or normalized_phrase in strip_diacritics(
                    (country.society_name or "").lower()
                ):
                    countries_result.append(
                        {
                            "id": country.id,
                            "name": country.name,
                            "society_name": country.society_name,
                            "iso3": country.iso3,
                            "score": 1.0,
                        }
                    )

            # Also surface the region of the best-guessed matching country, even if no region name was typed.
            if countries_result:
                guessed_country = Country.objects.filter(id=countries_result[0]["id"]).select_related("region").first()
                if (
                    guessed_country
                    and guessed_country.region
                    and guessed_country.region.id not in {region.id for region in regions_qs}
                ):
                    regions_qs.append(guessed_country.region)
            # appeal_response = SearchQuerySet().models(Appeal).filter(
            #     SQ(name__content=phrase) | SQ(code__content=phrase) | SQ(iso3__content=phrase)
            # ).order_by('-_score')

            district_province_response = (
                SearchQuerySet()
                .models(District)
                .filter(SQ(name__contains=phrase) | SQ(iso3__contains=phrase))
                .order_by("-_score")
            )
            flash_update_response = (
                SearchQuerySet()
                .models(FlashUpdate)
                .filter(SQ(name__contains=phrase) | SQ(iso3__contains=phrase))
                .order_by("-_score")
            )
            # dref_response = SearchQuerySet().models(Dref).filter(
            #     SQ(name__contains=phrase) | SQ(code__contains=phrase) | SQ(iso3__contains=phrase)
            # ).order_by('-_score')
            # dref_operational_update_response = SearchQuerySet().models(DrefOperationalUpdate).filter(
            #     SQ(name__contains=phrase) | SQ(code__contains=phrase) | SQ(iso3__contains=phrase)
            # ).order_by('-_score')

            # appeals_list = []
            # dref = [
            #     {
            #         "id": int(data.id.split(".")[-1]),
            #         "name": data.name,
            #         "created_at": data.created_at,
            #         "type": "Dref",
            #         "score": data.score,
            #         "country_name": data.country_name,
            #         "country_id": data.country_id,
            #         "code": data.code
            #     } for data in dref_response
            # ]
            # appeals_list.extend(dref)
            # dref_op = [
            #     {
            #         "id": int(data.id.split(".")[-1]),
            #         "name": data.name,
            #         "created_at": data.created_at,
            #         "type": "Operational Update",
            #         "score": data.score,
            #         "country_name": data.country_name,
            #         "country_id": data.country_id,
            #         "code": data.code
            #     } for data in dref_operational_update_response
            # ]
            # appeals_list.extend(dref_op)
            # appeal_data = [
            #     {
            #         "id": int(data.id.split(".")[-1]),
            #         "name": data.name,
            #         "code": data.code,
            #         "country": data.country_name,
            #         "country_id": data.country_id,
            #         "start_date": data.start_date,
            #         "score": data.score,
            #         "type": "Appeal",
            #     } for data in appeal_response
            # ]
            # appeals_list.extend(appeal_data)
            field_report = []
            flash_update = [
                {
                    "id": int(data.id.split(".")[-1]),
                    "name": data.name,
                    "created_at": data.created_at,
                    "type": "Flash Update",
                    "score": data.score,
                }
                for data in flash_update_response
            ]
            field_report.extend(flash_update)
            field_reports_data = [
                {
                    "id": int(data.id.split(".")[-1]),
                    "name": data.name,
                    "created_at": data.created_at,
                    "type": "Field Report",
                    "score": data.score,
                }
                for data in fieldreport_response.order_by("-created_at")
            ]
            field_report.extend(field_reports_data)

        # Pin exact matches to the front regardless of the ES relevance score.
        exact_code_events_qs = Event.objects.filter(Q(appeals__code__iexact=phrase) | Q(glide__iexact=phrase)).distinct()
        if self.request.user.is_authenticated:
            if not is_user_ifrc(self.request.user):
                exact_code_events_qs = exact_code_events_qs.exclude(visibility=VisibilityChoices.IFRC)
        else:
            exact_code_events_qs = exact_code_events_qs.filter(visibility=VisibilityChoices.PUBLIC)

        exact_code_emergencies = []
        for event in exact_code_events_qs.select_related("dtype").prefetch_related("countries", "appeals"):
            event_appeals = list(event.appeals.all())
            exact_code_emergencies.append(
                {
                    "id": event.id,
                    "name": event.name,
                    "disaster_type": event.dtype.name if event.dtype else None,
                    "funding_requirements": sum(appeal.amount_requested for appeal in event_appeals) if event_appeals else None,
                    "funding_coverage": sum(appeal.amount_funded for appeal in event_appeals) if event_appeals else None,
                    "start_date": event.disaster_start_date,
                    # Sentinel score (higher than any realistic ES relevance score) so these sort/display first.
                    "score": 1_000_000.0,
                    "countries": [{"id": country.id, "name": country.name} for country in event.countries.all()],
                    "severity_level_display": event.get_ifrc_severity_level_display(),
                    "glide": event.glide,
                    "appeals": [
                        {"id": appeal.id, "atype": appeal.get_atype_display(), "code": appeal.code or None}
                        for appeal in event_appeals
                    ],
                    "severity_level": event.ifrc_severity_level,
                }
            )
        exact_code_event_ids = {emergency["id"] for emergency in exact_code_emergencies}

        result = {
            # TODO: re-enable once the frontend can consume these predefined search links.
            # "urls": get_predefined_search_urls(phrase) + get_country_specific_search_urls(phrase),
            "regions": [{"id": region.id, "name": region.get_name_display(), "score": 1.0} for region in regions_qs],
            "district_province_response": [
                {
                    "id": int(data.id.split(".")[-1]),
                    "name": data.name,
                    "score": data.score,
                    "country": data.country_name,
                    "country_id": data.country_id,
                }
                for data in district_province_response[:50]
            ],
            "countries": countries_result[:50],
            "emergencies": (
                exact_code_emergencies
                + [
                    {
                        "id": int(data.id.split(".")[-1]),
                        "name": data.name,
                        "disaster_type": data.disaster_type,
                        "funding_requirements": data.amount_requested,
                        "funding_coverage": data.amount_funded,
                        "start_date": data.disaster_start_date,
                        "score": data.score,
                        "countries": [{"id": id, "name": name} for id, name in zip(data.countries_id, data.countries)],
                        "severity_level_display": data.crisis_categorization,
                        "glide": data.glide,
                        "appeals": [
                            {"id": id, "atype": atype, "code": code or None}
                            for id, atype, code in zip(data.appeals_id or [], data.appeals_type or [], data.appeals_code or [])
                        ],
                        "severity_level": data.severity_level,
                    }
                    for data in emergency_response[:50]
                    if int(data.id.split(".")[-1]) not in exact_code_event_ids
                ]
            )[:50],
            "surge_alerts": [
                {
                    "id": int(data.id.split(".")[-1]),
                    "name": data.name,
                    "keywords": data.molnix_tag,
                    "event_name": data.event_name,
                    "country": data.country_name,
                    "start_date": data.start_date,
                    "alert_date": data.alert_date,
                    "score": data.score,
                    "event_id": data.event_id,
                    "status": SurgeAlertStatus(int(data.status)).label if data.status is not None else None,
                    "deadline": data.deadline,
                    "surge_type": data.surge_type,
                    "country_id": data.country_id,
                }
                for data in surge_alert_response.order_by("-start_date")[:50]
            ],
            "projects": [
                {
                    "id": int(data.id.split(".")[-1]),
                    "name": data.name,
                    "event_name": data.event_name,
                    "national_society": data.reporting_ns,
                    "tags": data.tags,
                    "sector": data.sector,
                    "start_date": data.start_date,
                    "end_date": data.end_date,
                    "regions": data.project_districts,
                    "people_targeted": data.target_total,
                    "score": data.score,
                    "event_id": data.event_id,
                    "national_society_id": data.reporting_ns_id,
                }
                for data in project_response.order_by("-start_date")[:50]
            ],
            "surge_deployments": [
                {
                    "id": int(data.id.split(".")[-1]),
                    "event_name": data.event_name,
                    "deployed_country": data.country,
                    "type": data.eru_type,
                    "owner": data.eru_owner,
                    "personnel_units": data.personnel_units,
                    "equipment_units": data.equipment_units,
                    "event_id": data.event_id,
                    "score": data.score,
                    "deployed_country_id": data.country_id,
                    "deployed_country_name": data.country_name,
                }
                for data in surge_deployments[:50]
            ],
            "reports": sorted(field_report, key=lambda d: d["score"], reverse=True)[:50],
            # "emergency_planning": sorted(appeals_list, key=lambda d: d["score"], reverse=True)[:50],
            "rapid_response_deployments": [
                {
                    "id": int(data.id.split(".")[-1]),
                    "name": data.name if self.request.user.is_authenticated else None,
                    "start_date": data.start_date,
                    "end_date": data.end_date,
                    "position": data.position,
                    "type": data.type,
                    "deploying_country_name": data.deploying_country_name,
                    "deploying_country_id": data.deploying_country_id,
                    "deployed_to_country_name": data.deployed_to_country_name,
                    "deployed_to_country_id": data.deployed_to_country_id,
                    "event_name": data.event_name,
                    "event_id": data.event_id,
                    "score": data.score,
                }
                for data in rapid_response_deployments[:50]
            ],
        }
        return Response(SearchSerializer(result).data)


class Brief(APIView):
    @classmethod
    def get(cls, request):
        now = timezone.now()
        e = Event.objects.filter(summary__contains="base64").count()
        s = Snippet.objects.filter(snippet__contains="base64").count()
        r = FieldReport.objects.filter(description__contains="base64").count()
        u = FlashUpdate.objects.filter(situational_overview__contains="base64").count()
        c = CronJob.objects.filter(status=2).count()
        f = Event.objects.filter(disaster_start_date__gt=now).count()
        a = AppealHistory.objects.filter(
            valid_from__lte=now,
            valid_to__gt=now,
            appeal__code__isnull=False,
            amount_funded__lt=F("appeal__amount_funded") - 0.1,
        ).count()

        # Infrastructure health (db/cache/redis/disk/memory/storage and Elasticsearch)
        # is served by /health-check/; this endpoint keeps only the operational and
        # data-quality diagnostics unique to it.
        res = {
            "base64_img": e + s + r + u,
            "events_in_future": f,
            "appeals_cut_from_history": a,
            "cronjob_err": c,
            "maintenance_mode": settings.DJANGO_READ_ONLY,
            "git_last_tag": settings.LAST_GIT_TAG,
            "git_last_commit": settings.SENTRY_CONFIG["release"][0:8],
        }
        return JsonResponse(res, safe=False)


class ERUTypes(APIView):
    @classmethod
    def get(cls, request):
        keys_labels = [{"key": i, "label": v} for i, v in ERUType.choices]
        return JsonResponse(keys_labels, safe=False)


class FieldReportStatuses(APIView):
    @classmethod
    def get(cls, request):
        keys_labels = [{"key": i, "label": v} for i, v in FieldReport.Status.choices]
        return JsonResponse(keys_labels, safe=False)


class RecentAffecteds(APIView):
    @classmethod
    def get(cls, request):
        keys_labels = [{"key": i, "label": v} for i, v in FieldReport.RecentAffected.choices]
        return JsonResponse(keys_labels, safe=False)


class ProjectPrimarySectors(APIView):
    @classmethod
    @extend_schema(
        request=None,
        responses=ProjectPrimarySectorsSerializer(many=True),
    )
    def get(cls, request):
        keys_labels = [
            {"key": s.id, "label": s.title, "color": s.color, "is_deprecated": s.is_deprecated} for s in Sector.objects.all()
        ]
        return Response(ProjectPrimarySectorsSerializer(keys_labels, many=True).data)


class ProjectSecondarySectors(APIView):
    @classmethod
    @extend_schema(
        request=None,
        responses=ProjectSecondarySectorsSerializer(many=True),
    )
    def get(cls, request):
        keys_labels = [
            {"key": s.id, "label": s.title, "color": s.color, "is_deprecated": s.is_deprecated} for s in SectorTag.objects.all()
        ]
        return Response(ProjectSecondarySectorsSerializer(keys_labels, many=True).data)


class ProjectStatuses(APIView):
    @classmethod
    def get(cls, request):
        keys_labels = [{"key": i, "label": v} for i, v in Statuses.choices]
        return JsonResponse(keys_labels, safe=False)


@extend_schema_view(
    get=extend_schema(parameters=[AggregateHeaderFiguresInputSerializer], responses=AggregateHeaderFiguresSerializer)
)
class AggregateHeaderFigures(APIView):
    """
    Used mainly for the key-figures header and by FDRS
    """

    def get(self, request):
        iso3 = request.GET.get("iso3", None)
        country = request.GET.get("country", None)
        region = request.GET.get("region", None)

        now = timezone.now()
        date = request.GET.get("date", now)
        appeal_conditions = (
            (Q(atype=AppealType.APPEAL) | Q(atype=AppealType.INTL)) & Q(end_date__gte=date) & Q(start_date__lte=date)
        )

        all_appealhistory = AppealHistory.objects.select_related("appeal").filter(
            valid_from__lt=date, valid_to__gt=date, appeal__code__isnull=False
        )

        if iso3:
            all_appealhistory = all_appealhistory.filter(country__iso3__iexact=iso3)
        if country:
            all_appealhistory = all_appealhistory.filter(country__id=country)
        if region:
            all_appealhistory = all_appealhistory.filter(country__region__id=region)
        appeals_aggregated = all_appealhistory.annotate(
            # Active Appeals with DREF type
            actd=Count(
                Case(
                    When(Q(atype=AppealType.DREF) & Q(end_date__gte=date) & Q(start_date__lte=date), then=1),
                    output_field=IntegerField(),
                )
            ),
            # Active Appeals with type Emergency Appeal or International Appeal
            acta=Count(Case(When(appeal_conditions, then=1), output_field=IntegerField())),
            # Total Appeals count which are not DREF
            tota=Count(Case(When(Q(atype=AppealType.APPEAL) | Q(atype=AppealType.INTL), then=1), output_field=IntegerField())),
            # Active Appeals' target population
            tarp=Sum(
                Case(
                    When(Q(end_date__gte=date) & Q(start_date__lte=date), then=F("num_beneficiaries")),
                    output_field=IntegerField(),
                )
            ),
            # Active Appeals' requested amount, which are not DREF
            amor=Case(When(appeal_conditions, then=F("amount_requested")), output_field=IntegerField()),
            amordref=Case(
                When(Q(end_date__gte=date) & Q(start_date__lte=date), then=F("amount_requested")), output_field=IntegerField()
            ),
            # Active Appeals' funded amount, which are not DREF
            amof=Case(When(appeal_conditions, then=F("amount_funded")), output_field=IntegerField()),
            amofdref=Case(
                When(Q(end_date__gte=date) & Q(start_date__lte=date), then=F("amount_funded")), output_field=IntegerField()
            ),
        ).aggregate(
            active_drefs=Sum("actd"),
            active_appeals=Sum("acta"),
            total_appeals=Sum("tota"),
            target_population=Sum("tarp"),
            amount_requested=Sum("amor"),
            amount_requested_dref_included=Sum("amordref"),
            amount_funded=Sum("amof"),
            amount_funded_dref_included=Sum("amofdref"),
        )

        return Response(AggregateHeaderFiguresSerializer(appeals_aggregated).data)


class AreaAggregate(APIView):
    @extend_schema(request=None, responses=AreaAggregateSerializer)
    def get(self, request):
        region_type = request.GET.get("type", None)
        region_id = request.GET.get("id", None)

        if region_type not in ["country", "region"]:
            return bad_request("`type` must be `country` or `region`")
        elif not region_id:
            return bad_request("`id` must be a region id")

        aggregate = (
            Appeal.objects.filter(**{region_type: region_id})
            .annotate(count_id=Count("id"))
            .aggregate(
                num_beneficiaries=Sum("num_beneficiaries"),
                amount_requested=Sum("amount_requested"),
                amount_funded=Sum("amount_funded"),
                count=Sum("count_id"),
            )
        )

        return Response(AreaAggregateSerializer(aggregate).data)


class AggregateByDtype(APIView):

    @extend_schema(
        request=None,
        responses=AggregateByDtypeSerializer(many=True),
    )
    def get(self, request):
        models = {
            "appeal": Appeal,
            "event": Event,
            "fieldreport": FieldReport,
            "heop": Heop,
        }
        mtype = request.GET.get("model_type", None)
        if mtype is None or mtype not in models:
            return bad_request("Must specify an `model_type` that is `heop`, `appeal`, `event`, or `fieldreport`")

        model = models[mtype]
        aggregate = model.objects.values("dtype").annotate(count=Count("id")).order_by("count").values("dtype", "count")

        return Response(AggregateByDtypeSerializer(aggregate, many=True).data)


@extend_schema_view(
    get=extend_schema(parameters=[AggregateByTimeSeriesInputSerializer], responses=AggregateByTimeSeriesSerializer(many=True))
)
class AggregateByTime(APIView):

    def get(self, request):
        models = {
            "appeal": Appeal,
            "event": Event,
            "fieldreport": FieldReport,
            "heop": Heop,
        }

        input_serializer = AggregateByTimeSeriesInputSerializer(data=request.GET)
        input_serializer.is_valid(raise_exception=True)
        params = input_serializer.validated_data

        mtype = params["model_type"]
        unit = params["unit"]
        country = params.get("country")
        region = params.get("region")
        start_date = datetime.combine(
            params.get("start_date", date(1980, 1, 1)),
            datetime.min.time(),
            tzinfo=datetime_timezone.utc,
        )

        model = models[mtype]

        # set date filter property
        date_filter = "created_at"
        if mtype == "appeal" or mtype == "heop":
            date_filter = "start_date"
        elif mtype == "event":
            date_filter = "disaster_start_date"

        filter_obj = {date_filter + "__gte": start_date}

        # useful shortcut for singular/plural location filters
        is_appeal = True if mtype == "appeal" else False

        # set country and region filter properties
        if country is not None:
            country_filter = "country" if is_appeal else "countries__in"
            countries = country if is_appeal else [country]
            filter_obj[country_filter] = countries
        elif region is not None:
            region_filter = "region" if is_appeal else "regions__in"
            regions = region if is_appeal else [region]
            filter_obj[region_filter] = regions

        if "filter_atype" in params:
            filter_obj["atype"] = params["filter_atype"]

        annotation_funcs = {"count": Count("id")}
        output_values = ["timespan", "count"]
        for key in ("sum_amount_funded", "sum_beneficiaries"):
            if key in params:
                annotation_funcs[key[4:]] = Sum(params[key])
                output_values.append(key[4:])

        trunc_method = TruncMonth if unit == "month" else TruncYear

        aggregate = (
            model.objects.filter(**filter_obj)
            .annotate(timespan=trunc_method(date_filter, tzinfo=datetime_timezone.utc))
            .values("timespan")
            .annotate(**annotation_funcs)
            .order_by("timespan")
            .values(*output_values)
        )

        return Response(AggregateByTimeSeriesSerializer(aggregate, many=True).data)


class GetAuthToken(APIView):
    permission_classes = []

    # FIXME: We need to refactor this block
    def post(self, request):
        username = request.data.get("username", None)
        password = request.data.get("password", None)

        # FIXME: Remove this
        if "ifrc" in password.lower() or "redcross" in password.lower():
            logger.warning("User should be warned to use a stronger password.")

        if username is None or password is None:
            logger.error("Should not happen. Frontend prevents login without username/password")
            return bad_request("Body must contain `email/username` and `password`")

        user = authenticate(username=username, password=password)
        if user is None and User.objects.filter(email=username).count() > 1:
            users = User.objects.filter(email=username, is_active=True)
            # FIXME: Use users.exists()
            if users:
                # We get the first one if there are still multiple available is_active:
                user = authenticate(username=users[0].username, password=password)

        # authenticate() rejects inactive users even with correct credentials
        inactive_user = None
        if user is None:
            candidate = User.objects.filter(Q(username__iexact=username) | Q(email__iexact=username), is_active=False).first()
            if candidate is not None and candidate.check_password(password):
                inactive_user = candidate

        # Determining the client IP is not always straightforward:
        clientIP = ""
        # if 'REMOTE_ADDR' in request.META:        clientIP += 'R' + request.META['REMOTE_ADDR']
        # if 'HTTP_CLIENT_IP' in request.META:     clientIP += 'C' + request.META['HTTP_CLIENT_IP']
        # if 'HTTP_X_FORWARDED' in request.META:   clientIP += 'x' + request.META['HTTP_X_FORWARDED']
        # if 'HTTP_FORWARDED_FOR' in request.META: clientIP += 'F' + request.META['HTTP_FORWARDED_FOR']
        # if 'HTTP_FORWARDED' in request.META:     clientIP += 'f' + request.META['HTTP_FORWARDED']
        if "HTTP_X_FORWARDED_FOR" in request.META:
            clientIP += request.META["HTTP_X_FORWARDED_FOR"].split(",")[0]

        logger.info(
            "%s FROM %s: %s (%s) %s"
            % (
                username,
                clientIP,
                "ok" if user else ("INACTIVE" if inactive_user else "ERR"),
                request.META["HTTP_ACCEPT_LANGUAGE"] if "HTTP_ACCEPT_LANGUAGE" in request.META else "",
                request.META["HTTP_USER_AGENT"] if "HTTP_USER_AGENT" in request.META else "",
            )
        )

        if user is not None:
            api_key, created = Token.objects.get_or_create(user=user)

            # Reset the key's created_at time each time we get new credentials
            if not created:
                api_key.created = timezone.now()
                api_key.save()

            # (Re)set the user's last frontend login datetime
            user.profile.last_frontend_login = timezone.now()
            user.profile.save()

            return JsonResponse(
                {
                    "token": api_key.key,
                    "username": username,
                    "first": user.first_name,
                    "last": user.last_name,
                    "expires": api_key.created + timedelta(7),
                    "id": user.id,
                }
            )
        elif inactive_user is not None:
            # Registration creates inactive users that stay pending until verified and approved
            pending = Pending.objects.filter(user=inactive_user).first()
            if pending is not None and not pending.email_verified:
                return bad_request(
                    "Your email address is not verified yet. Please use the link in the verification email we sent you, "
                    "or request a new one.",
                    error_code=error_codes.USER_EMAIL_NOT_VERIFIED,
                )
            if pending is not None:
                return bad_request(
                    "Your account is awaiting approval by an administrator. You will receive an email once it is approved.",
                    error_code=error_codes.USER_PENDING_APPROVAL,
                )
            return bad_request(
                "Your account is deactivated, please contact the IM team at im@ifrc.org for more information.",
                error_code=error_codes.USER_DEACTIVATED,
            )
        else:
            return bad_request("Invalid username or password")  # most probably password issue


class RecoverPassword(APIView):
    permission_classes = []

    def post(self, request):
        email = request.data.get("email", None)
        if email is None:
            return bad_request("Must include an `email` property")

        user = User.objects.filter(email__iexact=email).first()
        if user is None:
            return bad_request("That email is not associated with a user")

        token = get_random_string(length=32)
        Recovery.objects.filter(user=user).delete()
        Recovery.objects.create(user=user, token=token)
        email_context = {"frontend_url": settings.GO_WEB_URL, "username": user.username, "token": token}
        send_notification(
            "Reset your password",
            [user.email],
            render_to_string("email/recover_password.html", email_context),
            "Password recovery - " + user.username,
        )

        return JsonResponse({"status": "ok"})


class ShowUsername(APIView):
    permission_classes = []

    def post(self, request):
        email = request.data.get("email", None)
        if email is None:
            return bad_request("Must include an `email` property")

        user = User.objects.filter(email__iexact=email).first()
        if user is None:
            return bad_request("That email is not associated with a user")

        email_context = {
            "username": user.username,
        }
        send_notification(
            "Showing your username",
            [user.email],
            render_to_string("email/show_username.html", email_context),
            "Username recovery - " + user.username,
        )

        return JsonResponse({"status": "ok"})


class ResendValidation(APIView):
    permission_classes = []

    def post(self, request):
        username = request.data.get("username", None)

        if username:
            # Now we allow requesting with either email or username
            pending_user = (
                Pending.objects.select_related("user")
                .filter(Q(user__username__iexact=username) | Q(user__email__iexact=username))
                .first()
            )
            if pending_user:
                if pending_user.user.is_active is True:
                    return bad_request(
                        "Your registration is already active, \
                                        you can try logging in with your registered username and password"
                    )
                if pending_user.created_at < timezone.now() - timedelta(days=30):
                    return bad_request(
                        "The verification period is expired. \
                                        You must verify your email within 30 days. \
                                        Please contact your system administrator."
                    )

                # Construct and re-send the email
                email_context = {
                    "confirmation_link": "%s/verify_email/?token=%s&user=%s"
                    % (
                        settings.GO_API_URL,  # on PROD it should point to goadmin...
                        pending_user.token,
                        username,
                    )
                }

                if is_valid_domain(pending_user.user.email):
                    template = "email/registration/verify-staff-email.html"
                elif pending_user.user.profile.limit_access_to_guest:
                    template = "email/registration/verify-guest-email.html"
                else:
                    template = "email/registration/verify-outside-email.html"

                send_notification(
                    "Validate your account",
                    [pending_user.user.email],
                    render_to_string(template, email_context),
                    "Validate account - " + username,
                )
                return Response({"data": "Success"})
            else:
                return bad_request(
                    "No pending registration found with the provided username. \
                                    Please check your input."
                )
        else:
            return bad_request("Please provide your username in the request.")


class AddCronJobLog(APIView):
    authentication_classes = (authentication.TokenAuthentication,)
    permission_classes = [permissions.IsAuthenticated, DenyGuestUserPermission]

    def post(self, request):
        errors, created = CronJob.sync_cron(request.data)
        if len(errors):
            return Response({"status": 400, "data": "Could not add CronJob, aborting"})
        return Response({"data": "Success"})


class DummyHttpStatusError(View):
    def get(self, request, *args, **kwargs):
        return HttpResponse(status=500)


class DummyExceptionError(View):
    def get(self, request, *args, **kwargs):
        raise Exception("Dev raised exception!")


class LoginFormView(FormView):
    template_name = "oauth2_provider/sso-auth.html"
    form_class = LoginForm

    def is_safe_url(self, url):
        # get_host already validates the given host, so no need to check it again
        allowed_hosts = {self.request.get_host()} | set(settings.ALLOWED_HOSTS)

        if "*" in allowed_hosts:
            parsed_host = urlparse(url).netloc
            allowed_host = {parsed_host} if parsed_host else None
            return url_has_allowed_host_and_scheme(url, allowed_hosts=allowed_host)

        return url_has_allowed_host_and_scheme(url, allowed_hosts=allowed_hosts)

    def get_context_data(self, **kwargs):
        context_data = super().get_context_data(**kwargs)
        context_data["logout_url"] = reverse("go_logout")
        return context_data

    def form_valid(self, form):
        user = form.cleaned_data["user"]

        # Determining the client IP is not always straightforward:
        clientIP = ""
        # if 'REMOTE_ADDR' in request.META:        clientIP += 'R' + request.META['REMOTE_ADDR']
        # if 'HTTP_CLIENT_IP' in request.META:     clientIP += 'C' + request.META['HTTP_CLIENT_IP']
        # if 'HTTP_X_FORWARDED' in request.META:   clientIP += 'x' + request.META['HTTP_X_FORWARDED']
        # if 'HTTP_FORWARDED_FOR' in request.META: clientIP += 'F' + request.META['HTTP_FORWARDED_FOR']
        # if 'HTTP_FORWARDED' in request.META:     clientIP += 'f' + request.META['HTTP_FORWARDED']
        if "HTTP_X_FORWARDED_FOR" in self.request.META:
            clientIP += self.request.META["HTTP_X_FORWARDED_FOR"].split(",")[0]

        logger.info(
            "%s FROM %s: %s (%s) %s"
            % (
                user.username,
                clientIP,
                "ok" if user else "ERR",
                self.request.META["HTTP_ACCEPT_LANGUAGE"] if "HTTP_ACCEPT_LANGUAGE" in self.request.META else "",
                self.request.META["HTTP_USER_AGENT"] if "HTTP_USER_AGENT" in self.request.META else "",
            )
        )

        login(self.request, user)

        next_url = self.request.GET.get("next")
        if next_url and self.is_safe_url(next_url):
            return redirect(next_url)

        return self.render_to_response(self.get_context_data(form=form))


def logout_user(request):
    if request.method == "POST" and request.user.is_authenticated:
        logout(request)
    return redirect(reverse(settings.LOGIN_URL))


# Power BI embedding via managed identity
PBI_SCOPE = "https://analysis.windows.net/powerbi/api/.default"
PBI_BASE = "https://api.powerbi.com/v1.0/myorg"


def _pbi_token_via_managed_identity() -> str | None:
    """
    Acquire an AAD access token for Power BI using the AKS managed identity.
    If AZURE_CLIENT_ID is provided, target that user-assigned Managed Identity.
    """
    try:
        client_id = getattr(settings, "AZURE_CLIENT_ID", None) or os.getenv("AZURE_CLIENT_ID")
        if client_id:
            cred = ManagedIdentityCredential(client_id=client_id)
        else:
            # Will use workload identity / MSI / Azure CLI (in dev) automatically
            cred = DefaultAzureCredential(exclude_interactive_browser_credential=True)
        return cred.get_token(PBI_SCOPE).token
    except Exception as exc:
        logger.exception("Power BI MI token acquisition failed: %s", exc)
        return None


def _pbi_get_embed_info(access_token: str, workspace_id: str, report_id: str | None = None, timeout: int = 10):
    """
    Get report embedUrl and generate an embed token (embed-for-your-organization).
    Requires the service principal (managed identity) to be a member of the workspace.
    """
    headers = {"Authorization": f"Bearer {access_token}"}

    # Resolve report metadata
    if report_id:
        r = requests.get(f"{PBI_BASE}/groups/{workspace_id}/reports/{report_id}", headers=headers, timeout=timeout)
        r.raise_for_status()
        rep = r.json()
    else:
        r = requests.get(f"{PBI_BASE}/groups/{workspace_id}/reports", headers=headers, timeout=timeout)
        r.raise_for_status()
        items = r.json().get("value", [])
        if not items:
            raise RuntimeError("No reports found in workspace.")
        rep = items[0]
        report_id = rep["id"]

    embed_url = rep["embedUrl"]

    # Generate embed token (view access)
    payload = {"accessLevel": "View"}
    t = requests.post(
        f"{PBI_BASE}/groups/{workspace_id}/reports/{report_id}/GenerateToken",
        headers={**headers, "Content-Type": "application/json"},
        json=payload,
        timeout=timeout,
    )
    t.raise_for_status()
    token_json = t.json()
    embed_token = token_json["token"]
    expires = token_json.get("expiration")

    return embed_url, report_id, embed_token, expires


def _log_token_claims_safe(access_token: str) -> None:
    """
    Debug-lite helper: log selected AAD JWT token claims without exposing the token.
    Logs tid (tenant), appid (client), oid (object id), aud (audience), exp (UTC).
    """
    try:
        parts = (access_token or "").split(".")
        if len(parts) < 2:
            logger.warning("AuthPowerBI: token not in JWT format; cannot decode claims")
            return
        # Add base64 padding if needed
        pad = "=" * (-len(parts[1]) % 4)
        payload = json.loads(base64.urlsafe_b64decode(parts[1] + pad))
        exp = payload.get("exp", 0)
        try:
            exp_iso = datetime.utcfromtimestamp(exp).isoformat() + "Z"
        except Exception:
            exp_iso = str(exp)
        logger.info(
            "AuthPowerBI token claims: tid=%s appid=%s oid=%s aud=%s exp=%s",
            payload.get("tid"),
            payload.get("appid"),
            payload.get("oid"),
            payload.get("aud"),
            exp_iso,
        )
    except Exception as exc:
        logger.warning("AuthPowerBI: failed to decode token claims: %s", exc)


class AuthPowerBI(APIView):
    authentication_classes = (authentication.TokenAuthentication,)  # later to SessionAuthentication
    permission_classes = (permissions.IsAuthenticated,)

    @extend_schema(
        parameters=[
            OpenApiParameter(
                name="report_id",
                type=OpenApiTypes.STR,
                location=OpenApiParameter.QUERY,
                required=False,
                description=("Power BI report identifier. If omitted, the first report in the configured workspace is used."),
            ),
        ]
    )
    def get(self, request):
        # Try real Power BI via managed identity
        # Workspace can come from settings or environment; report_id must come from query param
        workspace_id = getattr(settings, "POWERBI_WORKSPACE_ID", None) or os.getenv("POWERBI_WORKSPACE_ID")
        # Receive report id from GET parameter only; do not use env/settings
        report_id_param = request.query_params.get("report_id")
        # Optional multi-resource dataset ids (pipe-separated GUIDs) – e.g. POWERBI_DATASET_IDS="id1|id2"
        dataset_ids_raw = (
            getattr(settings, "POWERBI_DATASET_IDS", None)
            or os.getenv("POWERBI_DATASET_IDS")
            or os.getenv("DATASET_IDS")  # alternate env name if provided
        )
        # Azure CI cannot use comma-separated env values; switch to pipe "|".
        # For backward compatibility we also accept commas if someone overrides locally.
        if dataset_ids_raw and "|" in dataset_ids_raw:
            raw_parts = dataset_ids_raw.split("|")
        else:
            raw_parts = (dataset_ids_raw or "").split(",")  # legacy fallback
        dataset_ids = [p.strip() for p in raw_parts if p.strip()]
        access_token = _pbi_token_via_managed_identity()

        # Optional debug-lite: log selected token claims and config when requested
        debug_flag = str(request.query_params.get("debug", "")).lower() in {"1", "true", "yes", "on"}
        if debug_flag:
            tenant_id = getattr(settings, "AZURE_TENANT_ID", None) or os.getenv("AZURE_TENANT_ID") or os.getenv("TENANT_ID")
            logger.info(
                "AuthPowerBI debug-lite enabled: workspace_id=%s report_id_param=%s has_token=%s tenant_id=%s dataset_ids=%s",
                workspace_id,
                report_id_param,
                bool(access_token),
                tenant_id,
                dataset_ids,
            )
            if access_token:
                _log_token_claims_safe(access_token)

        if access_token and workspace_id:
            try:
                # Multi-resource token flow if dataset IDs are provided and we have a report id.
                if dataset_ids and report_id_param:
                    headers = {"Authorization": f"Bearer {access_token}"}
                    # Fetch report metadata (embedUrl) first
                    r = requests.get(f"{PBI_BASE}/groups/{workspace_id}/reports/{report_id_param}", headers=headers, timeout=10)
                    r.raise_for_status()
                    rep = r.json()
                    embed_url = rep.get("embedUrl")
                    # Generate multi-resource embed token
                    m_headers = {**headers, "Content-Type": "application/json"}
                    multi_payload = {
                        "datasets": [{"id": did, "xmlaPermissions": "ReadOnly"} for did in dataset_ids],
                        "reports": [{"id": report_id_param}],
                    }
                    t = requests.post(f"{PBI_BASE}/GenerateToken", headers=m_headers, json=multi_payload, timeout=10)
                    t.raise_for_status()
                    token_json = t.json()
                    embed_token = token_json.get("token")
                    expires_at = token_json.get("expiration")
                    return Response(
                        {
                            "detail": "ok",
                            "embed_url": embed_url,
                            "report_id": report_id_param,
                            "embed_token": embed_token,
                            "expires_at": expires_at,
                            "user": request.user.username,
                            "multi_resource": True,
                            "dataset_ids": dataset_ids,
                        }
                    )
                # Single-report fallback (original behavior)
                embed_url, report_id, embed_token, expires_at = _pbi_get_embed_info(access_token, workspace_id, report_id_param)
                return Response(
                    {
                        "detail": "ok",
                        "embed_url": embed_url,
                        "report_id": report_id,
                        "embed_token": embed_token,
                        "expires_at": expires_at,
                        "user": request.user.username,
                        "multi_resource": False,
                        "dataset_ids": dataset_ids or None,
                    }
                )
            except Exception as e:
                logger.exception("AuthPowerBI: Power BI REST call failed, falling back to mock: %s", e)

        # Fallback mock if not configured or failed
        embed_token = secrets.token_hex(8)  # 16-char hex
        embed_url = get_random_string(10)
        report_id = secrets.randbelow(2_147_483_647) + 1
        expires_at = (timezone.now() + timedelta(hours=1)).isoformat()

        return Response(
            {
                "detail": "ok",
                "embed_url": embed_url,
                "report_id": report_id,
                "embed_token": embed_token,
                "expires_at": expires_at,
                "user": request.user.username,
                "multi_resource": False,
                "dataset_ids": None,
            }
        )
