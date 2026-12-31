---
status: accepted
date: 2026-12-30
deciders: [Sushil Tiwari, Ankit Mehta, Navin Ayer, Uday Maharjan]
---

# 0001. Provide public DREF data through a new `external_api` app

## Context and Problem Statement

People outside GO need the full content of published DREF records through the API,
without logging in. The main uses are detailed analysis, MCP servers and LLM tools that
read DREF narratives.
[issue #2923](https://github.com/IFRCGo/go-api/issues/2923).

Today there is no good way to do this:

- **The main DREF endpoints need a login.** `/api/v2/dref/`, `/api/v2/dref-op-update/` and
  `/api/v2/dref-final-report/` are used to create, edit, share and approve DREFs. They
  return almost the full record, including internal data such as the users a DREF is shared
  with.
- **DREF3 is public but does not have the narratives.** `/api/v2/dref3/` is a light, flat
  dataset for dashboards and reporting.
- **Users fall back to personal API tokens.** A personal token gives a tool the same access
  as the person who owns it, which is more than it needs to read published data.

We need a way to share the content of published DREFs, while everything else stays
protected. Other modules, such as EAP, may need the same later.

## Considered Options

1. **Open the existing DREF endpoints** to users who are not logged in, for approved records
   only.
2. **Add the narrative fields to DREF3.**
3. **Create a new `external_api` app** with one module per domain, starting with DREF.

## Decision Outcome

Chosen: **Option 3, a new `external_api` app**, because it keeps public data separate from
the internal DREF workflow, leaves DREF3 as it is, and gives other modules the same place
and the same rules when they need a public API.

We keep external APIs separate from the internal apps, such as `dref`, so they are easier to
maintain. All public code is in one place, and a change to an internal API does not affect the
external one.

### What we decided and why

| # | Decision | Why |
| - | -------- | --- |
| 1 | All new APIs for external users live in the `external_api` app. | Public code is in one place, so it is easy to see and review what is public. |
| 2 | Each domain has its own module, starting with `dref`. | A new domain, for example `eap`, is a new folder and does not touch the others. |
| 3 | Each module has its own views, serializers, filters and tests. The routes are shared in one `urls.py`. | A change to the internal API cannot change the public API by accident. |
| 4 | Serializers list every public field by name. | The existing DREF serializers list the fields to hide, so a new model field is visible by default. In the public API a new field must stay hidden until someone adds it. |
| 5 | Endpoints are read-only and need no login. | External users only need to read the data. |
| 6 | Only approved records are returned. Appeal codes hidden from public users in DREF3 are hidden here too. | Drafts and records under review must not be public, and both public APIs must hide the same records. |
| 7 | Each DREF stage has its own endpoint. | The application, operational update and final report have different fields. |
| 8 | Contact details are included. | They are already part of the published DREF documents, and the goal is to share the same content. |
| 9 | Attached files are included as links, with their caption. Who uploaded a file is not shown. | The published documents use these files, such as the budget, maps and images. The uploader is internal to GO. |
| 10 | The `external_api` app has no models. | It reads from the existing `dref` models, so there is no copy of the data to keep in sync. |
| 11 | A request returns at most 500 records. | GO API has no maximum page size today. Without one, a single public request could ask for every record. We start with 500 and can change it later. |

### Structure

```text
external_api/
├── apps.py
├── urls.py                 # one file with the routes of all modules
└── modules/
    ├── dref/
    │   ├── views.py
    │   ├── serializers.py
    │   ├── filter_set.py
    │   └── tests/
    └── eap/                # example of a future module, not part of this work
```

All routes are in one shared `urls.py`, so every public endpoint can be seen in one place.
Views, serializers, filters and tests stay inside each module.

### Endpoints

| Endpoint | Returns |
| -------- | ------- |
| `GET /api/v2/external/dref/` | Approved DREF applications |
| `GET /api/v2/external/dref-op-update/` | Approved operational updates |
| `GET /api/v2/external/dref-final-report/` | Approved final reports |

Each endpoint has a list view and a detail view (`/{id}/`).

#### Filters

| Filter | Description | Application | Operational Update | Final Report |
| --- | --- | :---: | :---: | :---: |
| `id` | ID of the record | Yes | Yes | Yes |
| `country` | One or more countries | Yes | Yes | Yes |
| `region` | One or more IFRC regions | Yes | Yes | Yes |
| `type_of_dref` | Imminent, Assessment, Response or Loan | Yes | Yes | Yes |
| `disaster_type` | Type of disaster | Yes | Yes | Yes |
| `appeal_code` | Appeal code (MDR code) | Yes | Yes | Yes |
| `created_at__gte`, `created_at__lte` | Created from and until a date | Yes | Yes | Yes |
| `dref_id` | ID of the DREF application, to get its updates or final report | - | Yes | Yes |

#### Pagination

Lists are paginated with `limit` and `offset`, like the rest of GO API. The default is 50
records per page and the maximum is 500 for now. If a user asks for more than 500, the
request still works, but returns at most 500 records. The `next` link in the response is
used to get the remaining records.

### How a request works

1. A user or tool calls an external endpoint without a token.
2. The view selects approved records only and removes the hidden appeal codes.
3. Filters and pagination are applied.
4. The public serializer returns only the fields listed in [Public fields](#public-fields).

A record that is not approved, or that is hidden, returns "not found" on the detail view.

### Public fields

**Status: Under review.** The approach in this ADR is accepted, but this list of fields is not
final. Fields can still be added or removed before development starts.

The fields are the ones used in the PDF export of each DREF stage: application, operational
update and final report. Each stage has its own table below, which can be checked against its
PDF.

- **Section** is the part of the PDF. Attached files are grouped together, although the PDF
  shows some of them in other sections.
- **Name** is the heading or label shown in the PDF. Names marked with \* have no heading
  there, so the label from the GO form is used.
- **Field** is the name of the field in GO. A dot means a field inside a list, for example
  `planned_interventions.budget`.
- Two names separated by "/" are the same field. The PDF shows one of them, depending on
  the type of DREF.
- The PDF hides some fields for some types of DREF. The API returns every field in the
  table for all types, and a field with no value is empty.
- Contacts have a name, title, email and phone number. The hotline is a phone number only.
- Files and images are returned as a link with their caption.

Each record also has its ID (`id`). Operational updates and final reports also have the ID of
their DREF application (`dref_id`), so the three stages can be linked. Country is not shown in
the Operational Update PDF, but it is included so that each record can be used on its own.

#### DREF Application

| Section | Name | Field |
| --- | --- | --- |
| Summary on the first page | DREF Title \* | `title` |
| | Cover image \* | `cover_image_file` |
| | Appeal | `appeal_code` |
| | Country | `country_details` |
| | Hazard | `disaster_type_details` |
| | Type of DREF | `type_of_dref`, `type_of_dref_display` |
| | New format of the Imminent DREF (no label in GO) | `is_dref_imminent_v2` |
| | Crisis Category | `disaster_category`, `disaster_category_display` |
| | Event Onset | `type_of_onset`, `type_of_onset_display` |
| | Glide Number | `glide_codes` |
| | DREF Allocation | `amount_requested` |
| | People Affected / People at Risk | `num_affected` |
| | People Targeted | `total_targeted_population` |
| | Forecasted day of event (or peak) | `hazard_date` |
| | Operation Start Date | `date_of_approval` |
| | Operation Timeframe | `operation_timeframe`, `operation_timeframe_imminent` |
| | Operation End Date | `end_date` |
| | DREF Published | `publishing_date` |
| | Targeted Regions | `district_details` |
| Description of the Event | When and where is the hazard expected to happen? | `hazard_date_and_location` |
| | Explain the underlying vulnerabilities and risks the hazard poses for at-risk communities? | `hazard_vulnerabilities_and_risks` |
| | Approximate date of impact | `event_text` |
| | Date of event / Date when the trigger was met | `event_date` |
| | Upload map \* | `event_map_file` |
| | What happened, where and when? / Provide any updates in the situation since the field report and explain what is expected to happen. | `event_description` |
| | Upload photos (e.g. impact of the events, NS in the field, assessments) \* | `images_file` |
| | Why your National Society is acting now and what criteria is used to launch this operation. | `anticipatory_actions` |
| | Scope and Scale | `event_scope` |
| | Source Name | `source_information.source_name` |
| | Source Link | `source_information.source_link` |
| Previous Operations | Has a similar event affected the same area(s) in the last 3 years? | `did_it_affect_same_area` |
| | Did it affect the same population group? | `did_it_affect_same_population` |
| | Did the National Society respond? | `did_ns_respond` |
| | Did the National Society request funding from DREF for that event(s) | `did_ns_request_fund` |
| | If yes, please specify which operation | `ns_request_text` |
| | If you have answered yes to all questions above, justify why the use of DREF for a recurrent event, or how this event should not be considered recurrent | `dref_recurrent_text` |
| | Lessons learned | `lessons_learned` |
| | Did you complete the Child Safeguarding Risk Analysis in previous operations, what was risk level? | `complete_child_safeguarding_risk` |
| | What was the risk level for Child Safeguarding Risk Analysis? | `child_safeguarding_risk_level` |
| National Society Actions | Current National Society Actions | `national_society_actions.title`, `national_society_actions.description` |
| | Start date of National Society actions / National Society anticipatory actions started | `ns_respond_date` |
| Movement partners and other actors | Secretariat | `ifrc` |
| | Participating National Societies | `partner_national_society` |
| | ICRC Actions Related To The Current Event | `icrc` |
| | Government has requested international assistance | `government_requested_assistance` |
| | National authorities | `national_authorities` |
| | UN or other actors | `un_or_other_actor` |
| | Are there major coordination mechanism in place? | `major_coordination_mechanism` |
| Needs (Gaps) Identified | Needs (Gaps) Identified | `needs_identified.title`, `needs_identified.description` |
| | Any identified gaps/limitations in the assessment | `identified_gaps` |
| Operational Strategy | Overall objective of the operation | `operation_objective` |
| | Operation strategy rationale | `response_strategy` |
| Targeting Strategy | Who will be targeted through this operation? | `people_assisted` |
| | Explain the selection criteria for the targeted population | `selection_criteria` |
| Total Targeted Population | Women | `women` |
| | Girls (under 18) | `girls` |
| | Men | `men` |
| | Boys (under 18) | `boys` |
| | Rural | `people_per_local` |
| | Urban | `people_per_urban` |
| | People with disabilities (estimated) | `disability_people_per` |
| Risk and Security Considerations (including "management") | Does your National Society have anti-fraud and corruption policy? | `has_anti_fraud_corruption_policy` |
| | Does your National Society have prevention of sexual exploitation and abuse policy? | `has_sexual_abuse_policy` |
| | Does your National Society have child protection/child safeguarding policy? | `has_child_protection_policy` |
| | Does your National Society have whistleblower protection policy? | `has_whistleblower_protection_policy` |
| | Does your National Society have anti-sexual harassment policy? | `has_anti_sexual_harassment_policy` |
| | Please analyse and indicate potential risks for this operation, its root causes and mitigation actions. | `risk_security.risk`, `risk_security.mitigation` |
| | Please indicate any security and safety concerns for this operation | `risk_security_concern` |
| | Has the child safeguarding risk analysis assessment been completed? | `has_child_safeguarding_risk_analysis_assessment` |
| Planned Intervention | Planned Intervention | `planned_interventions.title` |
| | Budget | `planned_interventions.budget` |
| | Targeted Persons | `planned_interventions.person_targeted` |
| | Indicators: Title | `planned_interventions.indicators.title` |
| | Indicators: Target | `planned_interventions.indicators.target` |
| | Priority Actions | `planned_interventions.description` |
| Proposed Actions | Sector | `proposed_action.activities.sector` |
| | Activities | `proposed_action.activities.activity` |
| | Budget (CHF) | `proposed_action.total_budget` |
| | Sub-total | `sub_total_cost` |
| | Surge Deployment (if applicable) | `surge_deployment_cost` |
| | Indirect Cost | `indirect_cost` |
| | Total | `total_cost` |
| About Support Services | How many staff and volunteers will be involved in this operation. Briefly describe their role. | `human_resource` |
| | Does your volunteer team reflect the gender, age, and cultural diversity of the people you’re helping? What gaps exist in your volunteer team’s gender, age, or cultural diversity, and how are you addressing them to ensure inclusive and appropriate support? | `is_volunteer_team_diverse` |
| | Will surge personnel be deployed? If yes, please provide the role profile needed. | `is_surge_personnel_deployed`, `surge_personnel_deployed` |
| | Which of the expected severe humanitarian impacts of the hazard are your actions addressing? Why were these impacts chosen? | `addressed_humanitarian_impacts` |
| | If there is procurement, will it be done by National Society or IFRC? | `logistic_capacity_of_ns` |
| | How will this operation be monitored? | `pmer` |
| | Please briefly explain the National Societies communication strategy for this operation | `communication` |
| Attached files | Budget Overview | `budget_file_details`, `budget_file_preview` |
| | Assessment Report | `assessment_report_details` |
| | Crisis Category Supporting Document | `disaster_category_analysis_details` |
| | Targeting Strategy Supporting Document | `targeting_strategy_support_file_details` |
| | Scenario analysis: Supporting Documentation | `scenario_analysis_supporting_document`, `scenario_analysis_supporting_document_details` |
| | National Society developed contingency plans, or recently carried out PER assessment Document | `contingency_plans_supporting_document_details` |
| | Supporting Documentation | `supporting_document_details` |
| Contact Information | National Society contact | `national_society_contact_name`, `national_society_contact_title`, `national_society_contact_email`, `national_society_contact_phone_number` |
| | IFRC Appeal Manager | `ifrc_appeal_manager_name`, `ifrc_appeal_manager_title`, `ifrc_appeal_manager_email`, `ifrc_appeal_manager_phone_number` |
| | IFRC Project Manager | `ifrc_project_manager_name`, `ifrc_project_manager_title`, `ifrc_project_manager_email`, `ifrc_project_manager_phone_number` |
| | IFRC focal point for the emergency | `ifrc_emergency_name`, `ifrc_emergency_title`, `ifrc_emergency_email`, `ifrc_emergency_phone_number` |
| | Media Contact | `media_contact_name`, `media_contact_title`, `media_contact_email`, `media_contact_phone_number` |
| | National Societies' Integrity Focal Point | `national_society_integrity_contact_name`, `national_society_integrity_contact_title`, `national_society_integrity_contact_email`, `national_society_integrity_contact_phone_number` |
| | National Society Hotline | `national_society_hotline_phone_number` |

#### DREF Operational Update

| Section | Name | Field |
| --- | --- | --- |
| Summary on the first page | DREF Title \* | `title` |
| | Cover image \* | `cover_image_file` |
| | Appeal | `appeal_code` |
| | Affected Country and Affected Region(s) \* | `country_details` |
| | Hazard | `disaster_type_details` |
| | Type of DREF \* | `type_of_dref` |
| | Crisis Category | `disaster_category`, `disaster_category_display` |
| | Event Onset | `type_of_onset`, `type_of_onset_display` |
| | Glide Number | `glide_codes` |
| | Total DREF Allocation | `total_dref_allocation` |
| | Additional Allocation Requested | `additional_allocation` |
| | People Affected / People at Risk | `number_of_people_affected` |
| | People Targeted | `total_targeted_population` |
| | Operation Start Date | `new_operational_start_date` |
| | Total Operating Timeframe | `total_operation_timeframe` |
| | New Operational End Date | `new_operational_end_date` |
| | Reporting Timeframe Start Date | `reporting_start_date` |
| | Reporting Timeframe End Date | `reporting_end_date` |
| | Targeted Regions | `district_details` |
| Description of the Event | Approximate date of impact | `event_text` |
| | Date of event / Date when the trigger was met | `event_date` |
| | Upload map \* | `event_map_file` |
| | What happened, where and when? / Provide any updates in the situation since the field report and explain what is expected to happen. | `event_description` |
| | Upload photos (e.g. impact of the events, NS in the field, assessments) \* | `images_file` |
| | Why your National Society is acting now and what criteria is used to launch this operation. | `anticipatory_actions` |
| | Scope and Scale | `event_scope` |
| | Source Name | `source_information.source_name` |
| | Source Link | `source_information.source_link` |
| Summary of Changes | Are you changing the timeframe of the operation | `changing_timeframe_operation` |
| | Are you changing the operational strategy | `changing_operation_strategy` |
| | Are you changing the target population of the operation | `changing_target_population_of_operation` |
| | Are you changing the geographical location | `changing_geographic_location` |
| | Are you making changes to the budget | `changing_budget` |
| | Are you requesting an additional allocation? | `request_for_second_allocation` |
| | Please explain the summary of changes and justification | `summary_of_change` |
| | Please explain how the operation is transitioning from Anticipatory to Response | `specified_trigger_met` |
| Movement partners and other actors | Secretariat | `ifrc` |
| | Participating National Societies | `partner_national_society` |
| | ICRC Actions Related To The Current Event | `icrc` |
| | Government has requested international assistance | `government_requested_assistance` |
| | National authorities | `national_authorities` |
| | UN or other actors | `un_or_other_actor` |
| | Are there major coordination mechanism in place? | `major_coordination_mechanism` |
| Needs (Gaps) Identified | Needs (Gaps) Identified | `needs_identified.title`, `needs_identified.description` |
| | Any identified gaps/limitations in the assessment | `identified_gaps` |
| Operational Strategy | Overall objective of the operation | `operation_objective` |
| | Operation strategy rationale | `response_strategy` |
| Targeting Strategy | Who will be targeted through this operation? | `people_assisted` |
| | Explain the selection criteria for the targeted population | `selection_criteria` |
| Total Targeted Population | Women | `women` |
| | Girls (under 18) | `girls` |
| | Men | `men` |
| | Boys (under 18) | `boys` |
| | Rural | `people_per_local` |
| | Urban | `people_per_urban` |
| | People with disabilities (estimated) | `disability_people_per` |
| Risk and Security Considerations (including "management") | Does your National Society have anti-fraud and corruption policy? | `has_anti_fraud_corruption_policy` |
| | Does your National Society have prevention of sexual exploitation and abuse policy? | `has_sexual_abuse_policy` |
| | Does your National Society have child protection/child safeguarding policy? | `has_child_protection_policy` |
| | Does your National Society have whistleblower protection policy? | `has_whistleblower_protection_policy` |
| | Does your National Society have anti-sexual harassment policy? | `has_anti_sexual_harassment_policy` |
| | Please analyse and indicate potential risks for this operation, its root causes and mitigation actions. | `risk_security.risk`, `risk_security.mitigation` |
| | Please indicate any security and safety concerns for this operation | `risk_security_concern` |
| | Has the child safeguarding risk analysis assessment been completed? | `has_child_safeguarding_risk_analysis_assessment` |
| Planned Intervention | Planned Intervention | `planned_interventions.title` |
| | Budget | `planned_interventions.budget` |
| | Targeted Persons | `planned_interventions.person_targeted` |
| | Targeted Male | `planned_interventions.male` |
| | Targeted Female | `planned_interventions.female` |
| | Indicators: Title | `planned_interventions.indicators.title` |
| | Indicators: Target | `planned_interventions.indicators.target` |
| | Indicators: Actual | `planned_interventions.indicators.actual` |
| | Progress Towards Outcome | `planned_interventions.progress_towards_outcome` |
| About Support Services | How many staff and volunteers will be involved in this operation. Briefly describe their role. | `human_resource` |
| | Does your volunteer team reflect the gender, age, and cultural diversity of the people you’re helping? What gaps exist in your volunteer team’s gender, age, or cultural diversity, and how are you addressing them to ensure inclusive and appropriate support? | `is_volunteer_team_diverse` |
| | Will surge personnel be deployed? Please provide the role profile needed. | `surge_personnel_deployed` |
| | If there is procurement, will it be done by National Society or IFRC? | `logistic_capacity_of_ns` |
| | How will this operation be monitored? | `pmer` |
| | Please briefly explain the National Societies communication strategy for this operation | `communication` |
| Attached files | Budget Overview | `budget_file_details`, `budget_file_preview` |
| Contact Information | National Society contact | `national_society_contact_name`, `national_society_contact_title`, `national_society_contact_email`, `national_society_contact_phone_number` |
| | IFRC Appeal Manager | `ifrc_appeal_manager_name`, `ifrc_appeal_manager_title`, `ifrc_appeal_manager_email`, `ifrc_appeal_manager_phone_number` |
| | IFRC Project Manager | `ifrc_project_manager_name`, `ifrc_project_manager_title`, `ifrc_project_manager_email`, `ifrc_project_manager_phone_number` |
| | IFRC focal point for the emergency | `ifrc_emergency_name`, `ifrc_emergency_title`, `ifrc_emergency_email`, `ifrc_emergency_phone_number` |
| | Media Contact | `media_contact_name`, `media_contact_title`, `media_contact_email`, `media_contact_phone_number` |
| | National Societies' Integrity Focal Point | `national_society_integrity_contact_name`, `national_society_integrity_contact_title`, `national_society_integrity_contact_email`, `national_society_integrity_contact_phone_number` |
| | National Society Hotline | `national_society_hotline_phone_number` |

#### DREF Final Report

| Section | Name | Field |
| --- | --- | --- |
| Summary on the first page | DREF Title \* | `title` |
| | Cover image \* | `cover_image_file` |
| | Appeal | `appeal_code` |
| | Country | `country_details` |
| | Hazard | `disaster_type_details` |
| | Type of DREF \* | `type_of_dref` |
| | Crisis Category | `disaster_category`, `disaster_category_display` |
| | Event Onset | `type_of_onset`, `type_of_onset_display` |
| | Glide Number | `glide_codes` |
| | Total DREF Allocation | `total_dref_allocation` |
| | People Affected / People at Risk | `number_of_people_affected` |
| | People Targeted | `total_targeted_population` |
| | People Assisted | `num_assisted` |
| | Operation Start Date | `operation_start_date` |
| | Total Operating Timeframe | `total_operation_timeframe`, `total_operation_timeframe_imminent` |
| | Operational End Date | `operation_end_date` |
| | Publication Date | `date_of_publication` |
| | Targeted Regions | `district_details` |
| | Main Donors \* | `main_donors` |
| Description of the Event | Approximate date of impact | `event_text` |
| | Date of event / Date when the trigger was met | `event_date` |
| | Upload map \* | `event_map_file` |
| | What happened, where and when? / Update regarding the event’s development | `event_description` |
| | Upload photos (e.g. impact of the events, NS in the field, assessments) \* | `images_file` |
| | Scope and Scale / Events impact | `event_scope` |
| | Source Name | `source_information.source_name` |
| | Source Link | `source_information.source_link` |
| National Society Actions | Have the National Society conducted any intervention additionally to those part of this DREF Operation? | `has_national_society_conducted` |
| | Please provide a brief description of those additional activities | `national_society_conducted_description` |
| Movement partners and other actors | Secretariat | `ifrc` |
| | Participating National Societies | `partner_national_society` |
| | ICRC Actions Related To The Current Event | `icrc` |
| | Government has requested international assistance | `government_requested_assistance` |
| | National authorities | `national_authorities` |
| | UN or other actors | `un_or_other_actor` |
| | Are there major coordination mechanism in place? | `major_coordination_mechanism` |
| Needs (Gaps) Identified | Needs (Gaps) Identified | `needs_identified.title`, `needs_identified.description` |
| Operational Strategy | Overall objective of the operation | `operation_objective` |
| | Operation strategy rationale | `response_strategy` |
| Targeting Strategy | Who was targeted by this operation? | `people_assisted` |
| | Explain the selection criteria for the targeted population | `selection_criteria` |
| Total Assisted Population | Assisted Women | `assisted_num_of_women` |
| | Assisted Girls (under 18) | `assisted_num_of_girls_under_18` |
| | Assisted Men | `assisted_num_of_men` |
| | Assisted Boys (under 18) | `assisted_num_of_boys_under_18` |
| | Rural | `people_per_local` |
| | Urban | `people_per_urban` |
| | People with disabilities (estimated) | `disability_people_per` |
| Risk and Security Considerations (including "management") | Does your National Society have anti-fraud and corruption policy? | `has_anti_fraud_corruption_policy` |
| | Does your National Society have prevention of sexual exploitation and abuse policy? | `has_sexual_abuse_policy` |
| | Does your National Society have child protection/child safeguarding policy? | `has_child_protection_policy` |
| | Does your National Society have whistleblower protection policy? | `has_whistleblower_protection_policy` |
| | Does your National Society have anti-sexual harassment policy? | `has_anti_sexual_harassment_policy` |
| | Please analyse and indicate potential risks for this operation, its root causes and mitigation actions. | `risk_security.risk`, `risk_security.mitigation` |
| | Please indicate any security and safety concerns for this operation | `risk_security_concern` |
| | Has the child safeguarding risk analysis assessment been completed? | `has_child_safeguarding_risk_analysis_assessment` |
| Implementation | Implementation | `planned_interventions.title` |
| | Budget | `planned_interventions.budget` |
| | Targeted Persons | `planned_interventions.person_targeted` |
| | Assisted Persons | `planned_interventions.person_assisted` |
| | Targeted Male | `planned_interventions.male` |
| | Targeted Female | `planned_interventions.female` |
| | Indicators: Title | `planned_interventions.indicators.title` |
| | Indicators: Target | `planned_interventions.indicators.target` |
| | Indicators: Actual | `planned_interventions.indicators.actual` |
| | Narrative description of achievements | `planned_interventions.narrative_description_of_achievements` |
| | Lessons Learnt | `planned_interventions.lessons_learnt` |
| | Challenges | `planned_interventions.challenges` |
| | Sector | `proposed_action.activities.sector` |
| | Activities | `proposed_action.activities.activity` |
| | Budget (CHF) | `proposed_action.total_budget` |
| | Sub-total | `sub_total_cost` |
| | Surge Deployment (if applicable) | `surge_deployment_cost` |
| | Indirect Cost | `indirect_cost` |
| | Total | `total_cost` |
| Financial Report | Please explain variances (if any) / Explain any variances or modifications to the implemented activities | `financial_report_description` |
| | Mitigation efforts and achievements. | `mitigation_efforts_and_achievements` |
| | Lessons learnt and challenges | `lessons_learned_and_challenges` |
| Attached files | Financial Report | `financial_report_details`, `financial_report_preview` |
| Contact Information | National Society contact | `national_society_contact_name`, `national_society_contact_title`, `national_society_contact_email`, `national_society_contact_phone_number` |
| | IFRC Appeal Manager | `ifrc_appeal_manager_name`, `ifrc_appeal_manager_title`, `ifrc_appeal_manager_email`, `ifrc_appeal_manager_phone_number` |
| | IFRC Project Manager | `ifrc_project_manager_name`, `ifrc_project_manager_title`, `ifrc_project_manager_email`, `ifrc_project_manager_phone_number` |
| | IFRC focal point for the emergency | `ifrc_emergency_name`, `ifrc_emergency_title`, `ifrc_emergency_email`, `ifrc_emergency_phone_number` |
| | Media Contact | `media_contact_name`, `media_contact_title`, `media_contact_email`, `media_contact_phone_number` |
| | National Societies' Integrity Focal Point | `national_society_integrity_contact_name`, `national_society_integrity_contact_title`, `national_society_integrity_contact_email`, `national_society_integrity_contact_phone_number` |
| | National Society Hotline | `national_society_hotline_phone_number` |

#### Not included

| Information | Reason |
| --- | --- |
| Users who created, edited or have access to the DREF, including who uploaded a file | Internal to GO |
| Status of the DREF (such as draft or finalized) and its translation details | Only used inside GO while the DREF is being prepared |
| Any field not listed above | Not public unless added to this list |

## Consequences

- **Good:** external users get the full narrative content without a personal token.
- **Good:** internal endpoints and DREF3 do not change, so current users are not affected.
- **Good:** new modules follow the same structure and rules.
- **Cost (accepted):** the public field list is kept by hand. When the published DREF
  document changes, someone must update this API too.
- **Cost (accepted):** this adds one more public DREF API. The API docs must explain when to
  use each: DREF3 for dashboards and reporting, `/api/v2/public-active-dref/` for the list of
  active DREFs on public pages, and `external_api` for the full content.
- **Cost (accepted):** the API can return text that was filled in GO but is not shown in the
  published document for that type of DREF. We accept this to keep the API simple and the
  same for all types.
- **Risk:** contact details are already public in each document, but an open API makes it
  easy to collect all of them at once. This should be confirmed with the data protection
  team before release. If they do not agree, the contact fields are removed from the list.
- **Risk:** narrative text and attached files can contain personal or sensitive details that
  a field list cannot filter out.
- **Risk:** open endpoints can receive heavy traffic. The maximum of 500 records
  limits the size of a request, but not how many requests are sent. GO API has no rate limit
  in its API settings today, so we need to add one for these endpoints.
- **Must have:** tests that fail if a record that is not approved, a hidden appeal code or a
  field outside the list is returned.
- **Revisit if:** external users need write access or data that is not public, or if keeping
  several public DREF APIs becomes confusing.

## Pros and Cons of the Options

### Option 1: Open the existing DREF endpoints

- Good: least work, and the data is already there.
- Bad: checking the status controls which records are visible, not which fields. Internal
  data, such as shared users and who edited the record, would become public.
- Bad: every new field on the model would become public by default.
- Bad: the internal forms and the public API would share the same code, so a change for one
  could break the other.

### Option 2: Add the narrative fields to DREF3

- Good: DREF3 is already public, and public users only get approved records.
- Bad: DREF3 was designed as a light dataset with selected fields. Adding all the narratives
  goes against that purpose and makes responses much larger for dashboards.
- Bad: DREF3 returns one flat row per stage. Lists such as needs, risks and planned
  interventions do not fit well in a flat row.

### Option 3: New `external_api` app (chosen)

- Good: clear line between public and internal code.
- Good: only listed fields are returned.
- Good: easy to add new modules.
- Bad: more code, because serializers and filters are written again for public use.
- Bad: the public fields must be updated by hand when the DREF document changes.
