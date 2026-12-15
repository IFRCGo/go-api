import json
import os
import re
from datetime import datetime, timedelta
from datetime import timezone as datetime_timezone

from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone as tz
from requests import Session
from requests import exceptions as reqexc
from requests.adapters import HTTPAdapter

from api.create_cron import create_cron_record
from api.fixtures.dtype_map import DISASTER_TYPE_MAPPING
from api.logger import logger
from api.models import (
    Appeal,
    AppealFilter,
    AppealType,
    Country,
    CronJobStatus,
    DisasterType,
    Event,
    GECCode,
    Region,
)
from main.sentry import SentryMonitor, sentry_cron_monitor

CRON_NAME = "ingest_appeals"
# DANGER! It should be changed when disaster type changes in database:
DTYPE_KEYS = [a.lower() for a in DISASTER_TYPE_MAPPING.keys()]
DTYPE_VALS = [a.lower() for a in DISASTER_TYPE_MAPPING.values()]
GEC_CODES = GECCode.objects.select_related("country").all()


class Command(BaseCommand):
    help = "Add new entries from Access database file"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Collected by parse_country() so missing-country cases are surfaced in the cron job log (Django Admin).
        self.country_warnings = []

    def generate_numeric_aid(self, app_code):
        """Generate a deterministic numeric identifier from APP_code using ASCII positional encoding."""
        if not app_code:
            return "0"

        value = 0
        for char in app_code:
            value = (value * 128) + ord(char)

        return str(value)[-20:]

    def get_codes_skip(self):
        value = AppealFilter.objects.filter(name="ingestAppealFilter").values_list("value", flat=True).first()
        return re.findall(r"[^\s,]+", value or "")

    def parse_date(self, date_string):
        timeformat = "%Y-%m-%dT%H:%M:%S"
        return datetime.strptime(date_string[:18], timeformat).replace(tzinfo=datetime_timezone.utc)

    def parse_detail_end_date(self, detail, fallback_app_end_date):
        """Parse an appeal detail's APD_endDate, falling back to the appeal-level APP_endDate.

        Upstream ERP data sometimes leaves APD_endDate missing or set to the sentinel
        date 1900-01-01 when the real end date isn't known yet. In those cases we fall
        back to APP_endDate (fallback_app_end_date) instead.
        """
        apd_end_date = detail.get("APD_endDate")
        if not apd_end_date or self.parse_date(apd_end_date).year == 1900:
            return self.parse_date(fallback_app_end_date)
        return self.parse_date(apd_end_date)

    def parse_unix_timestamp(self, date_string):
        """Convert an ISO-8601 timestamp string (e.g. '2026-10-01T13:59:52.333') to a unix timestamp."""
        return int(datetime.fromisoformat(date_string).replace(tzinfo=datetime_timezone.utc).timestamp())

    def create_bilaterals_dict(self, records):
        """Aggregate amounts (rec['AmountCHF']) of Bilateral records"""
        bilaterals = {}
        for rec in records:
            if rec["APP_code"] and rec["AmountCHF"]:
                if rec["APP_code"] in bilaterals.keys():
                    bilaterals[rec["APP_code"]] += rec["AmountCHF"]
                else:
                    bilaterals[rec["APP_code"]] = rec["AmountCHF"]
        return bilaterals

    def get_new_or_modified_appeals(self):
        use_local_file = True if os.getenv("DJANGO_DB_NAME") == "test" and os.path.exists("appeals.json") else False
        new = []
        modified = []

        if use_local_file:
            # read from static file for development
            logger.info("Using local appeals.json file")

            codes = Appeal.objects.values_list("code", flat=True)
            codes_skip = self.get_codes_skip()

            with open("appeals.json") as f:
                # modified = json.loads(f.read())
                records = json.loads(f.read())

                for r in records:
                    # Temporary filtering, the manual version should be kept:
                    if r["APP_code"] in codes_skip or r["APP_code"].startswith("MAA"):
                        continue
                    if r["APP_code"] not in codes:
                        new.append(r)
                    else:
                        # We use all records, do NOT check if last_modified > since_last_checked
                        # import pdb; pdb.set_trace();
                        if len(r["Details"]) == 1:
                            detail = r["Details"][0]
                        else:
                            details = sorted(r["Details"], reverse=True, key=lambda x: self.parse_date(x["APD_startDate"]))
                            detail = details[0]

                    apd_modify_time = self.parse_date(detail["APD_modifyTime"])
                    app_modify_time = self.parse_date(r["APP_modifyTime"])
                    api_appeal_modify_time = Appeal.objects.get(code=r["APP_code"]).modified_at

                    if api_appeal_modify_time < apd_modify_time or api_appeal_modify_time < app_modify_time:
                        modified.append(r)

            # bilaterals ingestion disabled, no longer needed
            # logger.info("Using local appealbilaterals.json file")
            # with open("appealbilaterals.json") as f:
            #     records = json.loads(f.read())
            #     bilaterals = self.create_bilaterals_dict(records)
        else:
            # bilaterals ingestion disabled, no longer needed
            # # get latest BILATERALS
            # logger.info("Querying appeals API for new appeals data (bilateral)")
            # url = "https://go-api.ifrc.org/api/appealbilaterals"
            auth = (settings.APPEALS_USER, settings.APPEALS_PASS)

            adapter = HTTPAdapter(max_retries=settings.RETRY_STRATEGY)
            sess = Session()
            sess.mount("https://", adapter)
            # IFRC App Gateway doesn't like python-requests/2... as User-Agent.
            headers = {"User-Agent": "go-requests/2.32.4"}

            # bilaterals ingestion disabled, no longer needed
            # # try 3 times to reach the API
            # try:
            #     response = sess.get(url, auth=auth, headers=headers)  # Bilaterals API doesn't need narrowing by date
            # except reqexc.HTTPError as ex:
            #     log_text = f"Error querying AppealBilaterals API: {ex}"
            #     logger.error(log_text)
            #     create_cron_record(CRON_NAME, log_text, CronJobStatus.ERRONEOUS)
            #     return None, None, None
            # except Exception as ex:
            #     log_text = f"Error querying AppealBilaterals API at {url}: {str(ex)}"
            #     logger.error(log_text)
            #     create_cron_record(CRON_NAME, log_text, CronJobStatus.ERRONEOUS)
            #     return None, None, None
            # records = response.json()
            # bilaterals = self.create_bilaterals_dict(records)
            #
            # # write the current record file to local disk
            # with open("appealbilaterals.json", "w") as outfile:
            #     json.dump(records, outfile)

            # get latest APPEALS
            logger.info("Querying appeals API for new appeals data")
            url = "https://go-api.ifrc.org/api/appealsD365V2"  # DEBUG: can append filter &APP_code=MDRDJ003
            params = {"App_startDate": "2021-07-01|2100-01-01"}
            # try 3 times to reach the API
            try:
                response = sess.get(url, auth=auth, headers=headers, params=params)
            except reqexc.HTTPError as ex:
                log_text = f"Error querying Appeals API: {ex}"
                logger.error(log_text)
                create_cron_record(CRON_NAME, log_text, CronJobStatus.ERRONEOUS)
                return None, None
            except Exception as ex:
                log_text = f"Error querying Appeals API at {url}: {str(ex)}"
                logger.error(log_text)
                create_cron_record(CRON_NAME, log_text, CronJobStatus.ERRONEOUS)
                return None, None

            records = response.json()

            # write the current record file to local disk
            with open("appeals.json", "w") as outfile:
                json.dump(records, outfile)

            codes = Appeal.objects.values_list("code", flat=True)

            codes_skip = self.get_codes_skip()

            for r in records:
                # Temporary filtering, the manual version should be kept:
                if r["APP_code"] in codes_skip or r["APP_code"].startswith("MAA"):
                    continue
                # if r['APP_code'] != 'DEBUG_this': continue
                if r["APP_code"] not in codes:
                    new.append(r)
                else:
                    # We use all records, do NOT check if last_modified > since_last_checked
                    modified.append(r)

        # bilaterals ingestion disabled, no longer needed
        # return new, modified, bilaterals
        return new, modified

    def parse_disaster_name(self, dname):
        if dname in DTYPE_KEYS:
            idx = DTYPE_KEYS.index(dname)
            disaster_name = DISASTER_TYPE_MAPPING[list(DISASTER_TYPE_MAPPING)[idx]]
        elif dname in DTYPE_VALS:
            idx = DTYPE_VALS.index(dname)
            disaster_name = list(DISASTER_TYPE_MAPPING.values())[idx]
        else:
            disaster_name = "Other"
        dtype = DisasterType.objects.get(name=disaster_name)
        return dtype

    def warn_country_not_found(self, appeal_code, gec_code, country_name):
        gec_code_display = gec_code or "(empty)"
        country_name_display = country_name or "(empty)"
        warning = (
            f"Appeal {appeal_code}: could not find Country with GEC code '{gec_code_display}' "
            f"OR country name '{country_name_display}'. Defaulting to IFRC."
        )
        logger.warning(warning)
        self.country_warnings.append(warning)

    def parse_country(self, gec_code, country_name, appeal_code=None):
        if not gec_code:
            # FIXME: Defaulting to IFRC for now, should handle missing country more gracefully
            self.warn_country_not_found(appeal_code, gec_code, country_name)
            return Country.objects.filter(name__iexact="IFRC").first()

        if ";" in gec_code:
            # Multi-country appeal code (e.g. "KM;MG;MW;MZ"), use the latest country in the list
            gec_code = gec_code.split(";")[-1].strip()

        # If gec_code has a mapping then we use that Country straight
        gec = GEC_CODES.filter(code=gec_code).first()
        if gec:
            return gec.country

        # Otherwise gec_code must be an ISO code, but we're using country_name as a backup check
        if len(gec_code) == 2:
            # Filter for 'Country' types only
            country = Country.objects.filter(iso__iexact=gec_code, record_type=1).first()

            if country is None:
                country = Country.objects.filter(name__iexact=country_name).first()
        else:
            country = Country.objects.filter(name__iexact=country_name).first()

        if not country:
            self.warn_country_not_found(appeal_code, gec_code, country_name)
            country = Country.objects.filter(name__iexact="IFRC").first()

        return country

    def parse_appeal_record(self, r, **options):
        # get the disaster type mapping
        disaster_type_name = r.get("Disaster_Type")
        dname = "" if not disaster_type_name else disaster_type_name.lower()
        # sometimes for some reason the string starts with a period
        if dname and dname[0] == ".":
            dname = dname[1:]
        dtype = self.parse_disaster_name(dname)

        # get the country mapping
        gec_code = r["GEC_code"]
        country_name = r["OSC_name"]
        country = self.parse_country(gec_code, country_name, appeal_code=r["APP_code"])

        # get the region mapping, using the country if possible
        if country is not None and country.region is not None:
            region = Region.objects.get(pk=country.region.pk)
        else:
            regions = {"africa": 0, "americas": 1, "asia pacific": 2, "europe": 3, "middle east and north africa": 4}
            if r["OSR_name"] is None:
                # FIXME: Defaulting to Europe for now, should handle missing region more gracefully
                region = Region.objects.get(name=3)
            else:
                region_name = r["OSR_name"].lower().strip()
                if region_name not in regions:
                    region = None
                else:
                    region = Region.objects.get(name=regions[region_name])

        # ordering appeals by start date
        # if there is more than one detail, the start date should be the *earliest
        # end date should be the *latest
        details = sorted(r["Details"], key=lambda x: self.parse_date(x["APD_startDate"]))
        # detail0 = details[0]  # first
        detail1 = details[-1]  # last
        start_date = self.parse_date(r["APP_startDate"])  # not self.parse_date(detail0['APD_startDate'])
        end_date = self.parse_date(r["APP_endDate"])  # not self.parse_date(detail1['APD_endDate'])
        atypes = {
            # 66: AppealType.DREF, – legacy DREF code
            # 64: AppealType.APPEAL, – legacy Appeal code
            # 1537: AppealType.INTL, – we don't use it any more
            "Minor Emergency": AppealType.DREF,
            "Emergency": AppealType.APPEAL,
        }
        # instead of detail1["APD_TYP_Id"]:
        atype = atypes.get(r.get("APP_subtype"), AppealType.DREF)

        amount_funded = amount_potential_funding = triggering_amount = 0
        for detl in details:
            if self.parse_detail_end_date(detl, r["APP_endDate"]) < end_date:
                continue
            triggering_ts = detl["TriggeringTimestamp"]
            if isinstance(triggering_ts, str):
                triggering_ts = self.parse_unix_timestamp(triggering_ts)
            triggering_amount += triggering_ts if triggering_ts else 0
            if atype == AppealType.DREF:
                amount_funded += detl["APD_amountCHF"] if detl["APD_amountCHF"] else 0
                # DREF appeals are always fully-funded, we skip potential funding for them
            else:
                amount_funded += detl["ContributionAmount"] if detl["ContributionAmount"] else 0
                # PotentialFunding may be absent on some upstream records, so fetch it defensively.
                amount_potential_funding += detl.get("PotentialFunding") or 0

        # for new, open appeals, if we have a country, try to guess what emergency it belongs to.
        # only consider emergencies within the past 90 days
        event = None
        if options["is_new_appeal"] and country is not None and end_date > tz.now():
            six_mos = tz.now() - timedelta(days=90)
            event = (
                Event.objects.exclude(created_at__lt=six_mos)
                .filter(countries__in=[country])
                .filter(dtype=dtype)
                .order_by("-created_at")
                .first()
            )

        if detail1["APD_modifyTime"] > r["APP_modifyTime"]:
            modify_time = self.parse_date(detail1["APD_modifyTime"])
        else:
            modify_time = self.parse_date(r["APP_modifyTime"])

        fields = {
            # APP_Id is no longer reliable in D365 (currently always 0); derive a deterministic numeric aid from APP_code.
            "aid": self.generate_numeric_aid(r["APP_code"]),
            "name": r["APP_name"],
            "dtype": dtype,
            "atype": atype,
            "country": country,
            "region": region,
            "code": r["APP_code"],
            "status": {"Active": 0, "Closed": 1, "Frozen": 2, "Archived": 3}[r["APP_status"]],
            "start_date": start_date,
            "end_date": end_date,
            "num_beneficiaries": detail1["APD_noBeneficiaries"],
            "amount_requested": detail1["APD_amountCHF"],
            "amount_funded": amount_funded,
            "amount_potential_funding": amount_potential_funding,
            "real_data_update": modify_time,
            "triggering_amount": float(int(triggering_amount) % 10**10),  # to avoid overflow
        }

        if r["OSS_name"]:
            fields["sector"] = r["OSS_name"]

        if event is not None:
            fields["event"] = event
            fields["needs_confirmation"] = True

        return fields

    @sentry_cron_monitor(SentryMonitor.INGEST_APPEALS)
    def handle(self, *args, **options):
        logger.info("Starting appeals ingest")
        self.country_warnings = []
        start_appeals_count = Appeal.objects.all().count()
        try:
            new, modified = self.get_new_or_modified_appeals()
        except Exception as ex:
            logger.error(f"Getting Appeals failed: {str(ex)}")
            return
        if new is None or modified is None:
            logger.error("Appeals ingest aborted due to upstream API errors.")
            return
        logger.info(f"{start_appeals_count} current appeals")
        logger.info(f"Creating {len(new)} new appeal{'s' if len(new) > 1 else ''}")
        logger.info(f"Updating {len(modified)} existing appeals that MIGHT have been modified")

        errors = []
        num_created = 0
        for i, r in enumerate(new):
            fields = self.parse_appeal_record(r, is_new_appeal=True)
            # correction of the appeal record with appealbilaterals value (no longer needed)
            # if fields["code"] in bilaterals:
            #     fields["amount_funded"] += round(bilaterals[fields["code"]], 1)
            #     fields["triggering_amount"] += round(bilaterals[fields["code"]], 1)
            try:
                Appeal.objects.create(**fields)
                num_created += 1
            except Exception as ex:
                err_text = f'Could not create appeal with code {fields["code"]}'
                logger.error(str(ex)[:100])
                logger.error(err_text)
                errors.append(err_text)

        num_updated = 0
        fba_appeals = list(Appeal.objects.filter(atype=AppealType.FBA).values_list("code", flat=True))
        for i, r in enumerate(modified):
            fields = self.parse_appeal_record(r, is_new_appeal=False)
            # correction of the appeal record with appealbilaterals value (no longer needed)
            # if fields["code"] in bilaterals:
            #     fields["amount_funded"] += round(bilaterals[fields["code"]], 1)
            #     fields["triggering_amount"] += round(bilaterals[fields["code"]], 1)

            try:
                # DREF is coming from Apple (doesn't have FBA), keep FBA type
                if fields["code"] in fba_appeals:
                    fields["atype"] = AppealType.FBA
                Appeal.objects.update_or_create(code=fields["code"], defaults=fields)
                num_updated += 1
            except Exception as ex:
                err_text = f'Could not update appeal with code {fields["code"]}'
                logger.error(str(ex)[:100])
                logger.error(err_text)
                errors.append(err_text)

        if errors:
            create_cron_record(CRON_NAME, "\n".join(errors), CronJobStatus.WARNED, len(errors))

        if self.country_warnings:
            create_cron_record(CRON_NAME, "\n".join(self.country_warnings), CronJobStatus.WARNED, len(self.country_warnings))

        appeals_count = Appeal.objects.all().count()
        logger.info(f"{num_created} appeal{'s' if num_created > 1 else ''} created")
        logger.info(f"{num_updated} appeal{'s' if num_updated > 1 else ''} updated")
        logger.info(f"{appeals_count} total appeals")
        logger.info("Appeals ingest completed")

        cron_msg = f"Start appeals count {start_appeals_count}\nAppeals ingest completed, \
                    {appeals_count} total appeals ({num_created} new, {num_updated} existing)."
        create_cron_record(CRON_NAME, cron_msg, CronJobStatus.SUCCESSFUL, appeals_count)
