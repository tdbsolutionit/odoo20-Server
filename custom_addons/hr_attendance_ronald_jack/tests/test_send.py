import os
from types import SimpleNamespace
from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.service.model import call_kw
from odoo.tests.common import TransactionCase

from ..terminal import wait_event


class TestSend(TransactionCase):
    def setUp(self):
        super().setUp()
        config = {
            "D2000_HOST": "device.invalid",
            "D2000_MAC": "02:00:00:00:00:02",
            "D2000_COMM_KEY": "123",
            "D2000_ALLOW_ENROLL": "0",
        }
        cfg = patch.dict(os.environ, config)
        cfg.start()
        self.addCleanup(cfg.stop)
        sdk = patch("zk.ZK")
        self.c = sdk.start().return_value.connect.return_value
        self.addCleanup(sdk.stop)
        self.c.get_mac.return_value = config["D2000_MAC"]
        self.c.user_packet_size = 72
        self.c.users_cap = 3000
        self.users = [
            SimpleNamespace(uid=4, user_id="06", name="Old Account", privilege=14)
        ]

        def roster():
            self.c.users = len(self.users)
            return self.users

        def write(**kwargs):
            row = SimpleNamespace(
                **dict({"password": "", "card": 0, "group_id": ""}, **kwargs)
            )
            self.users[:] = [u for u in self.users if u.uid != row.uid] + [row]

        self.c.get_users.side_effect = roster
        self.c.set_user.side_effect = write
        self.admin = self.env.ref("base.user_admin")
        self.Employee = self.env["hr.employee"].with_user(self.admin)
        self.Jobs = self.env["tdb.d2000.operation"].with_user(self.admin)
        self.env["tdb.d2000.mapping"].with_user(self.admin).action_sync_users()

    def process(self):
        self.env.ref(
            "hr_attendance_ronald_jack.cron_send"
        ).ir_actions_server_id.with_user(self.admin).run()

    def test_manual_batch_and_enroll(self):
        employees = self.Employee.create([{"name": "Test Đăng"}, {"name": "Test Two"}])
        self.assertFalse(self.Jobs.search([]))
        call_kw(self.Employee, "action_d2000_send", [employees.ids], {})
        self.c.set_user.assert_not_called()
        with self.assertRaises(UserError):
            employees.action_d2000_send()
        self.process()
        self.assertEqual(self.c.set_user.call_count, 2)
        self.assertEqual(self.users[0].privilege, 14)
        self.assertEqual({u.privilege for u in self.users[1:]}, {0})
        self.assertEqual(set(employees.mapped("d2000_code")), {"7", "8"})
        self.assertEqual(self.Jobs.search_count([("state", "=", "done")]), 2)
        emp = employees[0]
        self.assertEqual(emp.d2000_name, "Test Dang")
        with self.assertRaises(UserError):
            emp.action_d2000_send()
        with self.assertRaises(UserError):
            emp.action_d2000_enroll()
        with patch.dict(os.environ, {"D2000_ALLOW_ENROLL": "1"}):
            self.c.enroll_user.return_value = True
            emp.action_d2000_enroll()
            self.assertTrue(emp.d2000_finger)
            with self.assertRaises(UserError):
                emp.action_d2000_enroll()
        self.c.enroll_user.assert_called_once()
        self.c.get_templates.assert_not_called()
        emp.d2000_alias = "Test Renamed"
        emp.action_d2000_rename()
        self.process()
        self.assertEqual(emp.d2000_name, "Test Renamed")
        next(u for u in self.users if u.user_id == emp.d2000_code).card = 42
        emp.d2000_alias = "Protected"
        emp.action_d2000_rename()
        self.process()
        self.assertEqual(self.c.set_user.call_count, 3)
        self.assertEqual(self.Jobs.search([], limit=1).state, "check")

    def test_auto_and_cancellation(self):
        self.env.company.d2000_auto = True
        emp = self.Employee.create({"name": "Test Auto"})
        self.assertEqual(self.Jobs.search([]).employee_id, emp)
        self.Employee.with_context(d2000_from_device=True).create(
            {"name": "From Device"}
        )
        self.assertEqual(self.Jobs.search_count([]), 1)
        self.env.company.d2000_auto = False
        self.process()
        self.assertEqual(self.Jobs.search([]).state, "cancel")
        emp.action_d2000_send()
        self.Jobs.search([("state", "=", "pending")]).action_cancel()
        self.process()
        self.c.set_user.assert_not_called()

    def test_protection(self):
        self.Employee.create({"name": "Old Account"}).action_d2000_send()
        self.process()
        self.c.set_user.assert_not_called()
        self.c.get_mac.return_value = "other"
        emp = self.Employee.create({"name": "Test Protect"})
        emp.action_d2000_send()
        self.process()
        self.c.set_user.assert_not_called()
        self.assertEqual(self.Jobs.search_count([("state", "=", "check")]), 2)
        self.assertFalse(emp.d2000_links)
        with self.assertRaises(UserError):
            emp.with_user(self.env.ref("base.public_user")).action_d2000_send()

    def test_signal_and_views(self):
        self.c.live_capture.return_value = (e for e in [object()])
        self.assertTrue(wait_event(self.Employee.env, 1))
        self.c.reg_event.assert_called_once_with(0)
        self.c.live_capture.return_value = (e for e in [None])
        self.assertFalse(wait_event(self.Employee.env, 0))
        panel = self.env["tdb.d2000.panel"].with_user(self.admin).create({})
        self.assertFalse(panel.auto)
        self.assertTrue(panel.counts)
        form = self.Employee.get_views(
            [(self.env.ref("hr.view_employee_form").id, "form")]
        )
        self.assertIn("d2000_alias", form["models"]["hr.employee"]["fields"])

    def test_uncertain_write_is_not_repeated(self):
        emp = self.Employee.create({"name": "Test Lost Reply"})
        emp.action_d2000_send()
        self.c.disconnect.side_effect = TimeoutError("private error")
        self.process()
        self.assertFalse(emp.d2000_code)
        self.assertEqual(self.Jobs.search([]).state, "check")
        self.assertNotIn("private error", self.Jobs.search([]).note)
        self.c.disconnect.side_effect = None
        self.process()
        emp.action_d2000_send()
        self.process()
        self.c.set_user.assert_called_once()
        self.assertFalse(emp.d2000_links)

    def test_archived_and_historical_id(self):
        emp = self.Employee.create({"name": "Test Archive"})
        emp.action_d2000_send()
        emp.active = False
        self.process()
        self.c.set_user.assert_not_called()
        self.env["tdb.d2000.mapping"].create(
            {"code": "007", "company_id": self.env.company.id}
        )
        other = self.Employee.create({"name": "Test Other"})
        other.action_d2000_send()
        self.process()
        self.assertEqual(other.d2000_code, "8")

    def test_auto_from_roster(self):
        panel = self.env["tdb.d2000.panel"].with_user(self.admin).create({"auto": True})
        panel.action_save()
        link = self.env["tdb.d2000.mapping"].with_user(self.admin).search([])
        action = link.action_review()
        link.env[action["res_model"]].browse(action["res_id"]).action_confirm()
        self.assertFalse(self.Jobs.search([]))
        emp = self.Employee.create({"name": "Test New"})
        self.process()
        self.assertEqual(emp.d2000_code, "7")

    def test_button_views_and_links(self):
        for model, view, fields in [
            ("tdb.d2000.log", "view_log", ["device_name", "employee_id"]),
            ("tdb.d2000.mapping", "view_mapping", ["present", "device_name"]),
            ("tdb.d2000.day", "view_day", ["device_name"]),
            ("hr.employee", "employee_send_list", ["d2000_name", "d2000_code"]),
            ("tdb.d2000.operation", "operations_list", ["note", "state"]),
        ]:
            action = (
                self.env[model]
                .with_user(self.admin)
                .get_views(
                    [(self.env.ref("hr_attendance_ronald_jack." + view).id, "list")]
                )
            )
            self.assertTrue(set(fields).issubset(action["models"][model]["fields"]))
        emp = self.Employee.create({"name": "Old Account"})
        self.env["tdb.d2000.mapping"].search([]).employee_id = emp
        with self.assertRaises(UserError):
            emp.action_d2000_send()
        with self.assertRaises(UserError):
            emp.action_d2000_rename()

    def test_enroll_failure(self):
        emp = self.Employee.create({"name": "Test Finger"})
        emp.action_d2000_send()
        self.process()
        self.c.enroll_user.side_effect = TimeoutError("private error")
        with patch.dict(os.environ, {"D2000_ALLOW_ENROLL": "1"}):
            emp.action_d2000_enroll()
        self.assertFalse(emp.d2000_finger)
        self.assertEqual(self.Jobs.search([], limit=1).state, "check")
