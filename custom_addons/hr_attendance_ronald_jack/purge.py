from odoo import fields, models
from odoo.exceptions import UserError

from .models import lock
from .terminal import connection, device_lock, require_admin


class Purge(models.TransientModel):
    _name = "tdb.d2000.purge"
    _description = "Xóa mã D2000 không còn trên máy"

    company_id = fields.Many2one(
        "res.company", default=lambda s: s.env.company, readonly=True, required=True
    )
    preview = fields.Text(readonly=True)
    candidates = fields.Text(readonly=True)
    confirm = fields.Boolean(string="Xác nhận xóa các mã đủ điều kiện")

    def _eligible(self):
        self.ensure_one()
        require_admin(self.env)
        if self.company_id != self.env.company:
            raise UserError("Chọn đúng công ty.")
        device_lock(self.env)
        lock(self.env)
        with connection(self.env) as c:
            if not c.read_sizes() or c.users_cap <= 0:
                raise UserError("Không xác minh được bộ nhớ máy. Đã dừng.")
            users = c.get_users()
            if len(users) != c.users or len({str(u.user_id) for u in users}) != len(
                users
            ):
                raise UserError("Danh sách máy chưa đầy đủ. Đã dừng.")
            present = {str(u.user_id).strip() for u in users}
        mappings = self.env["tdb.d2000.mapping"].search(
            [("company_id", "=", self.company_id.id), ("employee_id", "=", False)]
        )
        logs = set(
            self.env["tdb.d2000.log"]
            .search([("company_id", "=", self.company_id.id)])
            .mapped("code")
        )
        days = set(
            self.env["tdb.d2000.day"]
            .search([("company_id", "=", self.company_id.id)])
            .mapped("mapping_id")
            .ids
        )
        jobs = set(
            self.env["tdb.d2000.operation"]
            .search([("company_id", "=", self.company_id.id)])
            .mapped("code")
        )
        return mappings.filtered(
            lambda m: (
                m.code not in present
                and m.code not in logs
                and m.id not in days
                and m.code not in jobs
                and not m.device_uid
            )
        )

    def action_preview(self):
        rows = self._eligible()
        codes = ", ".join(sorted(rows.mapped("code")))
        self.write(
            dict(
                preview=f"{len(rows)} mã đủ điều kiện: {codes}",
                candidates=",".join(sorted(rows.mapped("code"))),
                confirm=False,
            )
        )
        return dict(
            type="ir.actions.act_window",
            res_model=self._name,
            res_id=self.id,
            views=[(False, "form")],
            target="new",
        )

    def action_delete(self):
        self.ensure_one()
        if not self.confirm or self.candidates is False or not self.preview:
            raise UserError("Xem trước và xác nhận trước khi xóa.")
        rows = self._eligible()
        if ",".join(sorted(rows.mapped("code"))) != (self.candidates or ""):
            raise UserError("Danh sách đã thay đổi. Hãy xem trước lại.")
        rows.sudo().unlink()
        return {"type": "ir.actions.client", "tag": "reload"}
