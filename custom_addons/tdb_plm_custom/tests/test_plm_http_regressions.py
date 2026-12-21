import json
from http.cookies import SimpleCookie
from unittest.mock import patch

from odoo import Command
from odoo.addons.tdb_plm_custom.controllers.plm_upload_controller import MAX_AGE_180_DAYS
from odoo.http.session import get_session_max_inactivity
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
        document.action_web_checkout()
        snapshots[1].action_restore_version()
        self.assertEqual(bytes(document.raw), b"BBB")
        self.assertEqual(snapshots[0].get_raw_data(), b"AAA")
        self.assertEqual(snapshots[3].get_raw_data(), b"DDD")

        self.authenticate(self.outsider.login, self.outsider.login)
        response = self.url_open(f"/plm/history/download/{snapshots[0].id}")
        self.assertEqual(response.status_code, 404)

    def _authenticate_cad_upload(self):
        response = self.url_open(
            "/plm_document_upload/login",
            data={"db": self.env.cr.dbname, "login": self.owner.login, "password": self.owner.login},
            headers={"Connection": "close"},
        )
        self.assertEqual(response.status_code, 200, response.text)

    def _cad_upload(self, document, content):
        response = self.url_open(
            "/plm_document_upload/upload",
            data={"doc_id": str(document.id), "filename": document.name},
            files={"mod_file": (document.name, content)},
            headers={"Connection": "close"},
        )
        self.env.invalidate_all()
        return response

    def test_cad_upload_snapshots_saved_bytes_and_deduplicates_checkin(self):
        document = self.document.env["ir.attachment"].create({
            "name": "DEV-FIRST-UPLOAD.SLDPRT",
            "engineering_code": "DEV-FIRST-UPLOAD",
            "document_type": "3d",
            "is_plm": True,
            "plm_access_id": self.document.plm_access_id.id,
        })
        document.action_web_checkout()
        self._authenticate_cad_upload()

        for content in (b"AAA", b"AAA", b"BBBB"):
            response = self._cad_upload(document, content)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(bytes(document.raw), content)

        snapshots = document.history_ids.sorted("version_number")
        self.assertEqual(snapshots.mapped("version_number"), [1, 2])
        self.assertEqual(snapshots.mapped("file_size"), [3, 4])
        self.assertEqual(snapshots.mapped("user_id"), self.owner)
        self.assertEqual([row.get_raw_data() for row in snapshots], [b"AAA", b"BBBB"])
        document.action_web_checkin()
        self.assertEqual(document.history_ids.sorted("version_number"), snapshots)

    def test_cad_upload_preserves_unsnapshotted_file_and_rolls_back_on_error(self):
        document = self.document
        document.action_web_checkout()
        self._authenticate_cad_upload()

        with patch.object(type(document), "update_component_preview", side_effect=RuntimeError("QA upload failure")):
            response = self._cad_upload(document, b"BBBB")
        self.assertEqual(response.status_code, 500)
        self.assertEqual(bytes(document.raw), b"AAA")
        self.assertFalse(document.history_ids)

        response = self._cad_upload(document, b"BBBB")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(bytes(document.raw), b"BBBB")
        snapshots = document.history_ids.sorted("version_number")
        self.assertEqual([row.get_raw_data() for row in snapshots], [b"AAA", b"BBBB"])

    def test_cad_drawing_upload_and_checkin_preserve_the_model_and_link(self):
        model = self.document
        drawing = model.env["ir.attachment"].create({
            "name": "DEV-DRAWING.SLDDRW",
            "engineering_code": "DEV-DRAWING",
            "document_type": "2d",
            "is_plm": True,
            "plm_access_id": model.plm_access_id.id,
        })
        model.add_child_reference(drawing, link_kind="LyTree")
        drawing.action_web_checkout()
        self._authenticate_cad_upload()

        content = b"QA drawing content"
        response = self._cad_upload(drawing, content)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(bytes(drawing.raw), content)
        snapshot, = drawing.history_ids
        self.assertEqual(snapshot.user_id, self.owner)
        self.assertEqual(snapshot.get_raw_data(), content)
        self.assertTrue(drawing._plm_checkouts())

        payload = json.dumps({"to_check_in": [{"id": drawing.id, "checked": True}]})
        result = self.xmlrpc_object.execute_kw(
            self.env.cr.dbname, self.owner.id, self.owner.login,
            "ir.attachment", "CheckIn2", [[payload]],
        )
        self.env.invalidate_all()
        self.assertEqual(result, [payload])
        self.assertFalse(drawing._plm_checkouts())
        self.assertEqual(drawing.history_ids, snapshot)
        self.assertEqual(model.drawing_relation_ids.child_id, drawing)
        self.assertEqual(bytes(model.raw), b"AAA")
        self.assertFalse(model.history_ids)

    def test_invalid_cad_login_does_not_issue_a_cookie(self):
        url = "/plm_document_upload/login"
        db = self.env.cr.dbname
        attempts = (
            ("G03", 401, {"data": {"db": db, "login": self.owner.login, "password": "bad_password"}}),
            ("unknown_user", 401, {"data": {"db": db, "login": "unknown_plm_user", "password": "bad_password"}}),
            ("missing_password", 400, {"data": {"db": db, "login": self.owner.login}}),
            ("empty_password", 400, {"data": {"db": db, "login": self.owner.login, "password": ""}}),
            ("malformed_json", 400, {"data": '{"login":', "headers": {"Content-Type": "application/json"}}),
            ("malformed_json_with_db", 400, {"params": {"db": db}, "data": '{"login":',
                                             "headers": {"Content-Type": "application/json", "Connection": "close"}}),
            ("unavailable_db", 400, {"data": {"db": "unavailable", "login": self.owner.login,
                                              "password": "bad_password"}}),
        )
        for case, expected_status, arguments in attempts:
            with self.subTest(case=case):
                self._assert_cad_login_failure(url, case, expected_status, **arguments)

    @staticmethod
    def _session_cookie_headers(response):
        return [header for header in response.raw.headers.getlist("Set-Cookie")
                if header.lstrip().startswith("session_id=")]

    def _assert_cad_login_failure(self, url, case, expected_status, **arguments):
        self.opener.cookies.clear()
        tokens = self.env["plm.desktop.token"].sudo()
        token_count = tokens.search_count([])
        response = self.url_open(url, **arguments)
        self.assertEqual(response.status_code, expected_status)
        self.assertEqual(len(self._session_cookie_headers(response)), 0)
        self.assertNotRegex(response.text, r"(?i)Traceback|TypeError:|RuntimeError:|odoo\.exceptions\.")
        self.assertFalse(any(marker in response.text for marker in (
            "bad_password", "unknown_plm_user", self.owner.login, "token storage failure",
        )), "The login error exposed credential or internal details")
        self.assertEqual(tokens.search_count([]), token_count)
        self._logger.info("T-056 %s: HTTP %d, session_id headers=0, new tokens=0", case, response.status_code)

    def test_cad_session_depends_on_token_registration(self):
        url = "/plm_document_upload/login"
        credentials = {
            "db": self.env.cr.dbname,
            "login": self.owner.login,
            "password": self.owner.login,
        }
        token_model = self.env["plm.desktop.token"].sudo()
        with patch.object(type(token_model), "register_session_token", return_value=False):
            self._assert_cad_login_failure(url, "token_denied", 403, data=credentials)

        with patch.object(type(token_model), "register_session_token", side_effect=RuntimeError("token storage failure")):
            self._assert_cad_login_failure(url, "token_failure", 503, data=credentials)

        self.opener.cookies.clear()
        response = self.url_open(url, data=credentials)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.headers.get("X-CSRF-TOKEN"))
        session_headers = self._session_cookie_headers(response)
        self.assertEqual(len(session_headers), 1)
        session_cookie = SimpleCookie(session_headers[0])["session_id"]
        self.assertEqual(session_cookie["max-age"], str(MAX_AGE_180_DAYS))
        self.env.invalidate_all()
        token = token_model.search([("user_id", "=", self.owner.id)])
        self.assertEqual(len(token), 1)
        self.assertTrue(token.session_id == session_cookie.value, "The CAD cookie must match the stored session")
        download = self.url_open("/plm/download", params={"attachment_id": self.document.id})
        self.assertEqual(download.status_code, 200)
        self.assertEqual(download.content, b"AAA")
        self._logger.info("T-056 CAD: HTTP 200, CSRF present, session_id headers=1, Max-Age=%s, "
                          "token matches, authenticated CAD download passes", session_cookie["max-age"])

    def test_web_login_keeps_the_configured_cookie_timeout(self):
        response = self.url_open("/web/session/authenticate", json={
            "jsonrpc": "2.0", "method": "call", "id": 1,
            "params": {"db": self.env.cr.dbname, "login": self.owner.login, "password": self.owner.login},
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json().get("result", {}).get("uid"), self.owner.id)
        cookies = self._session_cookie_headers(response)
        self.assertTrue(cookies)
        expected = str(get_session_max_inactivity(self.env))
        self.assertTrue(all(SimpleCookie(header)["session_id"]["max-age"] == expected for header in cookies))
        self.assertFalse(self.env["plm.desktop.token"].sudo().search_count([("user_id", "=", self.owner.id)]))
        self._logger.info("T-056 Web: HTTP 200, configured Max-Age=%s, new CAD tokens=0", expected)
