from datetime import date, timedelta
from unittest import mock

from dateutil.relativedelta import relativedelta
from django.contrib.auth.models import Group
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from api.factories.country import CountryFactory
from api.factories.region import RegionFactory
from api.models import RegionName
from deployments.factories.user import UserFactory
from dref.factories.dref import (
    DrefFactory,
    DrefFinalReportFactory,
    DrefOperationalUpdateFactory,
)
from dref.management.commands.dref_final_report_alert import (
    MAX_FINAL_REPORT_OVERDUE_MONTHS,
    SKIP_APPEAL_CODES,
)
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
    DREF_REGIONAL_FOCAL_POINT_GROUP_NAMES,
    get_final_report_alert_email_context,
    get_final_report_alert_recipients,
    get_latest_approved_operational_update,
    get_regional_focal_point_emails,
)


def create_country_with_regional_focal_points(region_name=RegionName.AFRICA, emails=("regional.focal@example.com",)):
    """Country in the given Region, with an active User per email as a member of that Region's
    "<Region> DREF Regional Focal Point" Group."""
    region = RegionFactory.create(name=region_name)
    group, _ = Group.objects.get_or_create(name=DREF_REGIONAL_FOCAL_POINT_GROUP_NAMES[region_name])
    for email in emails:
        UserFactory.create(email=email).groups.add(group)
    return CountryFactory.create(region=region)


class DrefFinalReportDueDateTest(TestCase):
    def setUp(self):
        # Not Draft, so these tests' fallback-to-end_date scenarios (no approved Operational Update)
        # aren't affected by the Draft-skip behavior covered separately below.
        self.dref = DrefFactory.create(appeal_code="MDRXX001", end_date=date(2026, 1, 31), status=Dref.Status.APPROVED)

    def _create_update(self, **kwargs):
        kwargs.setdefault("dref", self.dref)
        kwargs.setdefault("appeal_code", self.dref.appeal_code)
        kwargs.setdefault("status", Dref.Status.APPROVED)
        kwargs.setdefault("date_of_approval", date(2026, 2, 1))
        kwargs.setdefault("new_operational_end_date", date(2026, 5, 31))
        return DrefOperationalUpdateFactory.create(**kwargs)

    def test_due_date_uses_latest_approved_update_matching_appeal_code(self):
        self._create_update(operational_update_number=1, new_operational_end_date=date(2026, 8, 31))
        self._create_update(
            dref=DrefFactory.create(),
            operational_update_number=2,
            new_operational_end_date=date(2026, 5, 31),
        )
        self._create_update(status=Dref.Status.DRAFT, date_of_approval=None, new_operational_end_date=date(2026, 12, 31))
        self._create_update(appeal_code="MDRXX999", date_of_approval=date(2026, 3, 1))

        self.dref.refresh_from_db()
        self.assertEqual(self.dref.final_report_due_date, date(2026, 8, 31))
        self.dref.save()
        self.dref.refresh_from_db()
        self.assertEqual(self.dref.final_report_due_date, date(2026, 8, 31))
        context = get_final_report_alert_email_context(self.dref)
        self.assertEqual(context["operation_end_date"], date(2026, 5, 31))
        self.assertEqual(context["due_date"], date(2026, 8, 31))

    def test_due_date_falls_back_when_latest_update_has_no_end_date(self):
        self._create_update(operational_update_number=1)
        self._create_update(operational_update_number=2, new_operational_end_date=None)
        self.dref.refresh_from_db()
        self.assertEqual(self.dref.final_report_due_date, date(2026, 4, 30))

    def test_due_date_uses_most_recent_approval_not_largest_end_date_or_update_number(self):
        self._create_update(operational_update_number=10, new_operational_end_date=date(2026, 12, 31))
        self._create_update(
            operational_update_number=1,
            date_of_approval=date(2026, 3, 1),
            new_operational_end_date=date(2026, 4, 30),
        )
        self.dref.refresh_from_db()
        self.assertEqual(self.dref.final_report_due_date, date(2026, 7, 30))

    def test_due_date_uses_update_when_application_has_no_end_date(self):
        self.dref.end_date = None
        self.dref.save()
        self._create_update()
        self.dref.refresh_from_db()
        self.assertEqual(self.dref.final_report_due_date, date(2026, 8, 31))

    def test_due_date_ignores_updates_without_appeal_code(self):
        self.dref.appeal_code = None
        self.dref.save()
        self._create_update(appeal_code=None)
        self.dref.refresh_from_db()
        self.assertEqual(self.dref.final_report_due_date, date(2026, 4, 30))

    def test_due_date_changes_when_update_is_approved_edited_and_deleted(self):
        update = self._create_update(status=Dref.Status.DRAFT, date_of_approval=None)
        self.dref.refresh_from_db()
        self.assertEqual(self.dref.final_report_due_date, date(2026, 4, 30))
        update.status = Dref.Status.APPROVED
        update.date_of_approval = date(2026, 2, 1)
        update.save(update_fields=["status", "date_of_approval"])
        self.dref.refresh_from_db()
        self.assertEqual(self.dref.final_report_due_date, date(2026, 8, 31))
        update.new_operational_end_date = date(2026, 6, 30)
        update.save(update_fields=["new_operational_end_date"])
        self.dref.refresh_from_db()
        self.assertEqual(self.dref.final_report_due_date, date(2026, 9, 30))
        type(update).objects.filter(pk=update.pk).delete()
        self.dref.refresh_from_db()
        self.assertEqual(self.dref.final_report_due_date, date(2026, 4, 30))

    def test_due_date_refreshes_both_appeals_when_update_moves(self):
        other_dref = DrefFactory.create(appeal_code="MDRXX002", end_date=date(2026, 2, 28))
        update = self._create_update()
        update.appeal_code = other_dref.appeal_code
        update.save(update_fields=["appeal_code"])
        self.dref.refresh_from_db()
        other_dref.refresh_from_db()
        self.assertEqual(self.dref.final_report_due_date, date(2026, 4, 30))
        self.assertEqual(other_dref.final_report_due_date, date(2026, 8, 31))

    def test_due_date_persisted_with_partial_application_save(self):
        self.dref.end_date = "2026-02-28"
        self.dref.save(update_fields=["end_date"])
        self.dref.refresh_from_db()
        self.assertEqual(self.dref.final_report_due_date, date(2026, 5, 28))

    def test_partial_save_does_not_use_unsaved_deadline_source_fields(self):
        self._create_update()
        self.dref.end_date = date(2026, 12, 31)
        self.dref.appeal_code = "MDRXX999"
        self.dref.title = "Updated title"
        self.dref.save(update_fields=["title"])
        self.dref.refresh_from_db()
        self.assertEqual(self.dref.final_report_due_date, date(2026, 8, 31))
        self.assertEqual(self.dref.end_date, date(2026, 1, 31))
        self.assertEqual(self.dref.appeal_code, "MDRXX001")

    def test_due_date_falls_back_when_approval_is_removed(self):
        update = self._create_update()
        update.status = Dref.Status.DRAFT
        update.date_of_approval = None
        update.save(update_fields=["status", "date_of_approval"])
        self.dref.refresh_from_db()
        self.assertEqual(self.dref.final_report_due_date, date(2026, 4, 30))

    def test_due_date_computed_on_save(self):
        today = timezone.now().date()
        dref = DrefFactory.create(end_date=today, status=Dref.Status.APPROVED)
        self.assertEqual(dref.final_report_due_date, today + relativedelta(months=DREF_FINAL_REPORT_DUE_MONTHS))

    def test_due_date_is_none_without_end_date(self):
        dref = DrefFactory.create(end_date=None, status=Dref.Status.APPROVED)
        self.assertIsNone(dref.final_report_due_date)

    def test_due_date_recomputed_when_end_date_changes(self):
        today = timezone.now().date()
        dref = DrefFactory.create(end_date=today, status=Dref.Status.APPROVED)
        dref.end_date = today + timedelta(days=10)
        dref.save()
        self.assertEqual(
            dref.final_report_due_date, today + timedelta(days=10) + relativedelta(months=DREF_FINAL_REPORT_DUE_MONTHS)
        )

    def test_due_date_is_none_for_non_approved_dref_without_approved_update(self):
        # An application that hasn't been Approved yet isn't a real operation yet, so its own
        # end_date must not be used as a fallback while no Operational Update has been approved for it.
        today = timezone.now().date()
        for status in (Dref.Status.DRAFT, Dref.Status.FINALIZING, Dref.Status.FINALIZED, Dref.Status.FAILED):
            with self.subTest(status=status):
                dref = DrefFactory.create(end_date=today, status=status)
                self.assertIsNone(dref.final_report_due_date)

    def test_due_date_uses_end_date_for_non_approved_dref_with_approved_update_lacking_end_date(self):
        # The not-Approved skip only applies when there's no approved Operational Update at all; once
        # one exists (even if it doesn't itself override the end date), the application's end_date is
        # still a valid fallback, regardless of the application's own status.
        for index, status in enumerate((Dref.Status.DRAFT, Dref.Status.FINALIZING, Dref.Status.FINALIZED, Dref.Status.FAILED)):
            with self.subTest(status=status):
                dref = DrefFactory.create(appeal_code=f"MDRXXNA{index}", end_date=date(2026, 1, 31), status=status)
                DrefOperationalUpdateFactory.create(
                    dref=dref,
                    appeal_code=dref.appeal_code,
                    status=Dref.Status.APPROVED,
                    date_of_approval=date(2026, 2, 1),
                    new_operational_end_date=None,
                )
                dref.refresh_from_db()
                self.assertEqual(
                    dref.final_report_due_date, date(2026, 1, 31) + relativedelta(months=DREF_FINAL_REPORT_DUE_MONTHS)
                )


class DrefFinalReportAlertTasksTest(TestCase):
    def setUp(self):
        self.dref = DrefFactory.create(
            appeal_code="MDRXX001",
            end_date=timezone.now().date(),
            status=Dref.Status.APPROVED,
            ifrc_appeal_manager_email="appeal.manager@example.com",
            ifrc_project_manager_email="project.manager@example.com",
            national_society_contact_email="ns.contact@example.com",
            country=create_country_with_regional_focal_points(emails=("regional.focal@example.com",)),
        )

    @mock.patch("dref.tasks.send_notification_dref")
    def test_send_final_report_implementation_end_email(self, mock_send_notification):
        send_final_report_implementation_end_email(self.dref.id)

        mock_send_notification.assert_called_once()
        _, kwargs = mock_send_notification.call_args
        self.assertIn("appeal.manager@example.com", kwargs["recipients"])
        self.assertIn("project.manager@example.com", kwargs["recipients"])
        self.assertIn("ns.contact@example.com", kwargs["recipients"])
        self.assertIn("regional.focal@example.com", kwargs["cc_recipients"])
        self.assertIn("MDRXX001", kwargs["subject"])

        self.dref.refresh_from_db()
        self.assertIsNotNone(self.dref.final_report_implementation_end_alert_sent_at)

    @mock.patch("dref.tasks.send_notification_dref")
    def test_send_final_report_reminder_email(self, mock_send_notification):
        send_final_report_reminder_email(self.dref.id)

        mock_send_notification.assert_called_once()
        self.dref.refresh_from_db()
        self.assertIsNotNone(self.dref.final_report_reminder_alert_sent_at)

    @mock.patch("dref.tasks.send_notification_dref")
    def test_send_final_report_overdue_email_seeds_recurring_timestamp(self, mock_send_notification):
        send_final_report_overdue_email(self.dref.id)

        mock_send_notification.assert_called_once()
        self.dref.refresh_from_db()
        self.assertIsNotNone(self.dref.final_report_overdue_alert_sent_at)
        self.assertIsNotNone(self.dref.final_report_recurring_overdue_alert_sent_at)

    @mock.patch("dref.tasks.send_notification_dref")
    def test_send_final_report_recurring_overdue_email(self, mock_send_notification):
        send_final_report_recurring_overdue_email(self.dref.id)

        mock_send_notification.assert_called_once()
        self.dref.refresh_from_db()
        self.assertIsNotNone(self.dref.final_report_recurring_overdue_alert_sent_at)

    @mock.patch("dref.tasks.send_notification_dref")
    def test_task_is_noop_for_missing_dref(self, mock_send_notification):
        result = send_final_report_reminder_email(999999)

        self.assertIsNone(result)
        mock_send_notification.assert_not_called()


@mock.patch("dref.management.commands.dref_final_report_alert.send_final_report_recurring_overdue_email")
@mock.patch("dref.management.commands.dref_final_report_alert.send_final_report_overdue_email")
@mock.patch("dref.management.commands.dref_final_report_alert.send_final_report_reminder_email")
@mock.patch("dref.management.commands.dref_final_report_alert.send_final_report_implementation_end_email")
class DrefFinalReportAlertCommandTest(TestCase):
    # end_date this far in the past puts final_report_due_date exactly 1 recurring interval ago.
    RECURRING_DUE_MONTHS_AGO = DREF_FINAL_REPORT_DUE_MONTHS + DREF_FINAL_REPORT_RECURRING_OVERDUE_INTERVAL_MONTHS

    def setUp(self):
        self.today = timezone.now().date()

    def _create_dref(self, **kwargs):
        kwargs.setdefault("type_of_dref", Dref.DrefType.RESPONSE)
        # Not Draft by default, so these Drefs' own end_date is a usable fallback (see
        # get_final_report_operation_end_date) unless a test overrides status to specifically
        # exercise the Draft-skip behavior.
        kwargs.setdefault("status", Dref.Status.APPROVED)
        return DrefFactory.create(**kwargs)

    def test_alerts_wait_for_approved_operational_extension(
        self, mock_implementation_end, mock_reminder, mock_overdue, mock_recurring
    ):
        dref = self._create_dref(
            appeal_code="MDRXX001",
            end_date=self.today - relativedelta(months=self.RECURRING_DUE_MONTHS_AGO),
        )
        DrefOperationalUpdateFactory.create(
            dref=dref,
            appeal_code=dref.appeal_code,
            status=Dref.Status.APPROVED,
            date_of_approval=self.today,
            new_operational_end_date=self.today + relativedelta(months=1),
        )

        call_command("dref_final_report_alert")

        mock_implementation_end.assert_not_called()
        mock_reminder.assert_not_called()
        mock_overdue.assert_not_called()
        mock_recurring.assert_not_called()

    def test_reminder_uses_approved_operational_end_date(
        self, mock_implementation_end, mock_reminder, mock_overdue, mock_recurring
    ):
        dref = self._create_dref(appeal_code="MDRXX001", end_date=self.today)
        DrefOperationalUpdateFactory.create(
            dref=dref,
            appeal_code=dref.appeal_code,
            status=Dref.Status.APPROVED,
            date_of_approval=self.today,
            new_operational_end_date=self.today
            - relativedelta(months=DREF_FINAL_REPORT_DUE_MONTHS - DREF_FINAL_REPORT_REMINDER_MONTHS_BEFORE_DUE),
        )

        call_command("dref_final_report_alert")

        mock_reminder.assert_called_once_with(dref.id)

    def test_implementation_end_alert_sent_when_end_date_is_today(
        self, mock_implementation_end, mock_reminder, mock_overdue, mock_recurring
    ):
        dref = self._create_dref(end_date=self.today)

        call_command("dref_final_report_alert")

        mock_implementation_end.assert_called_once_with(dref.id)

    def test_implementation_end_alert_skipped_for_loan_type(
        self, mock_implementation_end, mock_reminder, mock_overdue, mock_recurring
    ):
        self._create_dref(end_date=self.today, type_of_dref=Dref.DrefType.LOAN)

        call_command("dref_final_report_alert")

        mock_implementation_end.assert_not_called()

    def test_alerts_skipped_when_latest_operational_update_is_loan(
        self, mock_implementation_end, mock_reminder, mock_overdue, mock_recurring
    ):
        dref = self._create_dref(
            appeal_code="MDRXX001",
            end_date=self.today - relativedelta(months=self.RECURRING_DUE_MONTHS_AGO),
            final_report_overdue_alert_sent_at=timezone.now(),
        )
        DrefOperationalUpdateFactory.create(
            dref=dref,
            appeal_code=dref.appeal_code,
            type_of_dref=Dref.DrefType.LOAN,
            status=Dref.Status.APPROVED,
            date_of_approval=self.today,
            new_operational_end_date=self.today - relativedelta(months=self.RECURRING_DUE_MONTHS_AGO),
        )

        call_command("dref_final_report_alert")

        mock_implementation_end.assert_not_called()
        mock_reminder.assert_not_called()
        mock_overdue.assert_not_called()
        mock_recurring.assert_not_called()

    def test_alerts_skipped_and_warning_logged_when_overdue_more_than_12_months(
        self, mock_implementation_end, mock_reminder, mock_overdue, mock_recurring
    ):
        dref = self._create_dref(
            end_date=self.today
            - relativedelta(months=DREF_FINAL_REPORT_DUE_MONTHS + MAX_FINAL_REPORT_OVERDUE_MONTHS)
            - timedelta(days=1),
        )

        with mock.patch("dref.management.commands.dref_final_report_alert.logger.warning") as mock_warning:
            call_command("dref_final_report_alert")

        mock_implementation_end.assert_not_called()
        mock_reminder.assert_not_called()
        mock_overdue.assert_not_called()
        mock_recurring.assert_not_called()
        mock_warning.assert_called_once()
        self.assertIn(f"Dref ID={dref.id}", mock_warning.call_args.args[0])

    def test_recurring_alert_skipped_when_overdue_more_than_12_months(
        self, mock_implementation_end, mock_reminder, mock_overdue, mock_recurring
    ):
        last_sent = timezone.now() - timedelta(days=35)
        self._create_dref(
            end_date=self.today - relativedelta(months=DREF_FINAL_REPORT_DUE_MONTHS + MAX_FINAL_REPORT_OVERDUE_MONTHS + 1),
            final_report_overdue_alert_sent_at=last_sent,
            final_report_recurring_overdue_alert_sent_at=last_sent,
        )

        call_command("dref_final_report_alert")

        mock_recurring.assert_not_called()

    def test_alerts_not_skipped_when_exactly_12_months_overdue(
        self, mock_implementation_end, mock_reminder, mock_overdue, mock_recurring
    ):
        dref = self._create_dref(
            end_date=self.today - relativedelta(months=DREF_FINAL_REPORT_DUE_MONTHS + MAX_FINAL_REPORT_OVERDUE_MONTHS),
        )

        call_command("dref_final_report_alert")

        mock_overdue.assert_called_once_with(dref.id)

    def test_implementation_end_alert_skipped_once_already_sent(
        self, mock_implementation_end, mock_reminder, mock_overdue, mock_recurring
    ):
        self._create_dref(end_date=self.today, final_report_implementation_end_alert_sent_at=timezone.now())

        call_command("dref_final_report_alert")

        mock_implementation_end.assert_not_called()

    def test_implementation_end_alert_skipped_when_final_report_approved(
        self, mock_implementation_end, mock_reminder, mock_overdue, mock_recurring
    ):
        dref = self._create_dref(end_date=self.today)
        DrefFinalReportFactory.create(dref=dref, status=Dref.Status.APPROVED)

        call_command("dref_final_report_alert")

        mock_implementation_end.assert_not_called()

    def test_implementation_end_alert_not_skipped_for_draft_final_report(
        self, mock_implementation_end, mock_reminder, mock_overdue, mock_recurring
    ):
        dref = self._create_dref(end_date=self.today)
        DrefFinalReportFactory.create(dref=dref, status=Dref.Status.DRAFT)

        call_command("dref_final_report_alert")

        mock_implementation_end.assert_called_once_with(dref.id)

    def test_reminder_alert_sent_1_month_before_due_date(
        self, mock_implementation_end, mock_reminder, mock_overdue, mock_recurring
    ):
        end_date = self.today - relativedelta(months=DREF_FINAL_REPORT_DUE_MONTHS - DREF_FINAL_REPORT_REMINDER_MONTHS_BEFORE_DUE)
        dref = self._create_dref(end_date=end_date)

        call_command("dref_final_report_alert")

        mock_reminder.assert_called_once_with(dref.id)

    def test_overdue_alert_sent_when_due_date_is_today(
        self, mock_implementation_end, mock_reminder, mock_overdue, mock_recurring
    ):
        end_date = self.today - relativedelta(months=DREF_FINAL_REPORT_DUE_MONTHS)
        dref = self._create_dref(end_date=end_date)

        call_command("dref_final_report_alert")

        mock_overdue.assert_called_once_with(dref.id)

    def test_implementation_end_alert_catches_up_when_end_date_is_in_the_past(
        self, mock_implementation_end, mock_reminder, mock_overdue, mock_recurring
    ):
        # Simulates a Dref whose implementation end date was missed (e.g. cron downtime) and never
        # triggered an alert - the catch-up filter (end_date <= today) must still send it.
        end_date = self.today - timedelta(days=5)
        dref = self._create_dref(end_date=end_date)

        call_command("dref_final_report_alert")

        mock_implementation_end.assert_called_once_with(dref.id)

    def test_reminder_alert_catches_up_when_reminder_date_is_in_the_past(
        self, mock_implementation_end, mock_reminder, mock_overdue, mock_recurring
    ):
        # Simulates a Dref whose reminder date was missed and never triggered an alert - the catch-up
        # filter (end_date <= target_end_date) must still send it.
        end_date = (
            self.today
            - relativedelta(months=DREF_FINAL_REPORT_DUE_MONTHS - DREF_FINAL_REPORT_REMINDER_MONTHS_BEFORE_DUE)
            - timedelta(days=5)
        )
        dref = self._create_dref(end_date=end_date)

        call_command("dref_final_report_alert")

        mock_reminder.assert_called_once_with(dref.id)

    def test_overdue_alert_catches_up_when_due_date_is_in_the_past_and_never_sent(
        self, mock_implementation_end, mock_reminder, mock_overdue, mock_recurring
    ):
        # Regression test for the "stuck record" bug: a Dref whose final_report_due_date already passed,
        # but which never received an overdue alert (e.g. because it missed the previous exact-day
        # match), must be caught up by the next run instead of being permanently skipped - which also
        # unblocks recurring overdue alerts from ever starting for it.
        end_date = self.today - relativedelta(months=DREF_FINAL_REPORT_DUE_MONTHS) - timedelta(days=60)
        dref = self._create_dref(end_date=end_date)

        call_command("dref_final_report_alert")

        mock_overdue.assert_called_once_with(dref.id)

    def test_recurring_overdue_alert_sent_after_interval_elapsed(
        self, mock_implementation_end, mock_reminder, mock_overdue, mock_recurring
    ):
        # end_date + 4 months = due_date (end_date + 3 months) + 1 recurring interval = today.
        last_sent = timezone.now() - timedelta(days=35)
        dref = self._create_dref(
            end_date=self.today - relativedelta(months=self.RECURRING_DUE_MONTHS_AGO),
            final_report_overdue_alert_sent_at=last_sent,
            final_report_recurring_overdue_alert_sent_at=last_sent,
        )

        call_command("dref_final_report_alert")

        mock_recurring.assert_called_once_with(dref.id)

    def test_recurring_overdue_alert_skipped_before_interval_elapses(
        self, mock_implementation_end, mock_reminder, mock_overdue, mock_recurring
    ):
        # due_date lands ~10 days ago - overdue, but less than a full recurring interval has elapsed.
        end_date = (self.today - timedelta(days=10)) - relativedelta(months=DREF_FINAL_REPORT_DUE_MONTHS)
        last_sent = timezone.now() - timedelta(days=10)
        self._create_dref(
            end_date=end_date,
            final_report_overdue_alert_sent_at=last_sent,
            final_report_recurring_overdue_alert_sent_at=last_sent,
        )

        call_command("dref_final_report_alert")

        mock_recurring.assert_not_called()

    def test_recurring_overdue_alert_skipped_if_already_sent_today(
        self, mock_implementation_end, mock_reminder, mock_overdue, mock_recurring
    ):
        last_sent = timezone.now()
        self._create_dref(
            end_date=self.today - relativedelta(months=self.RECURRING_DUE_MONTHS_AGO),
            final_report_overdue_alert_sent_at=last_sent - timedelta(days=35),
            final_report_recurring_overdue_alert_sent_at=last_sent,
        )

        call_command("dref_final_report_alert")

        mock_recurring.assert_not_called()

    def test_recurring_overdue_alert_skipped_when_final_report_approved(
        self, mock_implementation_end, mock_reminder, mock_overdue, mock_recurring
    ):
        last_sent = timezone.now() - timedelta(days=35)
        dref = self._create_dref(
            end_date=self.today - relativedelta(months=self.RECURRING_DUE_MONTHS_AGO),
            final_report_overdue_alert_sent_at=last_sent,
            final_report_recurring_overdue_alert_sent_at=last_sent,
        )
        DrefFinalReportFactory.create(dref=dref, status=Dref.Status.APPROVED)

        call_command("dref_final_report_alert")

        mock_recurring.assert_not_called()

    def test_only_latest_dref_per_appeal_code_gets_alerts(
        self, mock_implementation_end, mock_reminder, mock_overdue, mock_recurring
    ):
        # Several Dref rows share one appeal_code - only the one with the max id may trigger alerts.
        self._create_dref(appeal_code="MDRXX001", end_date=self.today)
        self._create_dref(appeal_code="MDRXX001", end_date=self.today)
        latest = self._create_dref(appeal_code="MDRXX001", end_date=self.today)

        call_command("dref_final_report_alert")

        mock_implementation_end.assert_called_once_with(latest.id)

    def test_only_latest_dref_per_appeal_code_gets_overdue_and_recurring_alerts(
        self, mock_implementation_end, mock_reminder, mock_overdue, mock_recurring
    ):
        end_date = self.today - relativedelta(months=DREF_FINAL_REPORT_DUE_MONTHS)
        self._create_dref(appeal_code="MDRXX001", end_date=end_date)
        latest_overdue = self._create_dref(appeal_code="MDRXX001", end_date=end_date)
        last_sent = timezone.now() - timedelta(days=35)
        recurring_end_date = self.today - relativedelta(months=self.RECURRING_DUE_MONTHS_AGO)
        recurring_kwargs = {
            "end_date": recurring_end_date,
            "final_report_overdue_alert_sent_at": last_sent,
            "final_report_recurring_overdue_alert_sent_at": last_sent,
        }
        self._create_dref(appeal_code="MDRXX002", **recurring_kwargs)
        latest_recurring = self._create_dref(appeal_code="MDRXX002", **recurring_kwargs)

        call_command("dref_final_report_alert")

        mock_overdue.assert_called_once_with(latest_overdue.id)
        mock_recurring.assert_called_once_with(latest_recurring.id)

    def test_older_dref_is_skipped_even_if_latest_dref_has_approved_final_report(
        self, mock_implementation_end, mock_reminder, mock_overdue, mock_recurring
    ):
        self._create_dref(appeal_code="MDRXX001", end_date=self.today)
        latest = self._create_dref(appeal_code="MDRXX001", end_date=self.today)
        DrefFinalReportFactory.create(dref=latest, status=Dref.Status.APPROVED)

        call_command("dref_final_report_alert")

        mock_implementation_end.assert_not_called()

    def test_older_dref_is_skipped_even_if_latest_dref_already_sent_the_alert(
        self, mock_implementation_end, mock_reminder, mock_overdue, mock_recurring
    ):
        self._create_dref(appeal_code="MDRXX001", end_date=self.today)
        self._create_dref(
            appeal_code="MDRXX001",
            end_date=self.today,
            final_report_implementation_end_alert_sent_at=timezone.now(),
        )

        call_command("dref_final_report_alert")

        mock_implementation_end.assert_not_called()

    def test_each_appeal_code_gets_its_own_alert(self, mock_implementation_end, mock_reminder, mock_overdue, mock_recurring):
        first = self._create_dref(appeal_code="MDRXX001", end_date=self.today)
        second = self._create_dref(appeal_code="MDRXX002", end_date=self.today)

        call_command("dref_final_report_alert")

        self.assertEqual(
            sorted(call.args[0] for call in mock_implementation_end.call_args_list),
            sorted([first.id, second.id]),
        )

    def test_drefs_without_appeal_code_are_not_grouped(
        self, mock_implementation_end, mock_reminder, mock_overdue, mock_recurring
    ):
        first = self._create_dref(appeal_code=None, end_date=self.today)
        second = self._create_dref(appeal_code="", end_date=self.today)

        call_command("dref_final_report_alert")

        self.assertEqual(
            sorted(call.args[0] for call in mock_implementation_end.call_args_list),
            sorted([first.id, second.id]),
        )

    def test_out_of_scope_dref_with_same_appeal_code_does_not_hide_the_in_scope_one(
        self, mock_implementation_end, mock_reminder, mock_overdue, mock_recurring
    ):
        in_scope = self._create_dref(appeal_code="MDRXX001", end_date=self.today)
        self._create_dref(appeal_code="MDRXX001", end_date=self.today, type_of_dref=Dref.DrefType.LOAN)

        call_command("dref_final_report_alert")

        mock_implementation_end.assert_called_once_with(in_scope.id)

    def test_skipped_appeal_codes_get_no_alerts_of_any_kind(
        self, mock_implementation_end, mock_reminder, mock_overdue, mock_recurring
    ):
        skipped_appeal_code = next(iter(SKIP_APPEAL_CODES))
        recurring_end_date = self.today - relativedelta(months=self.RECURRING_DUE_MONTHS_AGO)
        last_sent = timezone.now() - timedelta(days=35)
        self._create_dref(
            appeal_code=skipped_appeal_code,
            end_date=recurring_end_date,
            final_report_overdue_alert_sent_at=last_sent,
            final_report_recurring_overdue_alert_sent_at=last_sent,
        )

        call_command("dref_final_report_alert")

        mock_implementation_end.assert_not_called()
        mock_reminder.assert_not_called()
        mock_overdue.assert_not_called()
        mock_recurring.assert_not_called()

    def test_non_skipped_appeal_code_still_gets_alerts(
        self, mock_implementation_end, mock_reminder, mock_overdue, mock_recurring
    ):
        dref = self._create_dref(appeal_code="MDRXX001", end_date=self.today)

        call_command("dref_final_report_alert")

        mock_implementation_end.assert_called_once_with(dref.id)

    def test_non_approved_dref_without_approved_update_gets_no_alerts(
        self, mock_implementation_end, mock_reminder, mock_overdue, mock_recurring
    ):
        # An application that hasn't been Approved yet, with no approved Operational Update, isn't a
        # real operation yet; its own (possibly deeply overdue) end_date must not drive any final
        # report alert, regardless of which non-Approved status it's in.
        for status in (Dref.Status.DRAFT, Dref.Status.FINALIZING, Dref.Status.FINALIZED, Dref.Status.FAILED):
            with self.subTest(status=status):
                self._create_dref(
                    appeal_code="MDRXX001",
                    end_date=self.today - relativedelta(months=self.RECURRING_DUE_MONTHS_AGO),
                    status=status,
                )

                call_command("dref_final_report_alert")

                mock_implementation_end.assert_not_called()
                mock_reminder.assert_not_called()
                mock_overdue.assert_not_called()
                mock_recurring.assert_not_called()

    def test_draft_dref_with_approved_operational_update_still_gets_alerts(
        self, mock_implementation_end, mock_reminder, mock_overdue, mock_recurring
    ):
        # The not-Approved skip only applies when there's no approved Operational Update at all; once
        # one is approved, alerts resume even though the application itself remains Draft.
        dref = self._create_dref(appeal_code="MDRXX001", end_date=self.today, status=Dref.Status.DRAFT)
        DrefOperationalUpdateFactory.create(
            dref=dref,
            appeal_code=dref.appeal_code,
            status=Dref.Status.APPROVED,
            date_of_approval=self.today,
            new_operational_end_date=self.today,
        )

        call_command("dref_final_report_alert")

        mock_implementation_end.assert_called_once_with(dref.id)

    def test_finalizing_dref_with_approved_operational_update_still_gets_alerts(
        self, mock_implementation_end, mock_reminder, mock_overdue, mock_recurring
    ):
        dref = self._create_dref(appeal_code="MDRXX001", end_date=self.today, status=Dref.Status.FINALIZING)
        DrefOperationalUpdateFactory.create(
            dref=dref,
            appeal_code=dref.appeal_code,
            status=Dref.Status.APPROVED,
            date_of_approval=self.today,
            new_operational_end_date=self.today,
        )

        call_command("dref_final_report_alert")

        mock_implementation_end.assert_called_once_with(dref.id)

    def test_finalized_dref_with_approved_operational_update_still_gets_alerts(
        self, mock_implementation_end, mock_reminder, mock_overdue, mock_recurring
    ):
        dref = self._create_dref(appeal_code="MDRXX001", end_date=self.today, status=Dref.Status.FINALIZED)
        DrefOperationalUpdateFactory.create(
            dref=dref,
            appeal_code=dref.appeal_code,
            status=Dref.Status.APPROVED,
            date_of_approval=self.today,
            new_operational_end_date=self.today,
        )

        call_command("dref_final_report_alert")

        mock_implementation_end.assert_called_once_with(dref.id)

    def test_failed_dref_with_approved_operational_update_still_gets_alerts(
        self, mock_implementation_end, mock_reminder, mock_overdue, mock_recurring
    ):
        dref = self._create_dref(appeal_code="MDRXX001", end_date=self.today, status=Dref.Status.FAILED)
        DrefOperationalUpdateFactory.create(
            dref=dref,
            appeal_code=dref.appeal_code,
            status=Dref.Status.APPROVED,
            date_of_approval=self.today,
            new_operational_end_date=self.today,
        )

        call_command("dref_final_report_alert")

        mock_implementation_end.assert_called_once_with(dref.id)


class GetFinalReportAlertRecipientsTest(TestCase):
    def setUp(self):
        self.dref = DrefFactory.create(
            appeal_code="MDRXX002",
            ifrc_appeal_manager_email="dref.appeal.manager@example.com",
            ifrc_project_manager_email="dref.project.manager@example.com",
            national_society_contact_email="dref.ns.contact@example.com",
            country=create_country_with_regional_focal_points(emails=("dref.regional.focal@example.com",)),
        )

    def test_latest_approved_operational_update_is_none_when_none_exist(self):
        self.assertIsNone(get_latest_approved_operational_update(self.dref))

    def test_latest_approved_operational_update_ignores_unapproved_ones(self):
        DrefOperationalUpdateFactory.create(
            dref=self.dref, appeal_code=self.dref.appeal_code, status=Dref.Status.DRAFT, date_of_approval=None
        )

        self.assertIsNone(get_latest_approved_operational_update(self.dref))

    def test_latest_approved_operational_update_matches_via_appeal_code_not_fk(self):
        # Deliberately attached to a different Dref to prove matching is done via appeal_code, not
        # the Operational Update's own `dref` FK.
        other_dref = DrefFactory.create(appeal_code=self.dref.appeal_code)
        operational_update = DrefOperationalUpdateFactory.create(
            dref=other_dref,
            appeal_code=self.dref.appeal_code,
            status=Dref.Status.APPROVED,
            date_of_approval=timezone.now().date(),
        )

        self.assertEqual(get_latest_approved_operational_update(self.dref), operational_update)

    def test_latest_approved_operational_update_picks_most_recently_approved(self):
        today = timezone.now().date()
        DrefOperationalUpdateFactory.create(
            dref=self.dref,
            appeal_code=self.dref.appeal_code,
            status=Dref.Status.APPROVED,
            date_of_approval=today - timedelta(days=10),
            operational_update_number=1,
        )
        latest = DrefOperationalUpdateFactory.create(
            dref=self.dref,
            appeal_code=self.dref.appeal_code,
            status=Dref.Status.APPROVED,
            date_of_approval=today,
            operational_update_number=2,
        )

        self.assertEqual(get_latest_approved_operational_update(self.dref), latest)

    def test_recipients_fall_back_to_dref_contacts_when_no_operational_update_exists(self):
        to_emails, cc_emails = get_final_report_alert_recipients(self.dref)

        self.assertEqual(
            to_emails,
            [
                "dref.appeal.manager@example.com",
                "dref.project.manager@example.com",
                "dref.ns.contact@example.com",
            ],
        )
        self.assertEqual(cc_emails, ["dref.regional.focal@example.com"])

    def test_recipients_fall_back_to_dref_contacts_when_operational_update_is_not_approved(self):
        DrefOperationalUpdateFactory.create(
            dref=self.dref,
            appeal_code=self.dref.appeal_code,
            status=Dref.Status.DRAFT,
            date_of_approval=None,
            ifrc_appeal_manager_email="ou.appeal.manager@example.com",
        )

        to_emails, _ = get_final_report_alert_recipients(self.dref)

        self.assertEqual(to_emails[0], "dref.appeal.manager@example.com")

    def test_recipients_use_approved_operational_update_contacts(self):
        DrefOperationalUpdateFactory.create(
            dref=self.dref,
            appeal_code=self.dref.appeal_code,
            status=Dref.Status.APPROVED,
            date_of_approval=timezone.now().date(),
            ifrc_appeal_manager_email="ou.appeal.manager@example.com",
            ifrc_project_manager_email="ou.project.manager@example.com",
            national_society_contact_email="ou.ns.contact@example.com",
        )

        to_emails, cc_emails = get_final_report_alert_recipients(self.dref)

        self.assertEqual(
            to_emails,
            [
                "ou.appeal.manager@example.com",
                "ou.project.manager@example.com",
                "ou.ns.contact@example.com",
            ],
        )
        # cc_emails are sourced from the Dref's Country's Region, not the Operational Update.
        self.assertEqual(cc_emails, ["dref.regional.focal@example.com"])

    def test_recipients_fall_back_per_field_when_operational_update_contact_is_blank(self):
        DrefOperationalUpdateFactory.create(
            dref=self.dref,
            appeal_code=self.dref.appeal_code,
            status=Dref.Status.APPROVED,
            date_of_approval=timezone.now().date(),
            ifrc_appeal_manager_email="ou.appeal.manager@example.com",
            ifrc_project_manager_email="",
            national_society_contact_email=None,
        )

        to_emails, cc_emails = get_final_report_alert_recipients(self.dref)

        self.assertEqual(
            to_emails,
            [
                "ou.appeal.manager@example.com",  # overridden by the Operational Update
                "dref.project.manager@example.com",  # fallback: blank on the Operational Update
                "dref.ns.contact@example.com",  # fallback: None on the Operational Update
            ],
        )
        self.assertEqual(cc_emails, ["dref.regional.focal@example.com"])

    def test_recipients_fall_back_to_dref_contacts_when_dref_has_no_appeal_code(self):
        dref = DrefFactory.create(appeal_code=None, ifrc_appeal_manager_email="dref.appeal.manager@example.com")
        DrefOperationalUpdateFactory.create(
            dref=dref,
            appeal_code=None,
            date_of_approval=timezone.now().date(),
            ifrc_appeal_manager_email="ou.appeal.manager@example.com",
        )

        to_emails, _ = get_final_report_alert_recipients(dref)

        self.assertEqual(to_emails[0], "dref.appeal.manager@example.com")


class GetRegionalFocalPointEmailsTest(TestCase):
    def test_returns_empty_list_when_dref_has_no_country(self):
        dref = DrefFactory.create(country=None)

        self.assertEqual(get_regional_focal_point_emails(dref), [])

    def test_returns_empty_list_when_country_has_no_region(self):
        dref = DrefFactory.create(country=CountryFactory.create(region=None))

        self.assertEqual(get_regional_focal_point_emails(dref), [])

    def test_returns_empty_list_when_regional_focal_point_group_does_not_exist(self):
        # No Group is created for this Region, unlike create_country_with_regional_focal_points.
        country = CountryFactory.create(region=RegionFactory.create(name=RegionName.EUROPE))
        dref = DrefFactory.create(country=country)

        self.assertEqual(get_regional_focal_point_emails(dref), [])

    def test_returns_empty_list_when_regional_focal_point_group_has_no_members(self):
        country = CountryFactory.create(region=RegionFactory.create(name=RegionName.EUROPE))
        Group.objects.create(name=DREF_REGIONAL_FOCAL_POINT_GROUP_NAMES[RegionName.EUROPE])
        dref = DrefFactory.create(country=country)

        self.assertEqual(get_regional_focal_point_emails(dref), [])

    def test_returns_emails_of_all_active_members_of_the_matching_region_group(self):
        country = create_country_with_regional_focal_points(
            region_name=RegionName.ASIA_PACIFIC,
            emails=("focal.one@example.com", "focal.two@example.com"),
        )
        dref = DrefFactory.create(country=country)

        self.assertCountEqual(
            get_regional_focal_point_emails(dref),
            ["focal.one@example.com", "focal.two@example.com"],
        )

    def test_excludes_inactive_members_and_members_with_blank_email(self):
        country = create_country_with_regional_focal_points(region_name=RegionName.MENA, emails=("active.focal@example.com",))
        group = Group.objects.get(name=DREF_REGIONAL_FOCAL_POINT_GROUP_NAMES[RegionName.MENA])
        UserFactory.create(email="inactive.focal@example.com", is_active=False).groups.add(group)
        UserFactory.create(email="").groups.add(group)
        dref = DrefFactory.create(country=country)

        self.assertEqual(get_regional_focal_point_emails(dref), ["active.focal@example.com"])

    def test_excludes_members_of_other_regions_groups(self):
        africa_country = create_country_with_regional_focal_points(
            region_name=RegionName.AFRICA, emails=("africa.focal@example.com",)
        )
        create_country_with_regional_focal_points(region_name=RegionName.AMERICAS, emails=("americas.focal@example.com",))
        dref = DrefFactory.create(country=africa_country)

        self.assertEqual(get_regional_focal_point_emails(dref), ["africa.focal@example.com"])
