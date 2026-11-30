from dateutil.relativedelta import relativedelta
from django.core.management.base import BaseCommand
from django.db.models import Q
from django.utils import timezone

from api.create_cron import create_cron_record
from api.logger import logger
from api.models import CronJobStatus
from dref.models import (
    DREF_FINAL_REPORT_DUE_MONTHS,
    DREF_FINAL_REPORT_RECURRING_OVERDUE_INTERVAL_MONTHS,
    DREF_FINAL_REPORT_REMINDER_MONTHS_BEFORE_DUE,
    Dref,
)
from dref.tasks import (
    send_final_report_implementation_end_email,
    send_final_report_overdue_email,
    send_final_report_recurring_overdue_email,
    send_final_report_reminder_email,
)
from dref.utils import (
    get_final_report_operation_end_date,
    get_latest_dref_per_appeal_code_filter,
    is_latest_operational_update_loan,
)
from main.sentry import SentryMonitor, sentry_cron_monitor

CRON_NAME = "dref_final_report_alert"
MAX_FINAL_REPORT_OVERDUE_MONTHS = 12

# Response (incl. Assessment) and Imminent DREFs only; Loan is out of scope.
IN_SCOPE_DREF_TYPES = [Dref.DrefType.IMMINENT, Dref.DrefType.ASSESSMENT, Dref.DrefType.RESPONSE]

# Final Report is considered submitted once it has been approved (see DrefFinalReportViewSet.get_approved).
NOT_SUBMITTED_FILTER = Q(dreffinalreport__isnull=True) | ~Q(dreffinalreport__status=Dref.Status.APPROVED)

# Appeal codes for which no final report alert emails should be sent at all (e.g. known exceptions
# handled manually outside this automated flow). Comma-separated; whitespace around each code is ignored.
SKIP_DREFS = "MDRPH057,MDRAF019"
SKIP_APPEAL_CODES = {code.strip() for code in SKIP_DREFS.split(",") if code.strip()}


class Command(BaseCommand):
    help = "Send DREF Final Report alert emails (implementation end, reminder, overdue, recurring overdue)."

    @sentry_cron_monitor(SentryMonitor.DREF_FINAL_REPORT_ALERT)
    def handle(self, *args, **options):
        logger.info("Starting DREF final report alert check")
        today = timezone.now().date()
        self.overdue_escalation_logged_ids = set()

        implementation_end_count = self.send_implementation_end_alerts(today)
        reminder_count = self.send_reminder_alerts(today)
        overdue_count = self.send_overdue_alerts(today)
        recurring_overdue_count = self.send_recurring_overdue_alerts(today)

        total_count = implementation_end_count + reminder_count + overdue_count + recurring_overdue_count
        logger.info(f"{implementation_end_count} implementation end alerts sent")
        logger.info(f"{reminder_count} reminder alerts sent")
        logger.info(f"{overdue_count} overdue alerts sent")
        logger.info(f"{recurring_overdue_count} recurring overdue alerts sent")
        logger.info("DREF final report alert check completed")

        cron_msg = (
            f"DREF final report alert check completed, {total_count} alerts sent "
            f"({implementation_end_count} implementation end, {reminder_count} reminder, "
            f"{overdue_count} overdue, {recurring_overdue_count} recurring overdue)."
        )
        create_cron_record(CRON_NAME, cron_msg, CronJobStatus.SUCCESSFUL, total_count)

    def should_skip_for_overdue_escalation(self, instance, today):
        due_date = instance.final_report_due_date
        if due_date is None or due_date + relativedelta(months=MAX_FINAL_REPORT_OVERDUE_MONTHS) >= today:
            return False

        if instance.id not in self.overdue_escalation_logged_ids:
            logger.warning(
                f"Skipping final report alerts for Dref ID={instance.id}, appeal_code={instance.appeal_code}: "
                f"final report was due more than {MAX_FINAL_REPORT_OVERDUE_MONTHS} months ago; "
                "another escalation is required."
            )
            self.overdue_escalation_logged_ids.add(instance.id)
        return True

    def send_implementation_end_alerts(self, today):
        # end_date <= today (not == today) so a Dref whose implementation end date was missed on its
        # exact day (e.g. cron downtime, or it only became eligible afterwards) is still caught up here,
        # instead of being permanently skipped. final_report_implementation_end_alert_sent_at still
        # guarantees this fires at most once per Dref.
        queryset = Dref.objects.filter(
            type_of_dref__in=IN_SCOPE_DREF_TYPES,
            final_report_implementation_end_alert_sent_at__isnull=True,
        ).filter(NOT_SUBMITTED_FILTER, get_latest_dref_per_appeal_code_filter(IN_SCOPE_DREF_TYPES))

        count = 0
        for instance in queryset.iterator():
            if instance.appeal_code in SKIP_APPEAL_CODES:
                continue
            end_date = get_final_report_operation_end_date(instance)
            if end_date is None or end_date > today:
                continue
            if is_latest_operational_update_loan(instance):
                continue
            if self.should_skip_for_overdue_escalation(instance, today):
                continue
            self.stdout.write(self.style.NOTICE(f"Sending implementation end alert for Dref ID={instance.id}"))
            send_final_report_implementation_end_email(instance.id)
            count += 1
        return count

    def send_reminder_alerts(self, today):
        # Use the effective operation end date, including approved operational extensions.
        # Compute directly from it, not by subtracting a month from final_report_due_date,
        # to avoid relativedelta's day-of-month clamping producing an inconsistent result between the two.
        months_before_end_date = DREF_FINAL_REPORT_DUE_MONTHS - DREF_FINAL_REPORT_REMINDER_MONTHS_BEFORE_DUE
        target_end_date = today - relativedelta(months=months_before_end_date)
        # end_date <= target_end_date (not == target_end_date) so a Dref whose reminder date was missed
        # on its exact day is still caught up here, instead of being permanently skipped.
        # final_report_reminder_alert_sent_at still guarantees this fires at most once per Dref.
        queryset = Dref.objects.filter(
            type_of_dref__in=IN_SCOPE_DREF_TYPES,
            final_report_reminder_alert_sent_at__isnull=True,
        ).filter(NOT_SUBMITTED_FILTER, get_latest_dref_per_appeal_code_filter(IN_SCOPE_DREF_TYPES))

        count = 0
        for instance in queryset.iterator():
            if instance.appeal_code in SKIP_APPEAL_CODES:
                continue
            end_date = get_final_report_operation_end_date(instance)
            if end_date is None or end_date > target_end_date:
                continue
            if is_latest_operational_update_loan(instance):
                continue
            if self.should_skip_for_overdue_escalation(instance, today):
                continue
            self.stdout.write(self.style.NOTICE(f"Sending final report reminder for Dref ID={instance.id}"))
            send_final_report_reminder_email(instance.id)
            count += 1
        return count

    def send_overdue_alerts(self, today):
        # final_report_due_date <= today (not == today) so a Dref whose due date was missed on its exact
        # day (e.g. cron downtime, or final_report_due_date recomputed to a past date after an end_date
        # edit) is still caught up here, instead of being permanently stuck with no overdue alert ever
        # sent and, consequently, recurring overdue alerts never starting either (see
        # send_recurring_overdue_alerts below). final_report_overdue_alert_sent_at still guarantees this
        # fires at most once per Dref.
        queryset = Dref.objects.filter(
            type_of_dref__in=IN_SCOPE_DREF_TYPES,
            final_report_due_date__lte=today,
            final_report_overdue_alert_sent_at__isnull=True,
        ).filter(NOT_SUBMITTED_FILTER, get_latest_dref_per_appeal_code_filter(IN_SCOPE_DREF_TYPES))

        count = 0
        for instance in queryset.iterator():
            if instance.appeal_code in SKIP_APPEAL_CODES:
                continue
            if get_final_report_operation_end_date(instance) is None:
                continue
            if is_latest_operational_update_loan(instance):
                continue
            if self.should_skip_for_overdue_escalation(instance, today):
                continue
            self.stdout.write(self.style.NOTICE(f"Sending final report overdue alert for Dref ID={instance.id}"))
            send_final_report_overdue_email(instance.id)
            count += 1
        return count

    def send_recurring_overdue_alerts(self, today):
        # Anchored to final_report_due_date (not chained off the last send) so a due date that falls on
        # a day some later months don't have (e.g. the 31st) still recurs on a consistent, driftless
        # schedule every month. final_report_recurring_overdue_alert_sent_at is only used to skip a
        # same-day re-run of the command.
        queryset = Dref.objects.filter(
            type_of_dref__in=IN_SCOPE_DREF_TYPES,
            final_report_overdue_alert_sent_at__isnull=False,
            final_report_due_date__isnull=False,
            final_report_due_date__lt=today,
        ).filter(NOT_SUBMITTED_FILTER, get_latest_dref_per_appeal_code_filter(IN_SCOPE_DREF_TYPES))

        count = 0
        for instance in queryset.iterator():
            if instance.appeal_code in SKIP_APPEAL_CODES:
                continue
            if instance.final_report_recurring_overdue_alert_sent_at and (
                instance.final_report_recurring_overdue_alert_sent_at.date() == today
            ):
                continue
            if get_final_report_operation_end_date(instance) is None:
                continue

            due_date = instance.final_report_due_date
            months_elapsed = (today.year - due_date.year) * 12 + (today.month - due_date.month)
            if months_elapsed < DREF_FINAL_REPORT_RECURRING_OVERDUE_INTERVAL_MONTHS:
                continue
            if due_date + relativedelta(months=months_elapsed) != today:
                continue
            if is_latest_operational_update_loan(instance):
                continue
            if self.should_skip_for_overdue_escalation(instance, today):
                continue

            self.stdout.write(self.style.NOTICE(f"Sending recurring overdue alert for Dref ID={instance.id}"))
            send_final_report_recurring_overdue_email(instance.id)
            count += 1
        return count
