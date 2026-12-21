import os
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase


class TestReview(TransactionCase):
    def sync(self, *hours):
        mac = "02:00:00:00:00:01"
        config = {
            "D2000_HOST": "device.invalid",
            "D2000_MAC": mac,
            "D2000_COMM_KEY": "123",
        }
        with patch.dict(os.environ, config), patch("zk.ZK") as device:
            connection = device.return_value.connect.return_value
            connection.get_mac.return_value = mac
            connection.records = len(hours)
            connection.get_attendance.return_value = [
                SimpleNamespace(
                    user_id="01",
                    timestamp=datetime(2024, 1, 2, hour),
                    status=1,
                    punch=1,
                )
                for hour in hours
            ]
            self.env["tdb.d2000.log"].action_sync()
            connection.disconnect.assert_called_once()
        day = self.env["tdb.d2000.day"].search([])
        day.ensure_one()
        return day

    def test_review(self):
        self.sync(17, 8, 12, 12)
        day = self.sync(17, 8, 12, 12)
        self.assertEqual(self.env["tdb.d2000.log"].search_count([]), 4)
        self.assertFalse(day.attendance_id)
        with self.assertRaises(UserError):
            day.action_approve()
        day.mapping_id.employee_id = self.env["hr.employee"].create(
            {"name": "Test D2000"}
        )
        day.action_approve()
        self.assertEqual(day.attendance_id.check_in, datetime(2024, 1, 2, 1))
        self.assertEqual(day.attendance_id.check_out, datetime(2024, 1, 2, 10))
        with self.assertRaises(UserError):
            day.action_approve()
        self.sync(17, 8, 12, 12, 18)
        self.assertTrue(day.issue)
        self.assertEqual(day.attendance_id.check_out, datetime(2024, 1, 2, 10))

    def test_missing_and_overlap(self):
        day = self.sync(8)
        emp = self.env["hr.employee"].create({"name": "Test D2000"})
        day.mapping_id.employee_id = emp
        with self.assertRaises(UserError):
            day.action_approve()
        self.sync(8, 17)
        self.assertFalse(day.issue)
        self.env["hr.attendance"].create(
            {
                "employee_id": emp.id,
                "check_in": datetime(2024, 1, 2, 2),
                "check_out": datetime(2024, 1, 2, 5),
            }
        )
        with self.assertRaises(UserError):
            day.action_approve()

    def test_admin_access_and_cron(self):
        admin = self.env.ref("base.user_admin")
        self.assertFalse(self.env.ref("hr_attendance_ronald_jack.cron_read").active)
        day = self.sync(8, 17).with_user(admin)
        day.mapping_id.employee_id = self.env["hr.employee"].create(
            {"name": "Test D2000"}
        )
        day.action_approve()
        self.assertTrue(day.attendance_id)
        self.assertFalse(
            day.with_user(self.env.ref("base.public_user")).has_access("read")
        )
