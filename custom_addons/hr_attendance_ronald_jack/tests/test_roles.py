from unittest.mock import patch
from datetime import datetime
from odoo.exceptions import UserError, AccessError
from odoo.tests.common import TransactionCase, new_test_user
from odoo.service.model import call_kw
from .. import controls

PREFIX = "hr_attendance_ronald_jack."


class TestRoles(TransactionCase):
    def test_role_access(self):
        link = self.env["tdb.d2000.mapping"].create(
            {"code": "777", "company_id": self.env.company.id}
        )
        for role in ["group_hr", "group_manager"]:
            user = new_test_user(
                self.env, login=role, groups=PREFIX + role + ",base.group_allow_export"
            )
            self.assertFalse(user.has_group("base.group_system"))
            self.assertTrue(user.has_group(PREFIX + "group_hr"))
            obj = link.with_user(user)
            self.assertEqual(
                call_kw(
                    obj,
                    "search_read",
                    [],
                    dict(domain=[("id", "=", obj.id)], fields=["code"]),
                )[0]["code"],
                "777",
            )
            self.assertEqual(obj.export_data(["code"])["datas"][0][0], "777")
            form = obj.get_view(self.env.ref(PREFIX + "view_mapping").id, "list")
            self.assertNotIn("action_review", form["arch"])
            with self.assertRaises(UserError):
                obj.write({"employee_id": False})
            panel = self.env["tdb.d2000.panel"].with_user(user).create({})
            self.assertTrue(panel.counts)
            with self.assertRaises(UserError):
                panel.action_save()
            with self.assertRaises(AccessError):
                self.env["tdb.d2000.control"].with_user(user).create({})
            with self.assertRaises(UserError):
                self.env["tdb.d2000.control"].with_user(user).browse(
                    42
                ).action_restart()
        basic = new_test_user(self.env, login="no_d2000")
        with self.assertRaises(AccessError):
            link.with_user(basic).read(["code"])

    def test_control_admin(self):
        a = self.env.ref("base.user_admin")
        obj = self.env["tdb.d2000.control"].with_user(a).create({})
        with patch.object(controls, "connection") as conn:
            dev = conn.return_value.__enter__.return_value
            dev.get_time.return_value = datetime(2026, 12, 1, 8)
            dev.get_firmware_version.return_value = "Demo"
            dev.cards = 0

            def read(c, k):
                return (
                    "private-address" if k in controls.device_options.private else "1"
                )

            with patch.object(controls.device_options, "read", side_effect=read):
                obj.action_read()
                self.assertEqual(len(obj.lines), 77)
                self.assertNotIn("private-address", obj.lines.mapped("original"))
                line = obj.lines.filtered(lambda l: l.option == "VoiceOn")
                line.proposed = "0"
                with self.assertRaises(UserError):
                    line.action_apply()
                self.assertEqual(line.original, "1")
                with patch.object(
                    controls.device_options, "read", side_effect=["1", "0"]
                ):
                    line.action_apply()
                self.assertEqual(line.original, "0")

    def test_manager_approve_and_reporting(self):
        mgr = new_test_user(
            self.env,
            login="manager_d2000",
            groups=PREFIX + "group_manager,hr_attendance.group_hr_attendance_user",
        )
        emp = self.env["hr.employee"].create({"name": "D2000 approval test"})
        link = self.env["tdb.d2000.mapping"].create(
            {"code": "123", "employee_id": emp.id, "company_id": self.env.company.id}
        )
        day = self.env["tdb.d2000.day"].create(
            {
                "mapping_id": link.id,
                "day": "2025-01-02",
                "first": "2025-01-02 08:00:00",
                "last": "2025-01-02 17:00:00",
                "total": 2,
            }
        )
        report = day.with_user(mgr)
        report.action_approve()
        self.assertTrue(day.attendance_id)
        with self.assertRaises(UserError):
            report.action_approve()
        self.assertTrue(
            report.search_read(
                [("id", "=", day.id)],
                fields=[
                    "day",
                    "device_name",
                    "mapping_id",
                    "first",
                    "last",
                    "total",
                    "issue",
                    "attendance_id",
                ],
            )
        )
