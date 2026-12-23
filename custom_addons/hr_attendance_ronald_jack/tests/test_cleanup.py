from odoo.exceptions import AccessError, UserError
from odoo.tests.common import TransactionCase, new_test_user


class TestCleanup(TransactionCase):
    def test_cleanup_preserves_approved_and_company(self):
        company = self.env.company
        M = self.env["tdb.d2000.mapping"]
        D = self.env["tdb.d2000.day"]
        L = self.env["tdb.d2000.log"]
        for code in ["41", "42"]:
            link = M.create(dict(code=code, company_id=company.id))
            D.create(
                dict(
                    mapping_id=link.id,
                    day="2024-01-01",
                    first="2024-01-01 08:00:00",
                    total=1,
                )
            )
            L.create(
                dict(
                    code=code,
                    local="2024-01-01 08:00:00",
                    token=code,
                    company_id=company.id,
                )
            )
        emp = self.env["hr.employee"].create(dict(name="Test approved"))
        day = D.search([("mapping_id.code", "=", "41")])
        day.mapping_id.employee_id = emp
        att = self.env["hr.attendance"].create(
            dict(
                employee_id=emp.id,
                check_in="2024-01-01 01:00:00",
                check_out="2024-01-01 09:00:00",
            )
        )
        day.attendance_id = att
        w = self.env["tdb.d2000.cleanup"].create(dict(cutoff="2024-02-01"))
        with self.assertRaises(UserError):
            w.action_delete()
        w.action_preview()
        w.confirm = True
        w.action_delete()
        self.assertTrue(day.exists())
        self.assertTrue(att.exists())
        self.assertEqual(L.search_count([]), 1)
        self.assertEqual(D.search_count([]), 1)
        self.assertEqual(str(company.d2000_ignore_before), "2024-02-01")
        self.assertEqual(M.search_count([]), 2)

    def test_non_admin_denied(self):
        user = new_test_user(
            self.env,
            login="cleanup_manager",
            groups="hr_attendance_ronald_jack.group_manager",
        )
        with self.assertRaises(AccessError):
            self.env["tdb.d2000.cleanup"].with_user(user).create({})
