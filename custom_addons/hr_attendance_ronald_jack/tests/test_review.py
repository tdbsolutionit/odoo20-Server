import os
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.service.model import call_kw
from odoo.tests.common import TransactionCase


class TestReview(TransactionCase):
    def sync(self, *hours, via_cron=False):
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
            admin = self.env.ref("base.user_admin")
            if via_cron:
                cron = self.env.ref("hr_attendance_ronald_jack.cron_read")
                cron.ir_actions_server_id.with_user(admin).run()
            else:
                call_kw(
                    self.env["tdb.d2000.log"].with_user(admin), "action_sync", [[]], {}
                )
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

    def test_sdk_failure_does_not_expose_configuration(self):
        config = {
            "D2000_HOST": "secret.invalid",
            "D2000_MAC": "02:00:00:00:00:99",
            "D2000_COMM_KEY": "123456",
        }
        error = RuntimeError(" ".join(config.values()))
        for stage in ("constructor", "connect", "disconnect"):
            with (
                self.subTest(stage=stage),
                patch.dict(os.environ, config),
                patch("zk.ZK") as sdk,
            ):
                client = sdk.return_value
                session = client.connect.return_value
                if stage == "constructor":
                    sdk.side_effect = error
                elif stage == "connect":
                    client.connect.side_effect = error
                else:
                    session.disconnect.side_effect = error
                with self.assertRaises(UserError) as caught:
                    self.env["tdb.d2000.log"].action_sync()
                self.assertIsNone(caught.exception.__context__)
                for value in config.values():
                    self.assertNotIn(value, str(caught.exception))
                self.assertFalse(sdk.call_args.kwargs["verbose"])

    def test_scheduled_action_read_only(self):
        day = self.sync(8, 17, via_cron=True)
        self.assertFalse(day.attendance_id)
        logs = self.env["tdb.d2000.log"].with_user(self.env.ref("base.user_admin"))
        self.assertFalse(logs.has_access("write"))
        self.sync(8, 17)
        self.assertEqual(logs.search_count([]), 2)

    def roster(self, people):
        admin = self.env.ref("base.user_admin")
        mapping = self.env["tdb.d2000.mapping"].with_user(admin)
        mac = "02:00:00:00:00:01"
        with (
            patch.dict(
                os.environ,
                {
                    "D2000_HOST": "device.invalid",
                    "D2000_MAC": mac,
                    "D2000_COMM_KEY": "123",
                },
            ),
            patch("zk.ZK") as sdk,
        ):
            c = sdk.return_value.connect.return_value
            c.get_mac.return_value = mac
            c.users = len(people)
            c.get_users.return_value = [
                SimpleNamespace(user_id=k, name=v) for k, v in people
            ]
            call_kw(mapping, "action_sync_users", [[]], {})
            c.get_attendance.assert_not_called()
            c.disconnect.assert_called_once()
        return mapping.search([], order="code")

    def review(self, links):
        action = call_kw(links, "action_review", [links.ids], {})
        return links.env[action["res_model"]].browse(action["res_id"])

    def test_roster_review(self):
        day = self.sync(8, 17)
        data = [("01", "TestDeltaOne"), ("02", "NN-02")]
        links = self.roster(data)
        self.assertEqual(len(links), 2)
        self.assertFalse(links.employee_id)
        self.assertEqual(day.device_name, "TestDeltaOne")
        wizard = self.review(links)
        with self.assertRaises(UserError):
            wizard.action_confirm()
        self.assertFalse(links.employee_id)
        wizard.line_ids[1].name = "Test Delta Two"
        wizard.action_confirm()
        self.assertEqual(len(links.employee_id), 2)
        self.assertEqual(day.employee_id.name, "TestDeltaOne")
        logs = self.env["tdb.d2000.log"].search([])
        self.assertEqual(logs.employee_id, day.employee_id)
        self.assertFalse(day.attendance_id)
        with self.assertRaises(UserError):
            wizard.action_confirm()
        old = links.employee_id.ids
        updated = self.roster([("01", "UpdatedAlias")])
        self.assertEqual(updated.employee_id.ids, old)
        self.assertFalse(updated[1].present)
        self.assertEqual(day.employee_id.name, "TestDeltaOne")

    def test_duplicate_and_stale(self):
        links = self.roster([("05", "Test Example"), ("06", "testexample")])
        with self.assertRaises(UserError):
            self.review(links).action_confirm()
        wizard = self.review(links[0])
        self.roster([("05", "TestExampleNew"), ("06", "testexample")])
        with self.assertRaises(UserError):
            wizard.action_confirm()
        archived = self.env["hr.employee"].create({"name": "Test Example"})
        archived.active = False
        with self.assertRaises(UserError):
            self.review(links[1]).action_confirm()
        self.review(links[0]).action_confirm()
        self.assertTrue(links[0].employee_id)
        self.assertFalse(links[1].employee_id)

    def test_incomplete_roster_and_access(self):
        links = self.roster([("01", "Example A"), ("02", "Example B")])
        with self.assertRaises(UserError):
            self.roster([("01", "Example A"), ("01", "Example C")])
        self.assertEqual(links.mapped("present"), [True, True])
        with self.assertRaises(UserError):
            links.with_user(self.env.ref("base.public_user")).action_sync_users()
        self.assertFalse(links.employee_id)
