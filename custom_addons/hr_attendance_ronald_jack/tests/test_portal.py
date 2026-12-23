from odoo.exceptions import AccessError
from odoo.tests.common import TransactionCase, new_test_user


class TestPortal(TransactionCase):
    def test_manager_portal(self):
        user = new_test_user(self.env, login="portal_manager", groups="hr_attendance_ronald_jack.group_manager")
        portal = self.env["tdb.d2000.portal"].with_user(user).create({})
        self.assertEqual(portal.open_portal()["res_model"], "tdb.d2000.portal")
        self.assertEqual(portal.company_id, user.company_id)
        self.assertGreaterEqual(portal.users_count, 0)
        basic = new_test_user(self.env, login="portal_basic")
        with self.assertRaises(AccessError):
            self.env["tdb.d2000.portal"].with_user(basic).create({})
