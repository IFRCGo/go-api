import copy
import os
from typing import Optional

import reversion
from dateutil.relativedelta import relativedelta
from django.conf import settings
from django.contrib.postgres.aggregates import ArrayAgg
from django.contrib.postgres.fields import ArrayField
from django.core.exceptions import ValidationError
from django.core.validators import EmailValidator, MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models.signals import post_delete
from django.dispatch import receiver
from django.templatetags.static import static
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.utils.translation import gettext_lazy as _
from pdf2image import convert_from_bytes

from api.logger import logger
from api.models import Country, DisasterType, District, Event
from deployments.models import Sector
from main.fields import SecureFileField


# NOTE: The list `TRANSLATABLE_RELATED_MODELS` is in dref/tasks.py contains models directly related to Dref.
# If you add a new related model that should be translated, make sure to include it in this list.
# Keeping it up-to-date is important for correct translation handling while performing the finalize action.
@reversion.register()
class NationalSocietyAction(models.Model):
    class Title(models.TextChoices):
        SHELTER_HOUSING_AND_SETTLEMENTS = "shelter_housing_and_settlements", _("Shelter, Housing And Settlements")
        LIVELIHOODS_AND_BASIC_NEEDS = "livelihoods_and_basic_needs", _("Livelihoods And Basic Needs")
        MULTI_PURPOSE_CASH = "multi_purpose_cash", _("Multi Purpose Cash")
        HEALTH = "health", _("Health")
        WATER_SANITATION_AND_HYGIENE = "water_sanitation_and_hygiene", _("Water, Sanitation And Hygiene")
        PROTECTION_GENDER_AND_INCLUSION = "protection_gender_and_inclusion", _("Protection, Gender And Inclusion")
        EDUCATION = "education", _("Education")
        MIGRATION_AND_DISPLACEMENT = "migration_and_displacement", _("Migration And Displacement")
        RISK_REDUCTION_CLIMATE_ADAPTATION_AND_RECOVERY = "risk_reduction_climate_adaptation_and_recovery", _(
            "Risk Reduction, Climate Adaptation And Recovery"
        )
        COMMUNITY_ENGAGEMENT_AND_ACCOUNTABILITY = "community_engagement_and_accountability", _(
            "Community Engagement And Accountability"
        )
        ENVIRONMENT_SUSTAINABILITY = "environment_sustainability", _("Environment Sustainability")
        COORDINATION = "coordination", _("Coordination")
        NATIONAL_SOCIETY_READINESS = "national_society_readiness", _("National Society Readiness")
        ASSESSMENT = "assessment", _("Assessment")
        RESOURCE_MOBILIZATION = "resource_mobilization", _("Resource Mobilization")
        ACTIVATION_OF_CONTINGENCY_PLANS = "activation_of_contingency_plans", _("Activation Of Contingency Plans")
        NATIONAL_SOCIETY_EOC = "national_society_eoc", _("National Society EOC")
        OTHER = "other", _("Other")

    title = models.CharField(max_length=255, verbose_name=_("title"), choices=Title.choices)
    description = models.TextField(verbose_name=_("description"), blank=True, null=True)

    class Meta:
        verbose_name = _("national society action")
        verbose_name_plural = _("national society actions")

    def __str__(self) -> str:
        desc = self.description.replace("-", "").strip()[:60] + "..."
        return "%d (%s) %s" % (self.id, self.title, desc)

    @staticmethod
    def get_image_map(title, request):
        title_static_map = {
            NationalSocietyAction.Title.SHELTER_HOUSING_AND_SETTLEMENTS: "shelter.png",
            NationalSocietyAction.Title.LIVELIHOODS_AND_BASIC_NEEDS: "livelihood.png",
            NationalSocietyAction.Title.HEALTH: "health.png",
            NationalSocietyAction.Title.WATER_SANITATION_AND_HYGIENE: "water.png",
            NationalSocietyAction.Title.PROTECTION_GENDER_AND_INCLUSION: "protection.png",
            NationalSocietyAction.Title.EDUCATION: "education.png",
            NationalSocietyAction.Title.MIGRATION_AND_DISPLACEMENT: "migration.png",
            NationalSocietyAction.Title.RISK_REDUCTION_CLIMATE_ADAPTATION_AND_RECOVERY: "risk.png",
            NationalSocietyAction.Title.ENVIRONMENT_SUSTAINABILITY: "environment.png",
            NationalSocietyAction.Title.NATIONAL_SOCIETY_READINESS: "favicon.png",
            NationalSocietyAction.Title.ASSESSMENT: "favicon.png",
            NationalSocietyAction.Title.COORDINATION: "favicon.png",
            NationalSocietyAction.Title.RESOURCE_MOBILIZATION: "favicon.png",
            NationalSocietyAction.Title.ACTIVATION_OF_CONTINGENCY_PLANS: "favicon.png",
            NationalSocietyAction.Title.NATIONAL_SOCIETY_EOC: "favicon.png",
            NationalSocietyAction.Title.COMMUNITY_ENGAGEMENT_AND_ACCOUNTABILITY: "favicon.png",
            NationalSocietyAction.Title.MULTI_PURPOSE_CASH: "cash.png",
            NationalSocietyAction.Title.OTHER: "favicon.png",
        }
        return request.build_absolute_uri(static(os.path.join("images/dref", title_static_map.get(title, "favicon.png"))))


@reversion.register()
class IdentifiedNeed(models.Model):
    class Title(models.TextChoices):
        SHELTER_HOUSING_AND_SETTLEMENTS = "shelter_housing_and_settlements", _("Shelter Housing And Settlements")
        LIVELIHOODS_AND_BASIC_NEEDS = "livelihoods_and_basic_needs", _("Livelihoods And Basic Needs")
        MULTI_PURPOSE_CASH_GRANTS = "multi_purpose_cash_grants", _("Multi purpose cash grants")
        HEALTH = "health", _("Health")
        WATER_SANITATION_AND_HYGIENE = "water_sanitation_and_hygiene", _("Water, Sanitation And Hygiene")
        PROTECTION_GENDER_AND_INCLUSION = "protection_gender_and_inclusion", _("Protection, Gender And Inclusion")
        EDUCATION = "education", _("Education")
        MIGRATION_AND_DISPLACEMENT = "migration_and_displacement", _("Migration And Displacement")
        RISK_REDUCTION_CLIMATE_ADAPTATION_AND_RECOVERY = "risk_reduction_climate_adaptation_and_recovery", _(
            "Risk Reduction, Climate Adaptation And Recovery"
        )
        COMMUNITY_ENGAGEMENT_AND_ACCOUNTABILITY = "community_engagement_and_accountability", _(
            "Community Engagement And Accountability"
        )
        ENVIRONMENT_SUSTAINABILITY = "environment_sustainability", _("Environment Sustainability")

    title = models.CharField(max_length=255, verbose_name=_("title"), choices=Title.choices)
    description = models.TextField(verbose_name=_("description"), blank=True, null=True)

    class Meta:
        verbose_name = _("identified need")
        verbose_name_plural = _("identified needs")

    @staticmethod
    def get_image_map(title, request):
        title_static_map = {
            IdentifiedNeed.Title.SHELTER_HOUSING_AND_SETTLEMENTS: "shelter.png",
            IdentifiedNeed.Title.LIVELIHOODS_AND_BASIC_NEEDS: "livelihood.png",
            IdentifiedNeed.Title.HEALTH: "health.png",
            IdentifiedNeed.Title.WATER_SANITATION_AND_HYGIENE: "water.png",
            IdentifiedNeed.Title.PROTECTION_GENDER_AND_INCLUSION: "protection.png",
            IdentifiedNeed.Title.MULTI_PURPOSE_CASH_GRANTS: "cash.png",
            IdentifiedNeed.Title.EDUCATION: "education.png",
            IdentifiedNeed.Title.MIGRATION_AND_DISPLACEMENT: "migration.png",
            IdentifiedNeed.Title.RISK_REDUCTION_CLIMATE_ADAPTATION_AND_RECOVERY: "risk.png",
            IdentifiedNeed.Title.ENVIRONMENT_SUSTAINABILITY: "environment.png",
            IdentifiedNeed.Title.COMMUNITY_ENGAGEMENT_AND_ACCOUNTABILITY: "participation_team.png",
        }
        return request.build_absolute_uri(static(os.path.join("images/dref", title_static_map.get(title, "favicon.png"))))


@reversion.register()
class PlannedInterventionIndicators(models.Model):
    title = models.CharField(max_length=255, verbose_name="Title")
    target = models.IntegerField(verbose_name=_("Target"), null=True, blank=True, validators=[MinValueValidator(0)])
    actual = models.IntegerField(verbose_name=_("Actual"), null=True, blank=True, validators=[MinValueValidator(0)])

    class Meta:
        verbose_name = _("planned intervention indicator")
        verbose_name_plural = _("planned intervention indicators")

    def __str__(self):
        return self.title


class PlannedIntervention(models.Model):
    class Title(models.TextChoices):
        SHELTER_HOUSING_AND_SETTLEMENTS = "shelter_housing_and_settlements", _("Shelter Housing And Settlements")
        LIVELIHOODS_AND_BASIC_NEEDS = "livelihoods_and_basic_needs", _("Livelihoods And Basic Needs")
        MULTI_PURPOSE_CASH = "multi_purpose_cash", _("Multi Purpose Cash")
        HEALTH = "health", _("Health")
        WATER_SANITATION_AND_HYGIENE = "water_sanitation_and_hygiene", _("Water, Sanitation And Hygiene")
        PROTECTION_GENDER_AND_INCLUSION = "protection_gender_and_inclusion", _("Protection, Gender And Inclusion")
        EDUCATION = "education", _("Education")
        MIGRATION_AND_DISPLACEMENT = "migration_and_displacement", _("Migration And Displacement")
        RISK_REDUCTION_CLIMATE_ADAPTATION_AND_RECOVERY = "risk_reduction_climate_adaptation_and_recovery", _(
            "Risk Reduction, Climate Adaptation And Recovery"
        )
        COMMUNITY_ENGAGEMENT_AND_ACCOUNTABILITY = "community_engagement_and_accountability", _(
            "Community Engagement And Accountability"
        )
        ENVIRONMENTAL_SUSTAINABILITY = "environmental_sustainability", _("Environmental Sustainability")
        COORDINATION_AND_PARTNERSHIPS = "coordination_and_partnerships", _("Coordination And Partnerships")
        SECRETARIAT_SERVICES = "secretariat_services", _("Secretariat Services")
        NATIONAL_SOCIETY_STRENGTHENING = "national_society_strengthening", _("National Society Strengthening")

    title = models.CharField(max_length=255, verbose_name=_("title"), choices=Title.choices)
    description = models.TextField(verbose_name=_("description"), blank=True, null=True)
    person_targeted = models.IntegerField(
        verbose_name=_("person targeted"),
        null=True,
        blank=True,
        validators=[MinValueValidator(0)],
    )
    person_assisted = models.IntegerField(
        verbose_name=_("person assisted"),
        null=True,
        blank=True,
        validators=[MinValueValidator(0)],
    )
    budget = models.IntegerField(verbose_name=_("budget"), blank=True, null=True, validators=[MinValueValidator(0)])
    male = models.IntegerField(verbose_name=_("male"), blank=True, null=True, validators=[MinValueValidator(0)])
    female = models.IntegerField(verbose_name=_("female"), blank=True, null=True, validators=[MinValueValidator(0)])
    indicators = models.ManyToManyField(
        PlannedInterventionIndicators,
        verbose_name=_("Indicators"),
        blank=True,
    )
    progress_towards_outcome = models.TextField(verbose_name=_("Progress Towards Outcome"), blank=True, null=True)
    narrative_description_of_achievements = models.TextField(
        verbose_name=_("Narrative description of achievements"), blank=True, null=True
    )
    challenges = models.TextField(verbose_name=_("Challenges"), null=True, blank=True)
    lessons_learnt = models.TextField(verbose_name=_("Lessons learnt"), null=True, blank=True)

    class Meta:
        verbose_name = _("planned intervention")
        verbose_name_plural = _("planned interventions")

    @staticmethod
    def get_image_map(title, request):
        title_static_map = {
            PlannedIntervention.Title.SHELTER_HOUSING_AND_SETTLEMENTS: "shelter.png",
            PlannedIntervention.Title.LIVELIHOODS_AND_BASIC_NEEDS: "livelihood.png",
            PlannedIntervention.Title.HEALTH: "health.png",
            PlannedIntervention.Title.WATER_SANITATION_AND_HYGIENE: "water.png",
            PlannedIntervention.Title.PROTECTION_GENDER_AND_INCLUSION: "protection.png",
            PlannedIntervention.Title.EDUCATION: "education.png",
            PlannedIntervention.Title.MIGRATION_AND_DISPLACEMENT: "migration.png",
            PlannedIntervention.Title.RISK_REDUCTION_CLIMATE_ADAPTATION_AND_RECOVERY: "risk.png",
            PlannedIntervention.Title.SECRETARIAT_SERVICES: "work.png",
            PlannedIntervention.Title.NATIONAL_SOCIETY_STRENGTHENING: "independence.png",
            PlannedIntervention.Title.MULTI_PURPOSE_CASH: "cash.png",
            PlannedIntervention.Title.ENVIRONMENTAL_SUSTAINABILITY: "environment.png",
            PlannedIntervention.Title.COMMUNITY_ENGAGEMENT_AND_ACCOUNTABILITY: "participation_team.png",
            PlannedIntervention.Title.COORDINATION_AND_PARTNERSHIPS: "coordination.png",
        }
        return request.build_absolute_uri(static(os.path.join("images/dref", title_static_map.get(title, "favicon.png"))))


@reversion.register()
class RiskSecurity(models.Model):
    client_id = models.CharField(max_length=50, null=True, blank=True, verbose_name=_("client_id"))
    risk = models.TextField(verbose_name=_("Risk"), null=True, blank=True)
    mitigation = models.TextField(verbose_name=_("Mitigation"), null=True, blank=True)


@reversion.register()
class SourceInformation(models.Model):
    client_id = models.CharField(max_length=50, null=True, blank=True, verbose_name=_("client_id"))
    source_name = models.CharField(verbose_name=_("Source Name"), null=True, blank=True, max_length=255)
    source_link = models.CharField(verbose_name=_("Source Link"), null=True, blank=True, max_length=255)


class ProposedActionActivities(models.Model):
    sector = models.ForeignKey(Sector, verbose_name=_("Sector Tag"), on_delete=models.CASCADE)
    activity = models.TextField(verbose_name=_("Activity"), null=True, blank=True)

    class Meta:
        verbose_name = _("Proposed action activity")
        verbose_name_plural = _("Proposed action activities")


class ProposedAction(models.Model):
    class Action(models.IntegerChoices):
        EARLY_ACTION = 1, _("Early Actions")
        EARLY_RESPONSE = 2, _("Early Response")

    proposed_type = models.PositiveIntegerField(
        choices=Action.choices,
        verbose_name=_("dref proposed action"),
    )
    activities = models.ManyToManyField(ProposedActionActivities, verbose_name=_("Activities"), blank=True)
    total_budget = models.PositiveIntegerField(verbose_name=_("Total Purpose Action Budget"), blank=True, null=True)
    total_expenditure = models.PositiveIntegerField(
        verbose_name=_("Expenditure"),
        blank=True,
        null=True,
        help_text=_("Total expenditure for the proposed action"),
    )

    def __str__(self) -> str:
        return f"{self.get_proposed_type_display()}-{self.total_budget}"


# DREF Final Report Alerts: calendar-month offsets (per feature doc).
DREF_FINAL_REPORT_DUE_MONTHS = 3
DREF_FINAL_REPORT_REMINDER_MONTHS_BEFORE_DUE = 1
DREF_FINAL_REPORT_RECURRING_OVERDUE_INTERVAL_MONTHS = 1


@reversion.register()
class Dref(models.Model):
    class DrefType(models.IntegerChoices):
        IMMINENT = 0, _("Imminent")
        ASSESSMENT = 1, _("Assessment")
        RESPONSE = 2, _("Response")
        LOAN = 3, _("Loan")

    class OnsetType(models.IntegerChoices):
        SLOW = 1, _("Slow")
        SUDDEN = 2, _("Sudden")

    class DisasterCategory(models.IntegerChoices):
        YELLOW = 0, _("Yellow")
        ORANGE = 1, _("Orange")
        RED = 2, _("Red")

    class Status(models.IntegerChoices):
        DRAFT = 1, _("Draft")
        """Draft: Initial stage content is being created and is not ready for review."""
        FINALIZING = 2, _("Finalizing")
        """Finalizing: Content is in the translation process from the original language into English."""
        FINALIZED = 3, _("Finalized")
        """Finalized: Translation is completed, content is ready for review, and updates to the original language are locked."""
        APPROVED = 4, _("Approved")
        """Approved: The content has been reviewed, accepted, and is ready for use."""
        FAILED = 5, _("Failed")
        """FAILED: The content translation process has been Failed."""

    created_at = models.DateTimeField(verbose_name=_("created at"), auto_now_add=True)
    modified_at = models.DateTimeField(verbose_name=_("modified at"), default=timezone.now, null=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name=_("created by"),
        on_delete=models.SET_NULL,
        null=True,
        related_name="created_by_dref",
    )
    modified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name=_("modified by"),
        on_delete=models.SET_NULL,
        null=True,
        related_name="modified_by_dref",
    )
    users = models.ManyToManyField(settings.AUTH_USER_MODEL, verbose_name=_("users"), blank=True, related_name="user_dref")
    event = models.ForeignKey[Event](
        Event,
        verbose_name=_("event"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="event_dref",
    )
    title = models.CharField(verbose_name=_("title"), max_length=255)
    title_prefix = models.CharField(verbose_name=_("title prefix"), max_length=255, null=True, blank=True)
    national_society = models.ForeignKey(
        Country,
        verbose_name=_("national_society"),
        on_delete=models.CASCADE,
    )
    disaster_type = models.ForeignKey(
        DisasterType, verbose_name=_("disaster type"), blank=True, null=True, on_delete=models.SET_NULL
    )
    type_of_dref = models.IntegerField(choices=DrefType.choices, verbose_name=_("dref type"), null=True, blank=True)
    type_of_onset = models.IntegerField(choices=OnsetType.choices, verbose_name=_("onset type"), null=True, blank=True)
    # NOTE: Flag to indicate if this is an new dref imminent type
    is_dref_imminent_v2 = models.BooleanField(
        verbose_name=_("Is DREF Imminent V2?"),
        default=False,
        help_text=_("Is this DREF Imminent V2? If yes, it will be used for the new dref imminent type."),
    )
    disaster_category = models.IntegerField(
        choices=DisasterCategory.choices, verbose_name=_("disaster category"), null=True, blank=True
    )
    disaster_category_analysis = models.ForeignKey(
        "DrefFile",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name=_("If available please upload Disaster categorization Analysis"),
        related_name="dref_disaster_category_file",
    )
    targeting_strategy_support_file = models.ForeignKey(
        "DrefFile",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name=_("If available please upload additional support documentation for targeting strategy"),
        related_name="dref_targeting_strategy_support_file",
    )
    status = models.IntegerField(choices=Status.choices, verbose_name=_("status"), default=Status.DRAFT)
    starting_language = models.CharField(
        blank=True,
        null=True,
        verbose_name=_("Starting language"),
        help_text="The language in which this record was first created.",
    )  # NOTE: This field is set at creation with the active language.
    num_assisted = models.IntegerField(
        verbose_name=_("number of assisted"), blank=True, null=True, validators=[MinValueValidator(0)]
    )
    num_affected = models.IntegerField(
        verbose_name=_("number of affected"), blank=True, null=True, validators=[MinValueValidator(0)]
    )
    estimated_number_of_affected_male = models.IntegerField(
        verbose_name=_("estimated number of affected male"), blank=True, null=True, validators=[MinValueValidator(0)]
    )
    estimated_number_of_affected_female = models.IntegerField(
        verbose_name=_("estimated number of affected female"), blank=True, null=True, validators=[MinValueValidator(0)]
    )
    estimated_number_of_affected_girls_under_18 = models.IntegerField(
        verbose_name=_("estimated number of affected girls under 18"), blank=True, null=True, validators=[MinValueValidator(0)]
    )
    estimated_number_of_affected_boys_under_18 = models.IntegerField(
        verbose_name=_("estimated number of affected boys under 18"), blank=True, null=True, validators=[MinValueValidator(0)]
    )
    amount_requested = models.IntegerField(
        verbose_name=_("amount requested"), blank=True, null=True, validators=[MinValueValidator(0)]
    )
    people_in_need = models.IntegerField(
        verbose_name=_("people in need"), blank=True, null=True, validators=[MinValueValidator(0)]
    )
    emergency_appeal_planned = models.BooleanField(verbose_name=_("emergency appeal planned "), null=True, blank=True)
    event_date = models.DateField(
        verbose_name=_("event date"), null=True, blank=True, help_text=_("Date of event/Approximate date of impact")
    )
    event_text = models.TextField(verbose_name=_("event text"), blank=True, null=True)
    ns_respond_date = models.DateField(
        verbose_name=_("ns respond date"), null=True, blank=True, help_text=_("NS anticipatory actions started/NS response")
    )
    did_it_affect_same_area = models.BooleanField(
        null=True, blank=True, help_text=_("Has a similar event affected the same areas in the past?")
    )
    did_it_affect_same_population = models.BooleanField(null=True, blank=True, help_text=_("Did it affect the same population?"))
    affect_same_population_text = models.TextField(blank=True, null=True, verbose_name=_("affect same population text"))
    did_ns_respond = models.BooleanField(null=True, blank=True, default=False, help_text=_("Did NS respond"))
    did_ns_request_fund = models.BooleanField(
        null=True, blank=True, default=False, help_text=_("Did the NS request funding from DREF?")
    )
    ns_request_text = models.TextField(blank=True, null=True, verbose_name=_("ns request text"))
    dref_recurrent_text = models.TextField(verbose_name=_("dref recurrent text"), blank=True, null=True)
    lessons_learned = models.TextField(verbose_name=_("lessons learned"), blank=True, null=True)
    complete_child_safeguarding_risk = models.BooleanField(
        null=True, blank=True, default=False, help_text=_("Did you complete the child safeguarding risk analysis")
    )
    child_safeguarding_risk_level = models.TextField(verbose_name=_("Child safeguarding risk level"), blank=True, null=True)
    event_description = models.TextField(verbose_name=_("event description"), blank=True, null=True)
    anticipatory_actions = models.TextField(
        blank=True,
        null=True,
        verbose_name=_("anticipatory actions"),
        help_text=_("Description of anticipatory actions or imminent disaster"),
    )
    event_scope = models.TextField(blank=True, null=True, verbose_name=_("event scope"), help_text=_("Scope and scale of event"))
    national_society_actions = models.ManyToManyField(
        NationalSocietyAction, verbose_name=_("national society actions"), blank=True
    )
    government_requested_assistance = models.BooleanField(
        null=True, blank=True, help_text=_("Has government requested assistance")
    )
    government_requested_assistance_date = models.DateField(
        verbose_name=_("government requested assistance date"), null=True, blank=True
    )
    national_authorities = models.TextField(verbose_name=_("national authorities"), blank=True, null=True)
    ifrc = models.TextField(verbose_name=_("ifrc"), blank=True, null=True)
    icrc = models.TextField(verbose_name=_("icrc"), blank=True, null=True)
    partner_national_society = models.TextField(verbose_name=_("partner national society"), blank=True, null=True)
    un_or_other_actor = models.TextField(verbose_name=_("un or other"), blank=True, null=True)
    is_there_major_coordination_mechanism = models.BooleanField(
        blank=True,
        null=True,
        verbose_name=_("Is major coordination mechanism"),
    )
    major_coordination_mechanism = models.TextField(
        blank=True,
        null=True,
        verbose_name=_("major coordination mechanism"),
        help_text=_("List major coordination mechanisms in place"),
    )
    needs_identified = models.ManyToManyField(IdentifiedNeed, verbose_name=_("needs identified"), blank=True)
    identified_gaps = models.TextField(
        verbose_name=_("identified gaps"),
        blank=True,
        null=True,
        help_text=_("Any identified gaps/limitations in the assessment"),
    )
    people_assisted = models.TextField(verbose_name=_("people assisted"), blank=True, null=True)
    selection_criteria = models.TextField(
        verbose_name=_("selection criteria"), blank=True, null=True, help_text=_("Selection criteria for affected people")
    )
    entity_affected = models.TextField(
        verbose_name=_("entity affected"),
        blank=True,
        null=True,
        help_text=_("Protection, gender, Inclusion affected in this process"),
    )
    community_involved = models.TextField(
        verbose_name=_("community involved"),
        blank=True,
        null=True,
        help_text=_("Community been involved in the analysis of the process"),
    )
    women = models.IntegerField(verbose_name=_("women"), blank=True, null=True, validators=[MinValueValidator(0)])
    men = models.IntegerField(verbose_name=_("men"), blank=True, null=True, validators=[MinValueValidator(0)])
    girls = models.IntegerField(
        verbose_name=_("girls"),
        help_text=_("Girls under 18"),
        blank=True,
        null=True,
        validators=[MinValueValidator(0)],
    )
    boys = models.IntegerField(
        verbose_name=_("boys"),
        help_text=_("Boys under 18"),
        blank=True,
        null=True,
        validators=[MinValueValidator(0)],
    )
    total_targeted_population = models.IntegerField(
        verbose_name=_("total targeted population"),
        help_text=_("Estimated number of targeted people"),
        blank=True,
        null=True,
        validators=[MinValueValidator(0)],
    )
    disability_people_per = models.FloatField(
        verbose_name=_("disability people per"),
        help_text=_("Estimated % people disability"),
        blank=True,
        null=True,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
    )
    people_per_urban = models.FloatField(
        verbose_name=_("people per urban"),
        help_text=_("Estimated % people Urban"),
        blank=True,
        null=True,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
    )
    people_per_local = models.FloatField(
        verbose_name=_("people per local"),
        help_text=_("Estimated % people Rural"),
        blank=True,
        null=True,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
    )
    people_targeted_with_early_actions = models.IntegerField(
        verbose_name=_("people targeted with early actions"),
        help_text=_("Number of persons targeted with early actions"),
        blank=True,
        null=True,
        validators=[MinValueValidator(0)],
    )
    displaced_people = models.IntegerField(
        verbose_name=_("displaced people"),
        help_text=_("Estimated number of displaced people"),
        blank=True,
        null=True,
        validators=[MinValueValidator(0)],
    )
    operation_objective = models.TextField(
        verbose_name=_("operation objective"),
        help_text=_("Overall objective of the operation"),
        blank=True,
        null=True,
    )
    response_strategy = models.TextField(
        verbose_name=_("response strategy"),
        blank=True,
        null=True,
    )
    planned_interventions = models.ManyToManyField(PlannedIntervention, verbose_name=_("planned intervention"), blank=True)
    did_national_society = models.BooleanField(verbose_name=_("Did National Society"), null=True, blank=True)
    ns_request_date = models.DateField(verbose_name=_("ns request date"), null=True, blank=True)
    submission_to_geneva = models.DateField(verbose_name=_("submission to geneva"), null=True, blank=True)
    date_of_approval = models.DateField(verbose_name=_("date of approval"), null=True, blank=True)
    end_date = models.DateField(verbose_name=_("end date"), null=True, blank=True)
    publishing_date = models.DateField(verbose_name=_("publishing date"), null=True, blank=True)
    operation_timeframe = models.IntegerField(
        verbose_name=_("operation timeframe"),
        null=True,
        blank=True,
        validators=[MinValueValidator(0)],
    )
    # NOTE: Operation Timeframe for Imminent Type: Days
    operation_timeframe_imminent = models.IntegerField(
        verbose_name=_("operation timeframe for imminent type"),
        null=True,
        blank=True,
        validators=[MinValueValidator(0)],
    )
    appeal_code = models.CharField(verbose_name=_("appeal code"), max_length=255, null=True, blank=True)
    glide_codes = ArrayField(models.CharField(max_length=18), verbose_name=_("glide number"), default=list, blank=True)
    ifrc_appeal_manager_name = models.CharField(verbose_name=_("ifrc appeal manager name"), max_length=255, null=True, blank=True)
    ifrc_appeal_manager_email = models.CharField(
        verbose_name=_("ifrc appeal manager email"),
        max_length=255,
        null=True,
        blank=True,
        validators=[EmailValidator()],
    )
    ifrc_appeal_manager_title = models.CharField(
        verbose_name=_("ifrc appeal manager title"), max_length=255, null=True, blank=True
    )
    ifrc_appeal_manager_phone_number = models.CharField(
        verbose_name=_("ifrc appeal manager phone number"), max_length=100, null=True, blank=True
    )
    ifrc_project_manager_name = models.CharField(
        verbose_name=_("ifrc project manager name"), max_length=255, null=True, blank=True
    )
    ifrc_project_manager_email = models.CharField(
        verbose_name=_("ifrc project manager email"),
        max_length=255,
        null=True,
        blank=True,
        validators=[EmailValidator()],
    )
    ifrc_project_manager_title = models.CharField(
        verbose_name=_("ifrc project manager title"), max_length=255, null=True, blank=True
    )
    ifrc_project_manager_phone_number = models.CharField(
        verbose_name=_("ifrc project manager phone number"), max_length=100, null=True, blank=True
    )
    national_society_contact_name = models.CharField(
        verbose_name=_("national society contact name"), max_length=255, null=True, blank=True
    )
    national_society_contact_email = models.CharField(
        verbose_name=_("national society contact email"),
        max_length=255,
        null=True,
        blank=True,
        validators=[EmailValidator()],
    )
    national_society_contact_title = models.CharField(
        verbose_name=_("national society contact title"), max_length=255, null=True, blank=True
    )
    national_society_contact_phone_number = models.CharField(
        verbose_name=_("national society contact phone number"), max_length=100, null=True, blank=True
    )
    national_society_integrity_contact_name = models.CharField(
        verbose_name=_("national society integrity contact name"), max_length=255, null=True, blank=True
    )
    national_society_integrity_contact_email = models.CharField(
        verbose_name=_("national society integrity contact email"),
        max_length=255,
        null=True,
        blank=True,
        validators=[EmailValidator()],
    )
    national_society_integrity_contact_title = models.CharField(
        verbose_name=_("national society integrity contact title"), max_length=255, null=True, blank=True
    )
    national_society_integrity_contact_phone_number = models.CharField(
        verbose_name=_("national society integrity contact phone number"), max_length=100, null=True, blank=True
    )
    national_society_hotline_phone_number = models.CharField(
        verbose_name=_("national society hotline phone number"), max_length=100, null=True, blank=True
    )
    media_contact_name = models.CharField(verbose_name=_("media contact name"), max_length=255, null=True, blank=True)
    media_contact_email = models.CharField(
        verbose_name=_("media contact email"),
        max_length=255,
        null=True,
        blank=True,
        validators=[EmailValidator()],
    )
    media_contact_title = models.CharField(verbose_name=_("media contact title"), max_length=255, null=True, blank=True)
    media_contact_phone_number = models.CharField(
        verbose_name=_("media_contact phone number"), max_length=100, null=True, blank=True
    )
    ifrc_emergency_name = models.CharField(verbose_name=_("ifrc emergency name"), max_length=255, null=True, blank=True)
    ifrc_emergency_email = models.CharField(
        verbose_name=_("ifrc emergency email"),
        max_length=255,
        null=True,
        blank=True,
        validators=[EmailValidator()],
    )
    ifrc_emergency_title = models.CharField(verbose_name=_("ifrc emergency title"), max_length=255, null=True, blank=True)
    ifrc_emergency_phone_number = models.CharField(
        verbose_name=_("ifrc emergency phone number"), max_length=100, null=True, blank=True
    )
    originator_name = models.CharField(verbose_name=_("originator name"), max_length=255, null=True, blank=True)
    originator_email = models.CharField(
        verbose_name=_("originator email"),
        max_length=255,
        null=True,
        blank=True,
        validators=[EmailValidator()],
    )
    originator_title = models.CharField(verbose_name=_("originator title"), max_length=255, null=True, blank=True)
    originator_phone_number = models.CharField(verbose_name=_("originator phone number"), max_length=100, null=True, blank=True)
    regional_focal_point_name = models.CharField(
        verbose_name=_("regional focal point name"), max_length=255, null=True, blank=True
    )
    regional_focal_point_email = models.CharField(
        verbose_name=_("regional focal point email"),
        max_length=255,
        null=True,
        blank=True,
        validators=[EmailValidator()],
    )
    regional_focal_point_title = models.CharField(
        verbose_name=_("regional focal point title"), max_length=255, null=True, blank=True
    )
    regional_focal_point_phone_number = models.CharField(
        verbose_name=_("regional focal point phone number"), max_length=100, null=True, blank=True
    )
    human_resource = models.TextField(
        blank=True,
        null=True,
        verbose_name=_("human resource"),
        help_text=_("how many volunteers and staff involved in the response?"),
    )
    is_volunteer_team_diverse = models.TextField(
        blank=True,
        null=True,
        verbose_name=_("is volunteer team diverse"),
        help_text=_("Does your volunteer team reflect the gender, age, and cultural diversity of the people you’re helping?"),
    )
    is_surge_personnel_deployed = models.BooleanField(blank=True, null=True, verbose_name=_("Is surge personnel deployed"))
    surge_personnel_deployed = models.TextField(
        blank=True, null=True, verbose_name=_("surge personnel deployed"), help_text=_("Will a Surge personnel be deployed?")
    )
    logistic_capacity_of_ns = models.TextField(
        blank=True,
        null=True,
        verbose_name=_("logistic capacity of ns"),
        help_text=_("what is the logistics capacity of the National Society?"),
    )
    safety_concerns = models.TextField(
        blank=True,
        null=True,
        verbose_name=_("safety concerns"),
        help_text=_("Are there any safety/security concerns which may impact the implementation of this operation?"),
    )
    pmer = models.TextField(blank=True, null=True, verbose_name=_("pmer"), help_text=_("Does the NS have PMER capacity?"))
    communication = models.TextField(
        blank=True, null=True, verbose_name=_("organization"), help_text=_("Does the NS have Communications capacity?")
    )
    event_map = models.ForeignKey(
        "DrefFile",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name=_("event map"),
        related_name="event_map_dref",
    )
    images = models.ManyToManyField(
        # null=True is not ok here: null has no effect on ManyToManyField.
        "DrefFile",
        blank=True,
        verbose_name=_("images"),
        related_name="image_dref",
    )
    budget_file = models.ForeignKey(
        "DrefFile",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name=_("budget file"),
        related_name="budget_file_dref",
    )
    budget_file_preview = SecureFileField(verbose_name=_("budget file preview"), null=True, blank=True, upload_to="dref/images/")
    assessment_report = models.ForeignKey(
        "DrefFile",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name=_("Assessment Report"),
        related_name="dref_assessment_report",
    )
    supporting_document = models.ForeignKey(
        "DrefFile",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name=_("Supporting Document"),
        related_name="dref_supporting_document",
    )
    cover_image = models.ForeignKey(
        "DrefFile",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name=_("cover image"),
        related_name="cover_image_dref",
    )
    is_final_report_created = models.BooleanField(
        default=False,
        verbose_name=_("Is final report created"),
    )
    # Final Report Alerts: due date is auto-derived from end_date in save(), not user-editable.
    final_report_due_date = models.DateField(verbose_name=_("final report due date"), null=True, blank=True)
    final_report_implementation_end_alert_sent_at = models.DateTimeField(
        verbose_name=_("final report implementation end alert sent at"), null=True, blank=True
    )
    final_report_reminder_alert_sent_at = models.DateTimeField(
        verbose_name=_("final report reminder alert sent at"), null=True, blank=True
    )
    final_report_overdue_alert_sent_at = models.DateTimeField(
        verbose_name=_("final report overdue alert sent at"), null=True, blank=True
    )
    final_report_recurring_overdue_alert_sent_at = models.DateTimeField(
        verbose_name=_("final report recurring overdue alert last sent at"), null=True, blank=True
    )
    country = models.ForeignKey(
        Country,
        verbose_name=_("country"),
        on_delete=models.CASCADE,
        help_text=_("Affected County"),
        null=True,
        blank=True,
        related_name="dref_country",
    )
    district = models.ManyToManyField(District, blank=True, verbose_name=_("district"))
    risk_security = models.ManyToManyField(RiskSecurity, blank=True, verbose_name=_("Risk Security"))
    has_child_safeguarding_risk_analysis_assessment = models.BooleanField(
        verbose_name=_("Has the child safeguarding risk analysis assessment been completed?"), null=True, blank=True
    )
    risk_security_concern = models.TextField(blank=True, null=True, verbose_name=_("Risk Security Concern"))
    has_anti_fraud_corruption_policy = models.BooleanField(
        verbose_name=_("Has anti-fraud and corruption policy"), null=True, blank=True
    )
    has_sexual_abuse_policy = models.BooleanField(
        verbose_name=_("Has prevention of sexual exploitation and abuse policy"), null=True, blank=True
    )
    has_child_protection_policy = models.BooleanField(
        verbose_name=_("Has child protection/child safeguarding policy"), null=True, blank=True
    )
    has_whistleblower_protection_policy = models.BooleanField(
        verbose_name=_("Has whistleblower protection policy"), null=True, blank=True
    )
    has_anti_sexual_harassment_policy = models.BooleanField(
        verbose_name=_("Has anti-sexual harassment policy"), null=True, blank=True
    )
    is_man_made_event = models.BooleanField(verbose_name=_("Is Man-made Event"), null=True, blank=True)
    __budget_file_id = None
    is_active = models.BooleanField(verbose_name=_("Is Active"), null=True, blank=True)
    source_information = models.ManyToManyField(SourceInformation, blank=True, verbose_name=_("Source Information"))
    proposed_action = models.ManyToManyField(ProposedAction, verbose_name=_("Proposed Action"), blank=True)
    sub_total_cost = models.PositiveIntegerField(verbose_name=_("Sub total Cost"), blank=True, null=True)
    surge_deployment_cost = models.PositiveIntegerField(verbose_name=_("Surge Deployment Cost"), null=True, blank=True)
    indirect_cost = models.PositiveIntegerField(verbose_name=_("Indirect Cost"), null=True, blank=True)
    total_cost = models.PositiveIntegerField(verbose_name=_("Total Cost"), null=True, blank=True)
    hazard_date = models.DateField(
        verbose_name=_("When is the hazard expected to happen?"),
        null=True,
        blank=True,
    )
    hazard_date_and_location = models.TextField(
        verbose_name=_("Hazard Date and Location"),
        help_text=_("When and where is the hazard expected to happen?"),
        null=True,
        blank=True,
    )
    hazard_vulnerabilities_and_risks = models.TextField(
        verbose_name=_("Hazard Vulnerabilities and Risks"),
        help_text=_("Explain the underlying vulnerabilities and risks the hazard poses for at-risk communities?"),
        null=True,
        blank=True,
    )
    scenario_analysis_supporting_document = models.ForeignKey(
        "DrefFile",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name=_("Scenario Analysis Supporting Document"),
        related_name="dref_scenario_supporting_document",
    )
    contingency_plans_supporting_document = models.ForeignKey(
        "DrefFile",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name=_("Contingency Plans Supporting Document"),
        related_name="dref_contingency_plans_supporting_document",
    )
    addressed_humanitarian_impacts = models.TextField(
        verbose_name=_("Addressed Humanitarian Impacts"),
        help_text=_(" Which of the expected severe humanitarian impacts of the hazard are your actions addressing?"),
        null=True,
        blank=True,
    )

    # TYPING
    id: int
    pk: int
    event_id: Optional[int]

    class Meta:
        verbose_name = _("dref")
        verbose_name_plural = _("drefs")

    @classmethod
    def from_db(cls, db, field_names, values):
        # Seed __budget_file_id with the value already persisted in the DB, so a later save()
        # that doesn't actually change budget_file (e.g. one only updating an unrelated field,
        # such as an alert *_sent_at timestamp) isn't mistaken for a brand new budget_file and
        # doesn't needlessly re-read/re-process it (see save() below).
        instance = super().from_db(db, field_names, values)
        instance.__budget_file_id = instance.budget_file_id
        return instance

    def save(self, *args, **kwargs):
        from dref.utils import get_final_report_operation_end_date

        deadline_source = self
        if self.pk and kwargs.get("update_fields"):
            deadline_source = copy.copy(self)
            saved_source = type(self).objects.only("end_date", "appeal_code").get(pk=self.pk)
            for field in ("end_date", "appeal_code"):
                if field not in kwargs["update_fields"]:
                    setattr(deadline_source, field, getattr(saved_source, field))
        # end_date may still be a raw "YYYY-MM-DD" string here (assigned directly, not through a
        # form/serializer), so normalize it before doing date arithmetic.
        end_date = get_final_report_operation_end_date(deadline_source)
        end_date = parse_date(end_date) if isinstance(end_date, str) else end_date
        self.final_report_due_date = end_date + relativedelta(months=DREF_FINAL_REPORT_DUE_MONTHS) if end_date else None
        if kwargs.get("update_fields"):
            kwargs["update_fields"] = set(kwargs["update_fields"]) | {"final_report_due_date"}
        if self.budget_file and self.budget_file_id != self.__budget_file_id:
            try:
                pages = convert_from_bytes(self.budget_file.file.read())
            except Exception:
                # The budget file may no longer be readable from storage (e.g. its blob was
                # deleted). Don't let that crash the whole save; just skip (re)generating the
                # preview for it.
                logger.exception(f"Could not read budget_file (id={self.budget_file_id}) to generate its preview")
            else:
                if len(pages) > 0:
                    budget_file_preview = pages[0]  # get first page
                    filename = f'preview_{self.budget_file.file.name.split("/")[0]}.png'
                    temp_image = open(os.path.join("/tmp", filename), "wb")
                    budget_file_preview.save(temp_image, "PNG")
                    thumb_data = open(os.path.join("/tmp", filename), "rb")
                    self.budget_file_preview.save(filename, thumb_data, save=False)
                else:
                    raise ValidationError({"budget_file": "Sorry cannot generate preview for empty pdf"})
        self.__budget_file_id = self.budget_file_id
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.title} – {self.created_at.date()}, {self.get_status_display()}"

    @staticmethod
    def get_for(user):
        user_id = user.id
        current_user_list = []
        current_user_list.append(user_id)
        return (
            Dref.objects.annotate(
                created_user_list=models.F("created_by"),
                users_list=ArrayAgg("users", filter=models.Q(users__isnull=False)),
                op_users=models.Subquery(
                    DrefOperationalUpdate.objects.filter(dref=models.OuterRef("id"))
                    .order_by()
                    .values("id")
                    .annotate(c=ArrayAgg("users", filter=models.Q(users__isnull=False)))
                    .values("c")[:1]
                ),
                fr_users=models.Subquery(
                    DrefFinalReport.objects.filter(dref=models.OuterRef("id"))
                    .order_by()
                    .values("id")
                    .annotate(c=ArrayAgg("users", filter=models.Q(users__isnull=False)))
                    .values("c")[:1],
                ),
            )
            .filter(
                models.Q(created_user_list=user_id)
                | models.Q(users_list__contains=current_user_list)
                | models.Q(op_users__contains=current_user_list)
                | models.Q(fr_users__contains=current_user_list)
            )
            .distinct()
        )


class DrefFile(models.Model):
    file = SecureFileField(
        verbose_name=_("file"),
        upload_to="dref/images/",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name=_("created_by"),
        on_delete=models.SET_NULL,
        null=True,
    )
    caption = models.CharField(max_length=225, blank=True, null=True)
    client_id = models.CharField(max_length=50, null=True, blank=True)

    class Meta:
        verbose_name = _("dref file")
        verbose_name_plural = _("dref files")

    def clone(self, user):
        clone = copy.deepcopy(self)
        clone.id = None
        clone.client_id = None
        clone.created_by = user
        clone.save()
        return clone


@reversion.register()
class DrefOperationalUpdate(models.Model):
    created_at = models.DateTimeField(verbose_name=_("created at"), auto_now_add=True)
    modified_at = models.DateTimeField(verbose_name=_("modified at"), default=timezone.now, null=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name=_("created by"),
        on_delete=models.SET_NULL,
        null=True,
        related_name="created_by_dref_operational_update",
    )
    modified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name=_("modified by"),
        on_delete=models.SET_NULL,
        null=True,
        related_name="modified_by_dref_operational_update",
    )
    dref = models.ForeignKey(Dref, verbose_name=_("Dref"), on_delete=models.CASCADE)
    title = models.CharField(
        verbose_name=_("title"),
        null=True,
        blank=True,
        max_length=255,
    )
    title_prefix = models.CharField(verbose_name=_("title prefix"), max_length=255, null=True, blank=True)
    national_society = models.ForeignKey(
        Country,
        verbose_name=_("national_society"),
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="national_society_operational_update",
    )
    disaster_type = models.ForeignKey(
        DisasterType, verbose_name=_("disaster type"), blank=True, null=True, on_delete=models.SET_NULL
    )
    type_of_dref = models.IntegerField(choices=Dref.DrefType.choices, verbose_name=_("dref type"), null=True, blank=True)
    type_of_onset = models.IntegerField(choices=Dref.OnsetType.choices, verbose_name=_("onset type"), null=True, blank=True)
    disaster_category = models.IntegerField(
        choices=Dref.DisasterCategory.choices, verbose_name=_("disaster category"), null=True, blank=True
    )
    status = models.IntegerField(choices=Dref.Status.choices, verbose_name=_("status"), default=Dref.Status.DRAFT)
    starting_language = models.CharField(
        blank=True,
        null=True,
        verbose_name=_("Starting language"),
        help_text="The language in which this record was first created.",
    )  # NOTE: This field is set at creation with the active language.
    number_of_people_targeted = models.IntegerField(
        verbose_name=_("Number of people targeted"), blank=True, null=True, validators=[MinValueValidator(0)]
    )
    number_of_people_affected = models.IntegerField(
        verbose_name=_("number of people affected"), blank=True, null=True, validators=[MinValueValidator(0)]
    )
    estimated_number_of_affected_male = models.IntegerField(
        verbose_name=_("estimated number of affected male"), blank=True, null=True, validators=[MinValueValidator(0)]
    )
    estimated_number_of_affected_female = models.IntegerField(
        verbose_name=_("estimated number of affected female"), blank=True, null=True, validators=[MinValueValidator(0)]
    )
    estimated_number_of_affected_girls_under_18 = models.IntegerField(
        verbose_name=_("estimated number of affected girls under 18"), blank=True, null=True, validators=[MinValueValidator(0)]
    )
    estimated_number_of_affected_boys_under_18 = models.IntegerField(
        verbose_name=_("estimated number of affected boys under 18"), blank=True, null=True, validators=[MinValueValidator(0)]
    )
    dref_allocated_so_far = models.IntegerField(
        verbose_name=_("Dref allocated so far"), null=True, blank=True, validators=[MinValueValidator(0)]
    )
    additional_allocation = models.IntegerField(
        verbose_name=_("Additional allocation"), null=True, blank=True, validators=[MinValueValidator(0)]
    )
    total_dref_allocation = models.IntegerField(
        verbose_name=_("Total dref allocation"), null=True, blank=True, validators=[MinValueValidator(0)]
    )
    emergency_appeal_planned = models.BooleanField(verbose_name=_("emergency appeal planned "), null=True, blank=True)
    event_map = models.ForeignKey(
        "DrefFile",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name=_("event map"),
        related_name="event_map_dref_operational_update",
    )
    images = models.ManyToManyField(
        "DrefFile", blank=True, verbose_name=_("images"), related_name="image_dref_operational_update"
    )
    cover_image = models.ForeignKey(
        "DrefFile",
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        verbose_name=_("cover image"),
        related_name="cover_image_dref_operational_update",
    )
    budget_file = models.ForeignKey(
        "DrefFile",
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        verbose_name=_("budget file"),
        related_name="budget_file_dref_operational_update",
    )
    budget_file_preview = SecureFileField(
        verbose_name=_("budget file preview"), null=True, blank=True, upload_to="dref-op-update/images/"
    )
    assessment_report = models.ForeignKey(
        "DrefFile",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name=_("Assessment Report"),
        related_name="dref_operational_update_assessment_report",
    )
    photos = models.ManyToManyField(
        "DrefFile", blank=True, verbose_name=_("images"), related_name="photos_dref_operational_update"
    )
    operational_update_number = models.IntegerField(verbose_name=_("Operational Update Number"), null=True, blank=True)
    reporting_timeframe = models.DateField(verbose_name=_("Reporting Timeframe"), null=True, blank=True)
    update_date = models.DateField(
        null=True,
        blank=True,
        verbose_name=_("Update Date"),
    )
    is_timeframe_extension_required = models.BooleanField(
        null=True, blank=True, verbose_name=_("Is Timeframe Extension Required")
    )
    new_operational_start_date = models.DateField(verbose_name=_("New Operation Start Date"), null=True, blank=True)
    new_operational_end_date = models.DateField(verbose_name=_("New Operation End Date"), null=True, blank=True)
    total_operation_timeframe = models.IntegerField(
        verbose_name=_("Total Operation Timeframe"), null=True, blank=True, validators=[MinValueValidator(0)]
    )
    appeal_code = models.CharField(verbose_name=_("appeal code"), max_length=255, null=True, blank=True)
    glide_codes = ArrayField(models.CharField(max_length=18), verbose_name=_("glide number"), default=list, blank=True)
    ifrc_appeal_manager_name = models.CharField(verbose_name=_("ifrc appeal manager name"), max_length=255, null=True, blank=True)
    ifrc_appeal_manager_email = models.CharField(
        verbose_name=_("ifrc appeal manager email"), max_length=255, null=True, blank=True, validators=[EmailValidator()]
    )
    ifrc_appeal_manager_title = models.CharField(
        verbose_name=_("ifrc appeal manager title"), max_length=255, null=True, blank=True
    )
    ifrc_appeal_manager_phone_number = models.CharField(
        verbose_name=_("ifrc appeal manager phone number"), max_length=100, null=True, blank=True
    )
    ifrc_project_manager_name = models.CharField(
        verbose_name=_("ifrc project manager name"), max_length=255, null=True, blank=True
    )
    ifrc_project_manager_email = models.CharField(
        verbose_name=_("ifrc project manager email"), max_length=255, null=True, blank=True, validators=[EmailValidator()]
    )
    ifrc_project_manager_title = models.CharField(
        verbose_name=_("ifrc project manager title"), max_length=255, null=True, blank=True
    )
    ifrc_project_manager_phone_number = models.CharField(
        verbose_name=_("ifrc project manager phone number"), max_length=100, null=True, blank=True
    )
    national_society_contact_name = models.CharField(
        verbose_name=_("national society contact name"), max_length=255, null=True, blank=True
    )
    national_society_contact_email = models.CharField(
        verbose_name=_("national society contact email"), max_length=255, null=True, blank=True, validators=[EmailValidator()]
    )
    national_society_contact_title = models.CharField(
        verbose_name=_("national society contact title"), max_length=255, null=True, blank=True
    )
    national_society_contact_phone_number = models.CharField(
        verbose_name=_("national society contact phone number"), max_length=100, null=True, blank=True
    )
    national_society_integrity_contact_name = models.CharField(
        verbose_name=_("national society integrity contact name"), max_length=255, null=True, blank=True
    )
    national_society_integrity_contact_email = models.CharField(
        verbose_name=_("national society integrity contact email"),
        max_length=255,
        null=True,
        blank=True,
        validators=[EmailValidator()],
    )
    national_society_integrity_contact_title = models.CharField(
        verbose_name=_("national society integrity contact title"), max_length=255, null=True, blank=True
    )
    national_society_integrity_contact_phone_number = models.CharField(
        verbose_name=_("national society integrity contact phone number"), max_length=100, null=True, blank=True
    )
    national_society_hotline_phone_number = models.CharField(
        verbose_name=_("national society hotline phone number"), max_length=100, null=True, blank=True
    )
    media_contact_name = models.CharField(verbose_name=_("media contact name"), max_length=255, null=True, blank=True)
    media_contact_email = models.CharField(
        verbose_name=_("media contact email"), max_length=255, null=True, blank=True, validators=[EmailValidator()]
    )
    media_contact_title = models.CharField(verbose_name=_("media contact title"), max_length=255, null=True, blank=True)
    media_contact_phone_number = models.CharField(
        verbose_name=_("media_contact phone number"), max_length=100, null=True, blank=True
    )
    ifrc_emergency_name = models.CharField(verbose_name=_("ifrc emergency name"), max_length=255, null=True, blank=True)
    ifrc_emergency_email = models.CharField(
        verbose_name=_("ifrc emergency email"), max_length=255, null=True, blank=True, validators=[EmailValidator()]
    )
    ifrc_emergency_title = models.CharField(verbose_name=_("ifrc emergency title"), max_length=255, null=True, blank=True)
    ifrc_emergency_phone_number = models.CharField(
        verbose_name=_("ifrc emergency phone number"), max_length=100, null=True, blank=True
    )
    regional_focal_point_name = models.CharField(
        verbose_name=_("regional focal point name"), max_length=255, null=True, blank=True
    )
    regional_focal_point_email = models.CharField(
        verbose_name=_("regional focal point email"), max_length=255, null=True, blank=True, validators=[EmailValidator()]
    )
    regional_focal_point_title = models.CharField(
        verbose_name=_("regional focal point title"), max_length=255, null=True, blank=True
    )
    regional_focal_point_phone_number = models.CharField(
        verbose_name=_("regional focal point phone number"), max_length=100, null=True, blank=True
    )
    changing_timeframe_operation = models.BooleanField(null=True, blank=True, verbose_name=_("Changing time operation"))
    changing_operation_strategy = models.BooleanField(null=True, blank=True, verbose_name=_("Changing operation strategy"))
    changing_target_population_of_operation = models.BooleanField(
        null=True, blank=True, verbose_name=_("Changing target population of operation")
    )
    changing_geographic_location = models.BooleanField(null=True, blank=True, verbose_name=_("Changing geographic location"))
    changing_budget = models.BooleanField(null=True, blank=True, verbose_name=_("Changing budget"))
    request_for_second_allocation = models.BooleanField(null=True, blank=True, verbose_name=_("Request for second allocation"))
    summary_of_change = models.TextField(verbose_name=_("Summary of change"), null=True, blank=True)
    has_change_since_request = models.BooleanField(verbose_name=_("Has change since request"), null=True, blank=True)
    event_description = models.TextField(verbose_name=_("Event description"), null=True, blank=True)
    anticipatory_actions = models.TextField(verbose_name=_("Anticipatory actions"), null=True, blank=True)
    event_scope = models.TextField(verbose_name=_("Event scope"), null=True, blank=True)
    national_society_actions = models.ManyToManyField(
        NationalSocietyAction, verbose_name=_("national society actions"), blank=True
    )
    ifrc = models.TextField(verbose_name=_("ifrc"), blank=True, null=True)
    icrc = models.TextField(verbose_name=_("icrc"), blank=True, null=True)
    partner_national_society = models.TextField(verbose_name=_("partner national society"), blank=True, null=True)
    government_requested_assistance = models.BooleanField(
        null=True, blank=True, help_text=_("Has government requested assistance")
    )
    national_authorities = models.TextField(verbose_name=_("national authorities"), blank=True, null=True)
    is_there_un_or_other_actor = models.BooleanField(null=True, blank=True, verbose_name=_("Is there un_or_other_actor"))
    un_or_other_actor = models.TextField(verbose_name=_("un or other"), blank=True, null=True)
    is_there_major_coordination_mechanism = models.BooleanField(
        null=True, blank=True, help_text=_("Is there major coordinate mechanism")
    )
    major_coordination_mechanism = models.TextField(
        blank=True,
        null=True,
        verbose_name=_("major coordination mechanism"),
    )
    needs_identified = models.ManyToManyField(IdentifiedNeed, verbose_name=_("needs identified"), blank=True)
    people_assisted = models.TextField(verbose_name=_("people assisted"), blank=True, null=True)
    selection_criteria = models.TextField(
        verbose_name=_("selection criteria"), blank=True, null=True, help_text=_("Selection criteria for affected people")
    )
    community_involved = models.TextField(
        verbose_name=_("community involved"),
        blank=True,
        null=True,
        help_text=_("Community been involved in the analysis of the process"),
    )
    entity_affected = models.TextField(
        verbose_name=_("entity affected"),
        blank=True,
        null=True,
        help_text=_("Protection, gender, Inclusion affected in this process"),
    )
    women = models.IntegerField(verbose_name=_("women"), blank=True, null=True, validators=[MinValueValidator(0)])
    men = models.IntegerField(verbose_name=_("men"), blank=True, null=True, validators=[MinValueValidator(0)])
    girls = models.IntegerField(
        verbose_name=_("girls"), help_text=_("Girls under 18"), blank=True, null=True, validators=[MinValueValidator(0)]
    )
    boys = models.IntegerField(
        verbose_name=_("boys"), help_text=_("Boys under 18"), blank=True, null=True, validators=[MinValueValidator(0)]
    )
    disability_people_per = models.FloatField(
        verbose_name=_("disability people per"),
        help_text=_("Estimated % people disability"),
        blank=True,
        null=True,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
    )
    people_per_urban = models.FloatField(
        verbose_name=_("people per urban"),
        help_text=_("Estimated % people Urban"),
        blank=True,
        null=True,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
    )
    people_per_local = models.FloatField(
        verbose_name=_("people per local"),
        help_text=_("Estimated % people Rural"),
        blank=True,
        null=True,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
    )
    people_targeted_with_early_actions = models.IntegerField(
        verbose_name=_("people targeted with early actions"), blank=True, null=True, validators=[MinValueValidator(0)]
    )
    displaced_people = models.IntegerField(
        verbose_name=_("displaced people"), blank=True, null=True, validators=[MinValueValidator(0)]
    )
    operation_objective = models.TextField(
        verbose_name=_("operation objective"),
        blank=True,
        null=True,
    )
    response_strategy = models.TextField(
        verbose_name=_("response strategy"),
        blank=True,
        null=True,
    )
    planned_interventions = models.ManyToManyField(PlannedIntervention, verbose_name=_("planned intervention"), blank=True)
    country = models.ForeignKey(
        Country,
        verbose_name=_("country"),
        on_delete=models.CASCADE,
        help_text=_("Affected County"),
        null=True,
        blank=True,
        related_name="operational_update_country",
    )
    district = models.ManyToManyField(District, blank=True, verbose_name=_("district"))
    users = models.ManyToManyField(
        settings.AUTH_USER_MODEL, verbose_name=_("users"), blank=True, related_name="user_dref_operational_update"
    )
    risk_security = models.ManyToManyField(RiskSecurity, blank=True, verbose_name=_("Risk Security"))
    risk_security_concern = models.TextField(blank=True, null=True, verbose_name=_("Risk Security Concern"))
    has_anti_fraud_corruption_policy = models.BooleanField(
        verbose_name=_("Has anti-fraud and corruption policy"), null=True, blank=True
    )
    has_sexual_abuse_policy = models.BooleanField(
        verbose_name=_("Has prevention of sexual exploitation and abuse policy"), null=True, blank=True
    )
    has_child_protection_policy = models.BooleanField(
        verbose_name=_("Has child protection/child safeguarding policy"), null=True, blank=True
    )
    has_whistleblower_protection_policy = models.BooleanField(
        verbose_name=_("Has whistleblower protection policy"), null=True, blank=True
    )
    has_anti_sexual_harassment_policy = models.BooleanField(
        verbose_name=_("Has anti-sexual harassment policy"), null=True, blank=True
    )
    has_child_safeguarding_risk_analysis_assessment = models.BooleanField(
        verbose_name=_("Has the child safeguarding risk analysis assessment been completed?"), null=True, blank=True
    )

    has_forecasted_event_materialize = models.BooleanField(
        verbose_name=_("Has Forecasted Event Materialize"), null=True, blank=True
    )
    anticipatory_to_response = models.TextField(
        verbose_name=_("Please explain how is the operation is transitioning from Anticipatory to Response"),
        null=True,
        blank=True,
    )
    specified_trigger_met = models.TextField(verbose_name=_("Specified Trigger Met"), null=True, blank=True)
    people_in_need = models.IntegerField(
        verbose_name=_("people in need"), blank=True, null=True, validators=[MinValueValidator(0)]
    )
    event_date = models.DateField(
        verbose_name=_("event date"),
        null=True,
        blank=True,
    )
    ns_respond_date = models.DateField(
        verbose_name=_("ns respond date"),
        null=True,
        blank=True,
    )
    did_ns_respond = models.BooleanField(null=True, blank=True, default=False, help_text=_("Did NS respond"))
    total_targeted_population = models.IntegerField(
        verbose_name=_("total targeted population"), blank=True, null=True, validators=[MinValueValidator(0)]
    )
    has_event_occurred = models.BooleanField(null=True, blank=True, help_text=_("Has Event occurred"))
    reporting_start_date = models.DateField(verbose_name=_("Reporting Time Start Date"), null=True, blank=True)
    reporting_end_date = models.DateField(verbose_name=_("Reporting Time End Date"), null=True, blank=True)
    human_resource = models.TextField(
        blank=True,
        null=True,
        verbose_name=_("human resource"),
        help_text=_("how many volunteers and staff involved in the response?"),
    )
    is_volunteer_team_diverse = models.TextField(
        blank=True,
        null=True,
        verbose_name=_("is volunteer team diverse"),
        help_text=_("Does your volunteer team reflect the gender, age, and cultural diversity of the people you’re helping?"),
    )
    is_surge_personnel_deployed = models.BooleanField(blank=True, null=True, verbose_name=_("Is surge personnel deployed"))
    surge_personnel_deployed = models.TextField(
        blank=True, null=True, verbose_name=_("surge personnel deployed"), help_text=_("Will a Surge personnel be deployed?")
    )
    logistic_capacity_of_ns = models.TextField(
        blank=True,
        null=True,
        verbose_name=_("logistic capacity of ns"),
        help_text=_("what is the logistics capacity of the National Society?"),
    )
    safety_concerns = models.TextField(
        blank=True,
        null=True,
        verbose_name=_("safety concerns"),
        help_text=_("Are there any safety/security concerns which may impact the implementation of this operation?"),
    )
    pmer = models.TextField(blank=True, null=True, verbose_name=_("pmer"), help_text=_("Does the NS have PMER capacity?"))
    communication = models.TextField(
        blank=True, null=True, verbose_name=_("organization"), help_text=_("Does the NS have Communications capacity?")
    )
    # Fields only for DrefType: LOAN
    ns_request_date = models.DateField(
        verbose_name=_("Ns request date"),
        null=True,
        blank=True,
    )
    date_of_approval = models.DateField(
        verbose_name=_("Date of Approval"),
        null=True,
        blank=True,
    )
    identified_gaps = models.TextField(
        verbose_name=_("identified gaps"),
        blank=True,
        null=True,
        help_text=_("Any identified gaps/limitations in the assessment"),
    )
    is_man_made_event = models.BooleanField(verbose_name=_("Is Man-made Event"), null=True, blank=True)
    event_text = models.TextField(verbose_name=_("event text"), blank=True, null=True)
    did_national_society = models.BooleanField(verbose_name=_("Did National Society"), null=True, blank=True)
    reporting_start_date = models.DateField(verbose_name=_("Reporting Start Date"), null=True, blank=True)
    reporting_end_date = models.DateField(verbose_name=_("Reporting End Date"), null=True, blank=True)
    source_information = models.ManyToManyField(SourceInformation, blank=True, verbose_name=_("Source Information"))
    __budget_file_id = None

    # TYPING
    id: int
    budget_file_id: int | None

    class Meta:
        verbose_name = _("Dref Operational Update")
        verbose_name_plural = _("Dref Operational Updates")

    @classmethod
    def from_db(cls, db, field_names, values):
        # Seed __budget_file_id with the value already persisted in the DB, so a later save()
        # that doesn't actually change budget_file (e.g. one only updating an unrelated field,
        # such as its status) isn't mistaken for a brand new budget_file and doesn't needlessly
        # re-read/re-process it (see save() below).
        instance = super().from_db(db, field_names, values)
        instance.__budget_file_id = instance.budget_file_id
        return instance

    def save(self, *args, **kwargs):
        previous_appeal_code = (
            type(self).objects.filter(pk=self.pk).values_list("appeal_code", flat=True).first() if self.pk else None
        )
        if self.budget_file and self.budget_file_id != self.__budget_file_id:
            try:
                pages = convert_from_bytes(self.budget_file.file.read())
            except Exception:
                # The budget file may no longer be readable from storage (e.g. its blob was
                # deleted). Don't let that crash the whole save; just skip (re)generating the
                # preview for it.
                logger.exception(f"Could not read budget_file (id={self.budget_file_id}) to generate its preview")
            else:
                if len(pages) > 0:
                    budget_file_preview = pages[0]  # get first page
                    filename = f'preview_{self.budget_file.file.name.split("/")[0]}.png'
                    temp_image = open(os.path.join("/tmp", filename), "wb")
                    budget_file_preview.save(temp_image, "PNG")
                    thumb_data = open(os.path.join("/tmp", filename), "rb")
                    self.budget_file_preview.save(filename, thumb_data, save=False)
                else:
                    raise ValidationError({"budget_file": "Sorry cannot generate preview for empty pdf"})

        self.__budget_file_id = self.budget_file_id
        super().save(*args, **kwargs)
        appeal_code = type(self).objects.values_list("appeal_code", flat=True).get(pk=self.pk)
        update_final_report_due_dates([previous_appeal_code, appeal_code])

    @staticmethod
    def get_for(user):
        # get the user in dref
        from dref.utils import get_dref_users

        dref_users = get_dref_users()
        current_user_dref = []
        for dref in dref_users:
            for dref_user in dref["users"]:
                if user.id == dref_user:
                    current_user_dref.append(dref)
        current_user_dref_id = []
        for dref in current_user_dref:
            current_user_dref_id.append(dref["id"])
        op_update_users = DrefOperationalUpdate.objects.filter(dref__in=current_user_dref_id).distinct()
        op_update_created_by = DrefOperationalUpdate.objects.filter(created_by=user).distinct()
        union_query = op_update_users.union(op_update_created_by)
        return DrefOperationalUpdate.objects.filter(id__in=union_query.values("id")).distinct()


def update_final_report_due_dates(appeal_codes):
    from dref.utils import get_final_report_operation_end_date

    for dref in Dref.objects.filter(appeal_code__in=[code for code in appeal_codes if code]).iterator():
        end_date = get_final_report_operation_end_date(dref)
        due_date = end_date + relativedelta(months=DREF_FINAL_REPORT_DUE_MONTHS) if end_date else None
        Dref.objects.filter(pk=dref.pk).update(final_report_due_date=due_date)


@receiver(post_delete, sender=DrefOperationalUpdate)
def update_final_report_due_dates_after_operational_update_delete(sender, instance, **kwargs):
    update_final_report_due_dates([instance.appeal_code])


@reversion.register()
class DrefFinalReport(models.Model):
    created_at = models.DateTimeField(verbose_name=_("created at"), auto_now_add=True)
    modified_at = models.DateTimeField(verbose_name=_("modified at"), default=timezone.now, null=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name=_("created by"),
        on_delete=models.SET_NULL,
        null=True,
        related_name="created_by_dref_final_report",
    )
    modified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name=_("modified by"),
        on_delete=models.SET_NULL,
        null=True,
        related_name="modified_by_dref_final_report",
    )
    dref = models.OneToOneField(Dref, verbose_name=_("Dref"), on_delete=models.CASCADE)
    title = models.CharField(
        verbose_name=_("title"),
        null=True,
        blank=True,
        max_length=255,
    )
    title_prefix = models.CharField(verbose_name=_("title prefix"), max_length=255, null=True, blank=True)
    national_society = models.ForeignKey(
        Country,
        verbose_name=_("national_society"),
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="national_society_final_report",
    )
    disaster_type = models.ForeignKey(
        DisasterType, verbose_name=_("disaster type"), blank=True, null=True, on_delete=models.SET_NULL
    )
    type_of_dref = models.IntegerField(choices=Dref.DrefType.choices, verbose_name=_("dref type"), null=True, blank=True)
    type_of_onset = models.IntegerField(choices=Dref.OnsetType.choices, verbose_name=_("onset type"), null=True, blank=True)
    disaster_category = models.IntegerField(
        choices=Dref.DisasterCategory.choices, verbose_name=_("disaster category"), null=True, blank=True
    )
    status = models.IntegerField(choices=Dref.Status.choices, verbose_name=_("status"), default=Dref.Status.DRAFT)
    starting_language = models.CharField(
        blank=True,
        null=True,
        verbose_name=_("Starting language"),
        help_text="The language in which this record was first created.",
    )  # NOTE: This field is set at creation with the active language.
    number_of_people_targeted = models.IntegerField(
        verbose_name=_("Number of people targeted"), blank=True, null=True, validators=[MinValueValidator(0)]
    )
    number_of_people_affected = models.IntegerField(
        verbose_name=_("number of people affected"), blank=True, null=True, validators=[MinValueValidator(0)]
    )
    estimated_number_of_affected_male = models.IntegerField(
        verbose_name=_("estimated number of affected male"), blank=True, null=True, validators=[MinValueValidator(0)]
    )
    estimated_number_of_affected_female = models.IntegerField(
        verbose_name=_("estimated number of affected female"), blank=True, null=True, validators=[MinValueValidator(0)]
    )
    estimated_number_of_affected_girls_under_18 = models.IntegerField(
        verbose_name=_("estimated number of affected girls under 18"), blank=True, null=True, validators=[MinValueValidator(0)]
    )
    estimated_number_of_affected_boys_under_18 = models.IntegerField(
        verbose_name=_("estimated number of affected boys under 18"), blank=True, null=True, validators=[MinValueValidator(0)]
    )
    total_dref_allocation = models.IntegerField(
        verbose_name=_("Total dref allocation"), null=True, blank=True, validators=[MinValueValidator(0)]
    )
    date_of_publication = models.DateField(verbose_name=_("Date of publication"), blank=True, null=True)
    total_operation_timeframe = models.IntegerField(
        verbose_name=_("Total Operation Timeframe"), null=True, blank=True, validators=[MinValueValidator(0)]
    )
    # NOTE: Total operation Timeframe for Imminent Type: Days
    total_operation_timeframe_imminent = models.IntegerField(
        verbose_name=_("total operation timeframe for imminent type"), null=True, blank=True, validators=[MinValueValidator(0)]
    )
    operation_start_date = models.DateField(verbose_name=_("Operation Start Date"), null=True, blank=True)
    appeal_code = models.CharField(verbose_name=_("appeal code"), max_length=255, null=True, blank=True)
    glide_codes = ArrayField(models.CharField(max_length=18), verbose_name=_("glide number"), default=list, blank=True)
    ifrc_appeal_manager_name = models.CharField(verbose_name=_("ifrc appeal manager name"), max_length=255, null=True, blank=True)
    ifrc_appeal_manager_email = models.CharField(
        verbose_name=_("ifrc appeal manager email"), max_length=255, null=True, blank=True, validators=[EmailValidator()]
    )
    ifrc_appeal_manager_title = models.CharField(
        verbose_name=_("ifrc appeal manager title"), max_length=255, null=True, blank=True
    )
    ifrc_appeal_manager_phone_number = models.CharField(
        verbose_name=_("ifrc appeal manager phone number"), max_length=100, null=True, blank=True
    )
    ifrc_project_manager_name = models.CharField(
        verbose_name=_("ifrc project manager name"), max_length=255, null=True, blank=True
    )
    ifrc_project_manager_email = models.CharField(
        verbose_name=_("ifrc project manager email"), max_length=255, null=True, blank=True, validators=[EmailValidator()]
    )
    ifrc_project_manager_title = models.CharField(
        verbose_name=_("ifrc project manager title"), max_length=255, null=True, blank=True
    )
    ifrc_project_manager_phone_number = models.CharField(
        verbose_name=_("ifrc project manager phone number"), max_length=100, null=True, blank=True
    )
    national_society_contact_name = models.CharField(
        verbose_name=_("national society contact name"), max_length=255, null=True, blank=True
    )
    national_society_contact_email = models.CharField(
        verbose_name=_("national society contact email"), max_length=255, null=True, blank=True, validators=[EmailValidator()]
    )
    national_society_contact_title = models.CharField(
        verbose_name=_("national society contact title"), max_length=255, null=True, blank=True
    )
    national_society_contact_phone_number = models.CharField(
        verbose_name=_("national society contact phone number"), max_length=100, null=True, blank=True
    )
    national_society_integrity_contact_name = models.CharField(
        verbose_name=_("national society integrity contact name"), max_length=255, null=True, blank=True
    )
    national_society_integrity_contact_email = models.CharField(
        verbose_name=_("national society integrity contact email"),
        max_length=255,
        null=True,
        blank=True,
        validators=[EmailValidator()],
    )
    national_society_integrity_contact_title = models.CharField(
        verbose_name=_("national society integrity contact title"), max_length=255, null=True, blank=True
    )
    national_society_integrity_contact_phone_number = models.CharField(
        verbose_name=_("national society integrity contact phone number"), max_length=100, null=True, blank=True
    )
    national_society_hotline_phone_number = models.CharField(
        verbose_name=_("national society hotline phone number"), max_length=100, null=True, blank=True
    )
    ifrc_emergency_name = models.CharField(verbose_name=_("ifrc emergency name"), max_length=255, null=True, blank=True)
    ifrc_emergency_email = models.CharField(
        verbose_name=_("ifrc emergency email"), max_length=255, null=True, blank=True, validators=[EmailValidator()]
    )
    ifrc_emergency_title = models.CharField(verbose_name=_("ifrc emergency title"), max_length=255, null=True, blank=True)
    ifrc_emergency_phone_number = models.CharField(
        verbose_name=_("ifrc emergency phone number"), max_length=100, null=True, blank=True
    )
    media_contact_name = models.CharField(verbose_name=_("media contact name"), max_length=255, null=True, blank=True)
    media_contact_email = models.CharField(
        verbose_name=_("media contact email"), max_length=255, null=True, blank=True, validators=[EmailValidator()]
    )
    media_contact_title = models.CharField(verbose_name=_("media contact title"), max_length=255, null=True, blank=True)
    media_contact_phone_number = models.CharField(
        verbose_name=_("media_contact phone number"), max_length=100, null=True, blank=True
    )
    regional_focal_point_name = models.CharField(
        verbose_name=_("regional focal point name"), max_length=255, null=True, blank=True
    )
    regional_focal_point_email = models.CharField(
        verbose_name=_("regional focal point email"), max_length=255, null=True, blank=True, validators=[EmailValidator()]
    )
    regional_focal_point_title = models.CharField(
        verbose_name=_("regional focal point title"), max_length=255, null=True, blank=True
    )
    regional_focal_point_phone_number = models.CharField(
        verbose_name=_("regional focal point phone number"), max_length=100, null=True, blank=True
    )
    event_map = models.ForeignKey(
        "DrefFile",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name=_("event map"),
        related_name="event_map_dref_final_report",
    )
    photos = models.ManyToManyField("DrefFile", blank=True, verbose_name=_("images"), related_name="photos_dref_final_report")
    assessment_report = models.ForeignKey(
        "DrefFile",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name=_("Assessment Report"),
        related_name="dref_final_report_assessment_report",
    )
    event_description = models.TextField(verbose_name=_("Event description"), null=True, blank=True)
    anticipatory_actions = models.TextField(verbose_name=_("Anticipatory actions"), null=True, blank=True)
    event_scope = models.TextField(verbose_name=_("Event scope"), null=True, blank=True)
    ifrc = models.TextField(verbose_name=_("ifrc"), blank=True, null=True)
    icrc = models.TextField(verbose_name=_("icrc"), blank=True, null=True)
    partner_national_society = models.TextField(verbose_name=_("partner national society"), blank=True, null=True)
    government_requested_assistance = models.BooleanField(
        null=True, blank=True, help_text=_("Has government requested assistance")
    )
    national_authorities = models.TextField(verbose_name=_("national authorities"), blank=True, null=True)
    un_or_other_actor = models.TextField(verbose_name=_("un or other"), blank=True, null=True)
    major_coordination_mechanism = models.TextField(
        blank=True,
        null=True,
        verbose_name=_("major coordination mechanism"),
    )
    needs_identified = models.ManyToManyField(IdentifiedNeed, verbose_name=_("needs identified"), blank=True)
    people_assisted = models.TextField(verbose_name=_("people assisted"), blank=True, null=True)
    selection_criteria = models.TextField(
        verbose_name=_("selection criteria"), blank=True, null=True, help_text=_("Selection criteria for affected people")
    )
    community_involved = models.TextField(
        verbose_name=_("community involved"),
        blank=True,
        null=True,
        help_text=_("Community been involved in the analysis of the process"),
    )
    entity_affected = models.TextField(
        verbose_name=_("entity affected"),
        blank=True,
        null=True,
        help_text=_("Protection, gender, Inclusion affected in this process"),
    )
    change_in_operational_strategy = models.BooleanField(
        verbose_name=_("Change in operational strategy"),
        default=False,
    )
    change_in_operational_strategy_text = models.TextField(
        verbose_name=_("Change in operational strategy"), null=True, blank=True
    )
    women = models.IntegerField(
        verbose_name=_("women"),
        blank=True,
        null=True,
        validators=[MinValueValidator(0)],
    )
    men = models.IntegerField(
        verbose_name=_("men"),
        blank=True,
        null=True,
        validators=[MinValueValidator(0)],
    )
    girls = models.IntegerField(
        verbose_name=_("girls"),
        help_text=_("Girls under 18"),
        blank=True,
        null=True,
        validators=[MinValueValidator(0)],
    )
    boys = models.IntegerField(
        verbose_name=_("boys"),
        help_text=_("Boys under 18"),
        blank=True,
        null=True,
        validators=[MinValueValidator(0)],
    )
    disability_people_per = models.FloatField(
        verbose_name=_("disability people per"),
        blank=True,
        null=True,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
    )
    people_per_urban = models.FloatField(
        verbose_name=_("people per urban"),
        blank=True,
        null=True,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
    )
    people_per_local = models.FloatField(
        verbose_name=_("people per local"),
        blank=True,
        null=True,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
    )
    people_targeted_with_early_actions = models.IntegerField(
        verbose_name=_("people targeted with early actions"),
        blank=True,
        null=True,
        validators=[MinValueValidator(0)],
    )
    displaced_people = models.IntegerField(
        verbose_name=_("displaced people"), blank=True, null=True, validators=[MinValueValidator(0)]
    )
    operation_objective = models.TextField(
        verbose_name=_("operation objective"),
        blank=True,
        null=True,
    )
    response_strategy = models.TextField(
        verbose_name=_("response strategy"),
        blank=True,
        null=True,
    )
    want_to_report = models.BooleanField(
        verbose_name=_("Want to report"),
        default=False,
    )
    additional_national_society_actions = models.TextField(
        verbose_name=_("Additional National Societies Actions"), null=True, blank=True
    )
    planned_interventions = models.ManyToManyField(PlannedIntervention, verbose_name=_("planned intervention"), blank=True)
    country = models.ForeignKey(
        Country,
        verbose_name=_("country"),
        on_delete=models.CASCADE,
        help_text=_("Affected County"),
        null=True,
        blank=True,
        related_name="final_report_country",
    )
    district = models.ManyToManyField(District, blank=True, verbose_name=_("district"))
    users = models.ManyToManyField(
        settings.AUTH_USER_MODEL, verbose_name=_("users"), blank=True, related_name="user_dref_final_report"
    )
    images = models.ManyToManyField("DrefFile", blank=True, verbose_name=_("images"), related_name="image_dref_final_report")
    cover_image = models.ForeignKey(
        "DrefFile",
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        verbose_name=_("cover image"),
        related_name="cover_image_dref_final_report",
    )
    is_there_major_coordination_mechanism = models.BooleanField(
        null=True, blank=True, help_text=_("Is there major coordinate mechanism")
    )
    major_coordination_mechanism = models.TextField(
        blank=True,
        null=True,
        verbose_name=_("major coordination mechanism"),
    )
    total_targeted_population = models.IntegerField(
        verbose_name=_("total targeted population"), blank=True, null=True, validators=[MinValueValidator(0)]
    )
    risk_security = models.ManyToManyField(RiskSecurity, blank=True, verbose_name=_("Risk Security"))
    has_child_safeguarding_risk_analysis_assessment = models.BooleanField(
        verbose_name=_("Has the child safeguarding risk analysis assessment been completed?"), null=True, blank=True
    )
    risk_security_concern = models.TextField(blank=True, null=True, verbose_name=_("Risk Security Concern"))
    has_anti_fraud_corruption_policy = models.BooleanField(
        verbose_name=_("Has anti-fraud and corruption policy"), null=True, blank=True
    )
    has_sexual_abuse_policy = models.BooleanField(
        verbose_name=_("Has prevention of sexual exploitation and abuse policy"), null=True, blank=True
    )
    has_child_protection_policy = models.BooleanField(
        verbose_name=_("Has child protection/child safeguarding policy"), null=True, blank=True
    )
    has_whistleblower_protection_policy = models.BooleanField(
        verbose_name=_("Has whistleblower protection policy"), null=True, blank=True
    )
    has_anti_sexual_harassment_policy = models.BooleanField(
        verbose_name=_("Has anti-sexual harassment policy"), null=True, blank=True
    )
    event_date = models.DateField(
        verbose_name=_("event date"), null=True, blank=True, help_text=_("Date of event/Approximate date of impact")
    )
    national_society_actions = models.ManyToManyField(
        NationalSocietyAction, verbose_name=_("national society actions"), blank=True
    )
    people_in_need = models.IntegerField(
        verbose_name=_("people in need"), blank=True, null=True, validators=[MinValueValidator(0)]
    )
    event_text = models.TextField(verbose_name=_("event text"), blank=True, null=True)
    ns_respond_date = models.DateField(
        verbose_name=_("ns respond date"), null=True, blank=True, help_text=_("NS anticipatory actions started/NS response")
    )
    did_national_society = models.BooleanField(verbose_name=_("Did National Society"), null=True, blank=True)
    financial_report = models.ForeignKey(
        "DrefFile",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name=_("financial report"),
        related_name="financial_report_dref_final_report",
    )
    financial_report_preview = SecureFileField(
        verbose_name=_("financial preview"), null=True, blank=True, upload_to="dref/images/"
    )
    num_assisted = models.IntegerField(
        verbose_name=_("number of assisted"), blank=True, null=True, validators=[MinValueValidator(0)]
    )
    assisted_num_of_women = models.IntegerField(
        verbose_name=_("Number of women assisted"),
        blank=True,
        null=True,
        validators=[MinValueValidator(0)],
    )
    assisted_num_of_men = models.IntegerField(
        verbose_name=_("Number of men assisted"),
        blank=True,
        null=True,
        validators=[MinValueValidator(0)],
    )
    assisted_num_of_girls_under_18 = models.IntegerField(
        verbose_name=_("Number of girls under 18 assisted"),
        blank=True,
        null=True,
        validators=[MinValueValidator(0)],
    )
    assisted_num_of_boys_under_18 = models.IntegerField(
        verbose_name=_("Number of boys under 18 assisted"),
        blank=True,
        null=True,
        validators=[MinValueValidator(0)],
    )
    has_national_society_conducted = models.BooleanField(
        verbose_name=_("Has national society conducted any intervention"), null=True, blank=True
    )
    national_society_conducted_description = models.TextField(
        verbose_name=_("National Society conducted description"), null=True, blank=True
    )
    financial_report_description = models.TextField(verbose_name=_("Financial Report Description"), null=True, blank=True)
    date_of_approval = models.DateField(
        verbose_name=_("Date of Approval"),
        null=True,
        blank=True,
    )
    main_donors = models.TextField(verbose_name=_("Main Donors"), null=True, blank=True)
    operation_end_date = models.DateField(verbose_name=_("Operation End Date"), null=True, blank=True)
    source_information = models.ManyToManyField(SourceInformation, blank=True, verbose_name=_("Source Information"))
    # NOTE: Flag to indicate if this is an new dref imminent type
    is_dref_imminent_v2 = models.BooleanField(
        verbose_name=_("Is DREF Imminent V2?"),
        default=False,
    )
    mitigation_efforts_and_achievements = models.TextField(
        verbose_name=_("Mitigation Efforts and Achievements"),
        null=True,
        blank=True,
    )
    lessons_learned_and_challenges = models.TextField(
        verbose_name=_("Lessons learnt and challenges"),
        blank=True,
        null=True,
    )
    proposed_action = models.ManyToManyField(ProposedAction, verbose_name=_("Proposed Action"), blank=True)
    sub_total_cost = models.PositiveIntegerField(verbose_name=_("Sub total Cost"), blank=True, null=True)
    sub_total_expenditure_cost = models.PositiveIntegerField(
        verbose_name=_("Sub total Expenditure Cost"),
        blank=True,
        null=True,
    )
    surge_deployment_cost = models.PositiveIntegerField(verbose_name=_("Surge Deployment Cost"), null=True, blank=True)
    surge_deployment_expenditure_cost = models.PositiveIntegerField(
        verbose_name=_("Surge Deployment Expenditure Cost"),
        null=True,
        blank=True,
    )
    indirect_cost = models.PositiveIntegerField(verbose_name=_("Indirect Cost"), null=True, blank=True)
    indirect_expenditure_cost = models.PositiveIntegerField(
        verbose_name=_("Indirect Expenditure Cost"),
        null=True,
        blank=True,
    )
    total_cost = models.PositiveIntegerField(verbose_name=_("Total Cost"), null=True, blank=True)
    total_expenditure_cost = models.PositiveIntegerField(
        verbose_name=_("Total Expenditure Cost"),
        null=True,
        blank=True,
    )
    __financial_report_id = None

    # TYPING
    id: int

    class Meta:
        verbose_name = _("Dref Final Report")
        verbose_name_plural = _("Dref Final Reports")

    @classmethod
    def from_db(cls, db, field_names, values):
        # Seed __financial_report_id with the value already persisted in the DB, so a later
        # save() that doesn't actually change financial_report (e.g. one only updating an
        # unrelated field, such as its status) isn't mistaken for a brand new financial_report
        # and doesn't needlessly re-read/re-process it (see save() below).
        instance = super().from_db(db, field_names, values)
        instance.__financial_report_id = instance.financial_report_id
        return instance

    def save(self, *args, **kwargs):
        if self.financial_report_id and self.financial_report_id != self.__financial_report_id:
            try:
                pages = convert_from_bytes(self.financial_report.file.read())
            except Exception:
                # The financial report may no longer be readable from storage (e.g. its blob
                # was deleted). Don't let that crash the whole save; just skip (re)generating
                # the preview for it.
                logger.exception(f"Could not read financial_report (id={self.financial_report_id}) to generate its preview")
            else:
                if len(pages) > 0:
                    financial_report_preview = pages[0]  # get first page
                    filename = f'preview_{self.financial_report.file.name.split("/")[0]}.png'
                    temp_image = open(os.path.join("/tmp", filename), "wb")
                    financial_report_preview.save(temp_image, "PNG")
                    thumb_data = open(os.path.join("/tmp", filename), "rb")
                    self.financial_report_preview.save(filename, thumb_data, save=False)
                else:
                    raise ValidationError({"financial_report": "Sorry cannot generate preview for empty pdf"})

        self.__financial_report_id = self.financial_report_id
        super().save(*args, **kwargs)

    @staticmethod
    def get_for(user, status=None):
        from dref.utils import get_dref_users

        # get the user in dref
        dref_users = get_dref_users()
        current_user_dref = []
        for dref in dref_users:
            for dref_user in dref["users"]:
                if user.id == dref_user:
                    current_user_dref.append(dref)
        current_user_dref_id = []
        for dref in current_user_dref:
            current_user_dref_id.append(dref["id"])
        final_report_users = DrefFinalReport.objects.filter(
            dref__in=current_user_dref_id,
        ).distinct()
        final_report_created_by = DrefFinalReport.objects.filter(created_by=user).distinct()
        union_query = final_report_users.union(final_report_created_by)
        queryset = DrefFinalReport.objects.filter(id__in=union_query.values("id")).distinct()
        if status == Dref.Status.APPROVED:
            return queryset.filter(status=Dref.Status.APPROVED)
        return queryset


class DrefSummary(models.Model):

    class SummaryStatus(models.IntegerChoices):
        PENDING = 100, _("Pending")
        PROCESSING = 200, _("Processing")
        SUCCESS = 300, _("Success")
        FAILED = 400, _("Failed")

    class SectionStatus(models.IntegerChoices):
        SUCCESS = 100, _("Success")
        SKIPPED = 200, _("Skipped")
        FAILED = 300, _("Failed")

    class SourceModel(models.IntegerChoices):
        DREF = 100, _("Dref")
        DREF_OPERATIONAL_UPDATE = 200, _("Dref Operational Update")
        DREF_FINAL_REPORT = 300, _("Dref Final Report")

    dref = models.OneToOneField(
        Dref,
        on_delete=models.CASCADE,
        related_name="summary",
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    source = models.IntegerField(
        verbose_name=_("source"),
        help_text=_("The model this summary was generated from."),
        choices=SourceModel.choices,
    )
    source_id = models.PositiveBigIntegerField(
        verbose_name=_("source id"),
    )

    source_hash = models.CharField(
        max_length=64,
        unique=True,
    )

    situational_overview = models.TextField(
        blank=True,
        null=True,
    )

    operational_strategy = models.TextField(
        blank=True,
        null=True,
    )

    people_centered_approach = models.TextField(
        blank=True,
        null=True,
    )

    challenges_identified = models.TextField(
        blank=True,
        null=True,
    )

    lessons_learned = models.TextField(
        blank=True,
        null=True,
    )

    status = models.IntegerField(
        choices=SummaryStatus.choices,
        default=SummaryStatus.PENDING,
    )

    section_status = models.JSONField(
        verbose_name=_("section status"),
        help_text=_(
            "Outcome of the last generation per summary section: 100 success, 200 skipped, 300 failed. "
            "Skipped sections had no source content; any failed section fails the whole summary."
        ),
        default=dict,
        blank=True,
    )
