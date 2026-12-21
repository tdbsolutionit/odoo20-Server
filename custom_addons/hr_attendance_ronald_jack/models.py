import os
from datetime import datetime

from odoo import api, fields, models
from odoo.exceptions import UserError

from .logic import OFFSET, prepare, summarize


def today():
    return (fields.Datetime.now() + OFFSET).date().isoformat()


def lock(env):
    if not env.su and not env.user.has_group("base.group_system"):
        raise UserError("Cần quyền quản trị hệ thống.")
    env.cr.execute("SELECT pg_try_advisory_xact_lock(726451801)")
    if not env.cr.fetchone()[0]:
        raise UserError("Đang xử lý D2000. Hãy thử lại sau.")


class Mapping(models.Model):
    _name = "tdb.d2000.mapping"
    _description = "Liên kết mã D2000"
    _rec_name = "code"
    code = fields.Char(required=True, readonly=True)
    company_id = fields.Many2one("res.company", required=True, readonly=True)
    employee_id = fields.Many2one("hr.employee", check_company=True)
    _check_company_auto = True
    _code_unique = models.Constraint("UNIQUE(code)", "Mã đã tồn tại.")
    _employee_unique = models.Constraint(
        "UNIQUE(employee_id)", "Nhân viên đã liên kết với mã khác."
    )

    def write(self, vals):
        lock(self.env)
        if set(vals) - {"employee_id"}:
            raise UserError("Chỉ được sửa liên kết.")
        if self.env["tdb.d2000.day"].search_count(
            [("mapping_id", "in", self.ids), ("attendance_id", "!=", False)]
        ):
            raise UserError("Không đổi mã đã ghi bảng công.")
        return super().write(vals)


class Log(models.Model):
    _name = "tdb.d2000.log"
    _description = "Lượt gốc D2000"
    _order = "local desc,id desc"
    _rec_name = "token"
    token = fields.Char(required=True)
    code = fields.Char(required=True)
    local = fields.Char(string="Giờ Việt Nam", required=True)
    status = fields.Integer()
    punch = fields.Integer()
    company_id = fields.Many2one("res.company", required=True)
    _token_unique = models.Constraint("UNIQUE(token)", "Trùng lượt.")

    @api.model
    def action_sync(self):
        lock(self.env)
        from zk import ZK

        company = self.env.company
        if self.sudo().search_count([("company_id", "!=", company.id)]):
            raise UserError("Hãy chọn công ty đã dùng trong lần tải đầu.")
        host = os.environ.get("D2000_HOST", "").strip()
        mac = os.environ.get("D2000_MAC", "").strip().upper()
        key = os.environ.get("D2000_COMM_KEY", "")
        if not host or not mac or not key.isascii() or not key.isdigit():
            raise UserError(
                "Hãy cấu hình D2000_HOST, D2000_MAC và D2000_COMM_KEY trên máy chủ."
            )
        # Never chain an SDK error into an RPC response or scheduled job log.
        logs = None
        problem = "Không đọc được D2000. Kiểm tra kết nối và cấu hình trên máy chủ."
        try:
            device = ZK(
                host,
                port=4370,
                timeout=15,
                password=int(key),
                ommit_ping=True,
                verbose=False,
            )
            device.helper.test_tcp = lambda: 0
            c = device.connect()
            try:
                if c.get_mac().upper() != mac:
                    problem = "Thiết bị không khớp cấu hình đã đăng ký."
                else:
                    rows = [
                        (str(r.user_id), r.timestamp.isoformat(), r.status, r.punch)
                        for r in c.get_attendance()
                    ]
                    if len(rows) == c.records and rows:
                        logs = list(prepare(rows))
                    else:
                        problem = "Dữ liệu trống hoặc chưa đủ, hãy thử lại."
            finally:
                c.disconnect()
        except Exception:
            logs = None
        if logs is None:
            raise UserError(problem)
        known = set(self.search([]).mapped("token"))
        new = [dict(r, company_id=company.id) for r in logs if r["token"] not in known]
        if new:
            self.sudo().create(new)
        M = self.env["tdb.d2000.mapping"].sudo()
        D = self.env["tdb.d2000.day"].sudo()
        links = {m.code: m for m in M.search([])}
        days = {(d.mapping_id.code, str(d.day)): d for d in D.search([])}
        for vals in summarize(self.search([]).read(["code", "local"]), today()):
            code = vals.pop("code")
            if code not in links:
                links[code] = M.create({"code": code, "company_id": company.id})
            old = days.get((code, vals["day"]))
            if not old:
                D.create(dict(vals, mapping_id=links[code].id))
            elif old.attendance_id:
                if old.total != vals["total"]:
                    old.issue = "Có lượt bổ sung sau duyệt, cần đối chiếu"
            elif old.total != vals["total"] or (old.issue or "") != vals["issue"]:
                old.write(vals)
        return {"type": "ir.actions.client", "tag": "reload"}


class Day(models.Model):
    _name = "tdb.d2000.day"
    _description = "Duyệt công D2000"
    _order = "day desc,id"
    _rec_name = "day"
    mapping_id = fields.Many2one(
        "tdb.d2000.mapping", required=True, ondelete="restrict"
    )
    company_id = fields.Many2one(related="mapping_id.company_id", store=True)
    employee_id = fields.Many2one(related="mapping_id.employee_id")
    day = fields.Date(required=True)
    first = fields.Char(required=True)
    last = fields.Char()
    total = fields.Integer()
    issue = fields.Char()
    attendance_id = fields.Many2one("hr.attendance", ondelete="restrict")
    _day_unique = models.Constraint("UNIQUE(mapping_id,day)", "Trùng ngày.")

    def action_approve(self):
        self.ensure_one()
        lock(self.env)
        self.check_access("read")
        emp = self.employee_id
        if not emp or not emp.active or emp.company_id != self.env.company:
            raise UserError("Kiểm tra nhân viên và công ty trước khi duyệt.")
        if (
            self.issue
            or self.attendance_id
            or not self.last
            or str(self.day) >= today()
        ):
            raise UserError("Ngày chưa đủ điều kiện hoặc đã duyệt.")
        start = datetime.fromisoformat(self.first) - OFFSET
        end = datetime.fromisoformat(self.last) - OFFSET
        A = self.env["hr.attendance"]
        if end <= start or A.sudo().search_count(
            [
                ("employee_id", "=", emp.id),
                ("check_in", "<", end),
                "|",
                ("check_out", "=", False),
                ("check_out", ">", start),
            ]
        ):
            raise UserError("Giờ không hợp lệ hoặc trùng bảng công hiện có.")
        att = A.create({"employee_id": emp.id, "check_in": start, "check_out": end})
        self.sudo().write({"attendance_id": att.id})
        return {"type": "ir.actions.client", "tag": "reload"}
