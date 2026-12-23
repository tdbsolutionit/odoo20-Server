from datetime import datetime, time

from odoo import api, fields, models
from odoo.exceptions import UserError

from .terminal import device_lock, require_admin
from .models import lock


class Cleanup(models.TransientModel):
    _name = "tdb.d2000.cleanup"
    _description = "Dọn dữ liệu D2000 trong Odoo"

    company_id = fields.Many2one(
        "res.company", default=lambda s: s.env.company, readonly=True, required=True
    )
    cutoff = fields.Date(
        string="Giữ dữ liệu từ ngày", required=True, default=fields.Date.context_today
    )
    preview = fields.Char(readonly=True, string="Xem trước")
    checked_cutoff = fields.Date(readonly=True)
    confirm = fields.Boolean(string="Tôi xác nhận xóa dữ liệu cũ chưa duyệt")

    def _guard(self):
        self.ensure_one()
        require_admin(self.env)
        if (
            self.company_id != self.env.company
            or not self.cutoff
            or self.cutoff > fields.Date.context_today(self)
        ):
            raise UserError("Chọn đúng công ty và ngày không ở tương lai.")
        device_lock(self.env)
        lock(self.env)

    def _targets(self):
        company = self.company_id.id
        days = self.env["tdb.d2000.day"].search(
            [("company_id", "=", company), ("day", "<", self.cutoff)]
        )
        protected = days.filtered("attendance_id")
        removable = days - protected
        protected_keys = {(d.mapping_id.code, str(d.day)) for d in protected}
        logs = self.env["tdb.d2000.log"].search(
            [
                ("company_id", "=", company),
                ("local", "<", datetime.combine(self.cutoff, time.min).isoformat(" ")),
            ]
        )
        logs = logs.filtered(
            lambda r: (r.code, (r.local or "")[:10]) not in protected_keys
        )
        return removable, logs, protected

    def action_preview(self):
        self._guard()
        days, logs, protected = self._targets()
        self.write(
            dict(
                preview=f"{len(logs)} lượt gốc, {len(days)} ngày chưa ghi công. Giữ {len(protected)} ngày đã ghi công và lượt tương ứng.",
                checked_cutoff=self.cutoff,
                confirm=False,
            )
        )
        return self._show()

    def _show(self):
        return dict(
            type="ir.actions.act_window",
            res_model=self._name,
            res_id=self.id,
            views=[(False, "form")],
            target="new",
        )

    def action_delete(self):
        self._guard()
        if not self.confirm or self.checked_cutoff != self.cutoff:
            raise UserError("Xem trước và xác nhận đúng mốc ngày trước khi xóa.")
        days, logs, protected = self._targets()
        days.sudo().unlink()
        logs.sudo().unlink()
        company = self.company_id
        if not company.d2000_ignore_before or company.d2000_ignore_before < self.cutoff:
            company.write({"d2000_ignore_before": self.cutoff})
        return {"type": "ir.actions.client", "tag": "reload"}


class Company(models.Model):
    _inherit = "res.company"

    d2000_ignore_before = fields.Date(
        string="Bỏ qua lượt trước ngày", groups="base.group_system", copy=False
    )
