from datetime import timedelta

from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase


class TestLiveAttendance(TransactionCase):
    def test_live_updates_and_manual_edits(self):
        emp = self.env["hr.employee"].create({"name": "Live test"})
        mapping = self.env["tdb.d2000.mapping"].create({
            "code": "99123", "company_id": self.env.company.id, "employee_id": emp.id,
        })
        day = self.env["tdb.d2000.day"].create({
            "mapping_id": mapping.id, "day": "2026-01-10",
            "first": "2026-01-10 08:00:00", "total": 1,
        })
        day._update_today_attendance()
        att = day.live_attendance_id
        self.assertTrue(att)
        self.assertFalse(att.check_out)
        day.write({"last": "2026-01-10 17:00:00", "total": 2})
        day._update_today_attendance()
        self.assertEqual(att.check_out - att.check_in, timedelta(hours=9))
        att.write({"check_out": att.check_out + timedelta(minutes=15)})
        edited = att.check_out
        day.write({"last": "2026-01-10 18:00:00"})
        day._update_today_attendance()
        self.assertEqual(att.check_out, edited)

    def test_report_range(self):
        report = self.env["tdb.d2000.portal"]
        with self.assertRaises(UserError):
            report.web_report("2026-01-01", "2027-01-01")
        self.assertIsInstance(report.web_report("2026-01-01", "2026-01-31"), list)
