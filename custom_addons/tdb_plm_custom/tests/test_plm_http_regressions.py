from unittest.mock import patch

from odoo import Command
from odoo.tests import HttpCase, tagged


@tagged("post_install", "-at_install")
class TestPlmHttpRegressions(HttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        fixture_group = cls.env["res.groups"].create({"name": "PLM snapshot fixture access"})
        integration_groups = cls.env.ref("base.group_user") | cls.env.ref("plm.group_plm_integration_user")
        cls.owner = cls._create_user("plm_snapshot_owner", integration_groups | fixture_group)
        cls.outsider = cls._create_user("plm_snapshot_outsider", integration_groups)
        access_node = cls.env["plm.access"].create({
            "name": "PLM snapshot fixture",
            "parent_id": cls.env.company.plm_access_id.id,
            "read_group_ids": [Command.set(fixture_group.ids)],
        })
        cls.document = cls.env["ir.attachment"].with_user(cls.owner).create({
            "name": "DEV-SNAPSHOT.SLDPRT",
            "engineering_code": "DEV-SNAPSHOT",
            "document_type": "3d",
            "is_plm": True,
            "plm_access_id": access_node.id,
            "raw": b"AAA",
        })

    @classmethod
    def _create_user(cls, login, groups):
        return cls.env["res.users"].with_context(no_reset_password=True).create({
            "name": login,
            "login": login,
            "password": login,
            "group_ids": [Command.set(groups.ids)],
        })

    def test_history_uses_the_requested_snapshot_without_a_cad_token(self):
        document = self.document
        self.assertFalse(document.history_count)
        self.assertFalse(document.history_ids)
        contents = (b"AAA", b"BBB", b"CCC", b"DDD")
        for content in contents:
            document.action_web_checkout()
            if bytes(document.raw) != content:
                document.write({"raw": content})
            document.action_web_checkin()
        snapshots = document.history_ids.sorted("version_number")
        self.assertEqual(snapshots.mapped("version_number"), [1, 2, 3, 4])
        self.assertFalse(self.env["plm.desktop.token"].sudo().search_count([
            ("user_id", "=", self.owner.id),
        ]))

        self.authenticate(self.owner.login, self.owner.login)
        for snapshot, content in zip(snapshots, contents):
            response = self.url_open(f"/plm/history/download/{snapshot.id}")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.content, content)
        snapshots[1].action_restore_version()
        self.assertEqual(bytes(document.raw), b"BBB")
        self.assertEqual(snapshots[0].get_raw_data(), b"AAA")
        self.assertEqual(snapshots[3].get_raw_data(), b"DDD")

        self.authenticate(self.outsider.login, self.outsider.login)
        response = self.url_open(f"/plm/history/download/{snapshots[0].id}")
        self.assertEqual(response.status_code, 404)

    def test_invalid_cad_login_does_not_issue_a_cookie(self):
        url = "/plm_document_upload/login"
        db = self.env.cr.dbname
        attempts = (
            (400, {"data": {"db": db, "login": self.owner.login}}),
            (400, {"data": {"db": db, "login": self.owner.login, "password": ""}}),
            (400, {"data": '{"login":', "headers": {"Content-Type": "application/json"}}),
            (400, {"data": {"db": "unavailable", "login": self.owner.login, "password": self.owner.login}}),
            (401, {"data": {"db": db, "login": "unknown_plm_user", "password": "bad_password"}}),
            (401, {"data": {"db": db, "login": self.owner.login, "password": "bad_password"}}),
        )
        for expected_status, arguments in attempts:
            with self.subTest(expected_status=expected_status):
                response = self.url_open(url, **arguments)
                self.assertEqual(response.status_code, expected_status)
                self.assertNotIn("session_id=", response.headers.get("Set-Cookie", ""))
                self.assertNotIn("Traceback", response.text)
                self.assertNotIn("bad_password", response.text)

    def test_cad_session_depends_on_token_registration(self):
        url = "/plm_document_upload/login"
        credentials = {
            "db": self.env.cr.dbname,
            "login": self.owner.login,
            "password": self.owner.login,
        }
        token_model = self.env["plm.desktop.token"].sudo()
        with patch.object(type(token_model), "register_session_token", return_value=False):
            response = self.url_open(url, data=credentials)
        self.assertEqual(response.status_code, 403)
        self.assertNotIn("session_id=", response.headers.get("Set-Cookie", ""))

        with patch.object(type(token_model), "register_session_token", side_effect=RuntimeError("token storage failure")):
            response = self.url_open(url, data=credentials)
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("session_id=", response.headers.get("Set-Cookie", ""))
        self.assertNotIn("token storage failure", response.text)

        response = self.url_open(url, data=credentials)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.headers.get("X-CSRF-TOKEN"))
        session_id = response.cookies.get("session_id")
        self.assertTrue(session_id)
        self.env.invalidate_all()
        token = token_model.search([("user_id", "=", self.owner.id)])
        self.assertEqual(token.session_id, session_id)
