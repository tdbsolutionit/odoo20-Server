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
