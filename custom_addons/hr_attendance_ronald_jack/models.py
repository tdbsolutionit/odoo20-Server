import unicodedata
from datetime import datetime

from odoo import api, fields, models
from odoo.exceptions import UserError

from .logic import OFFSET, prepare, summarize
from .terminal import connection, device_lock, roster, require_operator


def normalized(name):
    text = unicodedata.normalize("NFKD", (name or "").casefold().replace("đ", "d"))
    return "".join(ch for ch in text if ch.isalnum())


def today():
    return (fields.Datetime.now() + OFFSET).date().isoformat()


def lock(env, operator=False):
    if operator:
        require_operator(env)
    elif not env.su and not env.user.has_group("base.group_system"):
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

    device_name = fields.Char(readonly=True, string="Tên trên máy")
    present = fields.Boolean(readonly=True, string="Có trên máy")
    state = fields.Selection(
        [("linked", "Đã liên kết"), ("pending", "Chưa liên kết")],
        compute="_compute_state",
        string="Trạng thái",
    )

    @api.depends("employee_id")
    def _compute_state(self):
        for row in self:
            row.state = "linked" if row.employee_id else "pending"

    def action_sync_users(self):
        company = self.env.company
        names = self.env["tdb.d2000.log"]._read_device(users_only=True)
        current = {m.code: m for m in self.search([])}
        for code, name in names.items():
            link = current.get(code)
            vals = {"device_name": name, "present": True}
            if not link:
                self.sudo().create(dict(vals, code=code, company_id=company.id))
            elif not link.present or (link.device_name or "") != name:
                super(Mapping, link.sudo()).write(vals)
        for code, link in current.items():
            if link.present and code not in names:
                super(Mapping, link.sudo()).write({"present": False})
        return {"type": "ir.actions.client", "tag": "reload"}

    def _check_candidates(self):
        lock(self.env)
        self.check_access("write")
        if not self or any(
            m.company_id != self.env.company or m.employee_id or not m.present
            for m in self
        ):
            raise UserError(
                "Chỉ chọn mã chưa liên kết, còn trên máy và thuộc công ty hiện tại."
            )

    def action_review(self):
        self._check_candidates()
        wizard = self.env["tdb.d2000.review"].create(
            {
                "line_ids": [
                    fields.Command.create(
                        {
                            "mapping_id": m.id,
                            "snapshot": m.device_name,
                            "name": m.device_name,
                        }
                    )
                    for m in self
                ]
            }
        )
        return {
            "type": "ir.actions.act_window",
            "name": "Xác nhận hồ sơ nhân viên",
            "res_model": wizard._name,
            "res_id": wizard.id,
            "view_mode": "form",
            "target": "new",
        }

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

    device_name = fields.Char(compute="_compute_link", string="Tên trên máy")
    employee_id = fields.Many2one(
        "hr.employee", compute="_compute_link", string="Nhân viên Odoo"
    )
    linked = fields.Boolean(compute="_compute_link", string="Đã liên kết")

    @api.depends("code", "company_id")
    def _compute_link(self):
        entries = self.env["tdb.d2000.mapping"].search(
            [("code", "in", self.mapped("code"))]
        )
        lookup = {(m.company_id.id, m.code): m for m in entries}
        for row in self:
            link = lookup.get((row.company_id.id, row.code))
            row.device_name = link.device_name if link else False
            row.employee_id = link.employee_id if link else False
            row.linked = bool(row.employee_id)

    def _read_device(self, users_only=False):
        device_lock(self.env)
        lock(self.env, operator=True)
        with connection(self.env) as c:
            if users_only:
                return {
                    str(u.user_id).strip(): (u.name or "").strip() for u in roster(c)
                }
            rows = [
                (str(r.user_id), r.timestamp.isoformat(), r.status, r.punch)
                for r in c.get_attendance()
            ]
            if len(rows) != c.records:
                raise UserError("Dữ liệu chưa đủ, hãy thử lại.")
            return list(prepare(rows))

    def action_sync(self):
        logs = self._read_device()
        company = self.env.company
        self.env["tdb.d2000.operation"]._heartbeat()
        known = set(self.search([]).mapped("token"))
        cutoff = company.sudo().d2000_ignore_before
        logs = [r for r in logs if not cutoff or r["local"][:10] >= str(cutoff)]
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
        D.search([("company_id", "=", company.id), ("day", "=", today()),
                  ("employee_id", "!=", False)])._update_today_attendance()
        return {"type": "ir.actions.client", "tag": "reload"}

    @api.model
    def _cron_live_sync(self):
        import os
        from odoo.exceptions import UserError
        if not all(os.getenv(k) for k in ("D2000_HOST", "D2000_MAC", "D2000_COMM_KEY")):
            return
        companies = self.env["tdb.d2000.mapping"].sudo().search([]).company_id
        if len(companies) != 1:
            return
        company = companies
        try:
            with self.env.cr.savepoint():
                self.with_company(company).action_sync()
                company.sudo().write({"d2000_sync_error": False})
        except UserError:
            company.sudo().write({"d2000_sync_error": "Không đọc được D2000. Kiểm tra mạng và cấu hình kết nối."})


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
    device_name = fields.Char(related="mapping_id.device_name", string="Tên trên máy")
    day = fields.Date(required=True)
    first = fields.Char(required=True)
    last = fields.Char()
    total = fields.Integer()
    span_hours = fields.Float(string="Giờ giữa lượt đầu và cuối", compute="_compute_span_hours",
                              store=True, digits=(12, 2))
    issue = fields.Char()
    attendance_id = fields.Many2one("hr.attendance", ondelete="restrict")
    live_attendance_id = fields.Many2one("hr.attendance", ondelete="restrict", readonly=True)
    live_start = fields.Datetime(readonly=True)
    live_end = fields.Datetime(readonly=True)
    _day_unique = models.Constraint("UNIQUE(mapping_id,day)", "Trùng ngày.")

    @api.depends("first", "last")
    def _compute_span_hours(self):
        for day in self:
            day.span_hours = 0
            if day.first and day.last:
                delta = datetime.fromisoformat(day.last) - datetime.fromisoformat(day.first)
                day.span_hours = max(0, delta.total_seconds() / 3600)

    def _update_today_attendance(self):
        """Maintain only our own current-day records; leave manual edits untouched."""
        A = self.env["hr.attendance"].sudo()
        for day in self:
            if not day.employee_id or not day.employee_id.active or day.attendance_id:
                continue
            start = datetime.fromisoformat(day.first) - OFFSET
            end = datetime.fromisoformat(day.last) - OFFSET if day.last else False
            if end and end <= start:
                continue
            att = day.live_attendance_id
            if att and (att.employee_id != day.employee_id or att.check_in != day.live_start
                        or (att.check_out or False) != (day.live_end or False)):
                continue
            domain = [("employee_id", "=", day.employee_id.id), ("check_in", "<", end or datetime.max),
                      "|", ("check_out", "=", False), ("check_out", ">", start)]
            if att:
                domain.append(("id", "!=", att.id))
            if A.search_count(domain):
                continue
            if att:
                if att.check_in != start or (att.check_out or False) != end:
                    att.write({"check_in": start, "check_out": end})
            else:
                att = A.create({"employee_id": day.employee_id.id, "check_in": start, "check_out": end})
            day.sudo().write({"live_attendance_id": att.id, "live_start": start, "live_end": end})

    def action_approve(self):
        self.ensure_one()
        lock(self.env, operator=True)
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
        live = self.live_attendance_id
        if live:
            if (live.employee_id != emp or live.check_in != self.live_start
                or (live.check_out or False) != (self.live_end or False)
                or live.check_in != start or live.check_out != end):
                raise UserError("Bảng công tự động đã thay đổi. Hãy đối chiếu trước khi duyệt.")
            self.sudo().write({"attendance_id": live.id})
            return {"type": "ir.actions.client", "tag": "reload"}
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


class Review(models.TransientModel):
    _name = "tdb.d2000.review"
    _description = "Xem lại danh sách tạo nhân viên"

    line_ids = fields.One2many("tdb.d2000.review.line", "review_id", string="Nhân viên")

    def action_confirm(self):
        self.ensure_one()
        self.check_access("write")
        lines = self.line_ids
        links = lines.mapping_id
        links._check_candidates()
        if len(links) != len(lines):
            raise UserError("Mã máy bị trùng. Mở lại danh sách.")
        Employee = self.env["hr.employee"]
        names = {
            normalized(e.name)
            for e in Employee.sudo()
            .with_context(active_test=False)
            .search([("company_id", "=", self.env.company.id)])
        }
        pending = []
        for line in lines:
            if line.snapshot != line.mapping_id.device_name:
                raise UserError("Tên trên máy đã đổi. Hãy xem lại danh sách.")
            name = " ".join((line.name or "").split())
            key = normalized(name)
            if (
                not key
                or name.isdigit()
                or key == normalized("NN-" + line.mapping_id.code)
            ):
                raise UserError(f"Nhập họ tên thật cho mã {line.mapping_id.code}.")
            if key in names:
                raise UserError(
                    f"Tên ở mã {line.mapping_id.code} bị trùng. Kiểm tra cả hồ sơ lưu trữ hoặc liên kết nhân viên có sẵn."
                )
            names.add(key)
            pending.append({"name": name, "company_id": self.env.company.id})
        employees = Employee.with_context(d2000_from_device=True).create(pending)
        for line, emp in zip(lines, employees):
            line.mapping_id.employee_id = emp
        return {"type": "ir.actions.client", "tag": "reload"}


class ReviewLine(models.TransientModel):
    _name = "tdb.d2000.review.line"
    _description = "Tên nhân viên cần xác nhận"

    review_id = fields.Many2one("tdb.d2000.review", required=True, ondelete="cascade")
    mapping_id = fields.Many2one(
        "tdb.d2000.mapping", required=True, readonly=True, string="Mã trên máy"
    )
    snapshot = fields.Char(readonly=True, string="Tên trên máy")
    name = fields.Char(string="Họ tên trên Odoo")
