from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import patch
from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase
from .. import purge


class TestPurge(TransactionCase):
    def test_absent_only(self):
        company = self.env.company
        M = self.env["tdb.d2000.mapping"]
        links = {
            code: M.create(dict(code=code, company_id=company.id))
            for code in ["51", "52", "53", "54"]
        }
        emp = self.env["hr.employee"].create(dict(name="Test"))
        links["53"].employee_id = emp
        self.env["tdb.d2000.log"].create(
            dict(
                code="54",
                local="2025-01-01 08:00:00",
                token="54",
                company_id=company.id,
            )
        )

        @contextmanager
        def conn(env):
            yield SimpleNamespace(
                users=1, users_cap=500, read_sizes=lambda: True, get_users=lambda: [SimpleNamespace(user_id="52")]
            )

        with patch.object(purge, "connection", conn):
            wizard = self.env["tdb.d2000.purge"].create({})
            with self.assertRaises(UserError):
                wizard.action_delete()
            wizard.action_preview()
            wizard.confirm = True
            wizard.action_delete()
        self.assertFalse(links["51"].exists())
        self.assertTrue((links["52"] | links["53"] | links["54"]).exists())
