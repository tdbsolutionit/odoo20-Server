from datetime import date, datetime

from odoo import api, fields, models
from odoo.exceptions import UserError

from .terminal import require_operator

PREFIX = "hr_attendance_ronald_jack."


class Portal(models.TransientModel):
    _name = "tdb.d2000.portal"
    _description = "Trang làm việc chấm công D2000"

    company_id = fields.Many2one("res.company", default=lambda self: self.env.company, readonly=True)
    users_count = fields.Integer(compute="_metrics", string="Mã trên máy")
    linked_count = fields.Integer(compute="_metrics", string="Đã liên kết")
    pending_count = fields.Integer(compute="_metrics", string="Ngày chờ duyệt")
    last_sync = fields.Datetime(compute="_metrics", string="Lần tải gần nhất")

    @api.depends("company_id")
    def _metrics(self):
        require_operator(self.env)
        for row in self:
            company = self.env.company
            domain = [("company_id", "=", company.id)]
            M = self.env["tdb.d2000.mapping"]
            row.users_count = M.search_count(domain + [("present", "=", True)])
            row.linked_count = M.search_count(domain + [("employee_id", "!=", False), ("present", "=", True)])
            row.pending_count = self.env["tdb.d2000.day"].search_count(
                domain + [("attendance_id", "=", False), ("employee_id", "!=", False), ("issue", "=", False)]
            )
            row.last_sync = company.sudo().d2000_last

    @api.model
    def open_portal(self):
        require_operator(self.env)
        row = self.create({})
        return dict(type="ir.actions.act_window", res_model=self._name,
                    res_id=row.id, views=[(self.env.ref(PREFIX + "portal_form").id, "form")],
                    target="current", name="Trung tâm chấm công")

    def refresh_logs(self):
        require_operator(self.env)
        return self.env["tdb.d2000.log"].action_sync()

    def refresh_users(self):
        require_operator(self.env)
        return self.env["tdb.d2000.mapping"].action_sync_users()

    @api.model
    def web_data(self):
        require_operator(self.env)
        company = self.env.company
        mappings = self.env["tdb.d2000.mapping"].search_read(
            [("company_id", "=", company.id)],
            ["code", "device_name", "employee_id", "present"],
            order="code",
        )
        days = self.env["tdb.d2000.day"].search_count([
            ("company_id", "=", company.id), ("attendance_id", "=", False),
            ("employee_id", "!=", False), ("issue", "=", False),
        ])
        return dict(company=company.name, mappings=mappings, pending=days,
                    admin=self.env.user.has_group("base.group_system"),
                    manager=self.env.user.has_group("hr_attendance_ronald_jack.group_manager"),
                    last=str(company.sudo().d2000_last or ""),
                    sync_error=company.sudo().d2000_sync_error or "")

    @api.model
    def web_report(self, start, end):
        require_operator(self.env)
        if not (self.env.user.has_group("hr_attendance_ronald_jack.group_manager")
                or self.env.user.has_group("base.group_system")):
            raise UserError("Cần quyền Quản lý D2000.")
        try:
            a, b = date.fromisoformat(start), date.fromisoformat(end)
        except (TypeError, ValueError):
            raise UserError("Ngày không hợp lệ.")
        if b < a or (b - a).days > 92:
            raise UserError("Chọn khoảng ngày tối đa 93 ngày.")
        rows = self.env["tdb.d2000.day"].search_read(
            [("company_id", "=", self.env.company.id), ("employee_id", "!=", False),
             ("day", ">=", start), ("day", "<=", end)],
            ["day", "employee_id", "first", "last", "total", "issue", "attendance_id"],
            limit=5001, order="day desc,id",
        )
        if len(rows) > 5000:
            raise UserError("Quá nhiều dòng. Hãy thu hẹp khoảng ngày.")
        for row in rows:
            row["span"] = max(0, (datetime.fromisoformat(row["last"]) -
                datetime.fromisoformat(row["first"])).total_seconds() / 3600) if row["last"] else 0
        return rows

    @api.model
    def web_sync(self, section):
        require_operator(self.env)
        if section == "users":
            self.env["tdb.d2000.mapping"].action_sync_users()
        elif section == "logs":
            self.env["tdb.d2000.log"].action_sync()
        else:
            raise UserError("Mục không hợp lệ.")
        return True

    @api.model
    def web_section(self, section):
        require_operator(self.env)
        company = self.env.company.id
        if section == "logs":
            return self.env["tdb.d2000.log"].search_read(
                [("company_id", "=", company)],
                ["code", "device_name", "local", "status", "punch"], limit=200
            )
        if section == "days":
            return self.env["tdb.d2000.day"].search_read(
                [("company_id", "=", company)],
                ["day", "device_name", "employee_id", "first", "last", "total", "issue", "attendance_id"],
                limit=200,
            )
        raise UserError("Mục không hợp lệ.")
