# -*- coding: utf-8 -*-
# Copyright 2026 TDB Solution Co., Ltd.
import logging
from odoo import models, fields, api, _
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class TdbPlmCheckout(models.Model):
    _inherit = "plm.checkout"

    checkout_root_id = fields.Many2one(
        "ir.attachment", index=True, ondelete="restrict", copy=False,
        help="The Assembly that acquired this check-out. Empty for independent check-outs.",
    )
    can_force_unlock = fields.Boolean(compute="_compute_can_force_unlock")

    @api.depends("documentid.key_holder_id", "documentid.engineering_state")
    @api.depends_context("uid")
    def _compute_can_force_unlock(self):
        for row in self:
            doc = row.documentid
            row.can_force_unlock = bool(doc.key_holder_id and doc.key_holder_id != self.env.user
                                        and doc.engineering_state == "draft")

    # Keep existing reference rows upgradeable. The create workflow enforces
    # exclusive PLM check-out under the attachment row lock.
    _documentid = models.Constraint(
        "unique (documentid, userid)",
        "Tài liệu này đã được bạn Check-out trên máy trạm!"
    )

    def init(self):
        super().init()
        try:
            self.env.cr.execute("""
                ALTER TABLE plm_checkout DROP CONSTRAINT IF EXISTS plm_checkout_documentid;
                ALTER TABLE plm_checkout DROP CONSTRAINT IF EXISTS plm_checkout__documentid;
                ALTER TABLE plm_checkout DROP CONSTRAINT IF EXISTS plm_checkout_documentid_uniq;
                CREATE UNIQUE INDEX IF NOT EXISTS plm_checkout_doc_user_uniq ON plm_checkout (documentid, userid);
            """)
        except Exception as e:
            _logger.info(f"[TDB PLM] Drop old checkout unique constraint: {e}")

    @api.model_create_multi
    def create(self, vals_list):
        documents = self.env["ir.attachment"].browse([vals.get("documentid") for vals in vals_list if vals.get("documentid")])
        managed = documents.filtered("is_plm")
        managed._lock_checkout_documents()
        documents_by_id = {doc.id: doc for doc in managed}
        for vals in vals_list:
            doc = documents_by_id.get(vals.get("documentid"))
            if not doc:
                continue
            if not self.env.su and (vals.get("checkout_root_id") or vals.get("userid") not in (None, False, self.env.uid)):
                raise UserError(_("Không thể tạo Check-out thay người khác hoặc gán lượt Assembly trực tiếp."))
            vals["userid"] = vals.get("userid") or self.env.uid
            doc._check_checkout_candidate(vals["userid"])
            if doc.key_transfer_root_id and doc.key_transfer_root_id.id != vals.get("checkout_root_id"):
                raise UserError(_("Hãy Check-out cụm Assembly để nhận cả lượt được bàn giao."))
            existing = doc._plm_checkouts()
            if existing:
                raise UserError(doc._checkout_conflict(existing[0].userid))
        checkouts = super().create(vals_list)
        for row in checkouts.filtered(lambda co: co.documentid.is_plm):
            row.documentid.sudo().write({"key_holder_id": row.userid.id, "key_transfer_root_id": False})
        return checkouts

    def write(self, vals):
        ownership_fields = {"documentid", "userid", "checkout_root_id"}
        if not self.env.su and ownership_fields.intersection(vals):
            target = self.env["ir.attachment"].browse(vals.get("documentid") or [])
            if (self.sudo().documentid | target.sudo()).filtered("is_plm"):
                raise UserError(_("Hãy dùng thao tác bàn giao Key để thay đổi Check-out."))
        return super().write(vals)

    def _checkout_scope(self):
        roots = self.checkout_root_id
        return self | self.search([("checkout_root_id", "in", roots.ids)]) if roots else self

    def unlink(self):
        managed = self.filtered(lambda co: co.documentid.is_plm)
        if managed:
            if not self.env.su:
                raise UserError(_("Hãy dùng Check-in, Hủy Check-out hoặc Mở khóa để kết thúc lượt Check-out."))
            scope = managed._checkout_scope()
            docs = scope.documentid
            docs._lock_checkout_documents()
            self = self | scope
            docs.write({"key_holder_id": False, "key_transfer_root_id": False, "engineering_writable": False})
        if self.env.su and (self.env.context.get('skip_error_check') or self.env.context.get('skip_checkin_audit')):
            self._adjustRelations(self.documentid.ids, False)
            for checkObj in self:
                if checkObj.documentid:
                    checkObj.documentid.engineering_writable = False
            return super(models.Model, self).unlink()
        return super().unlink()

    def action_force_unlock(self):
        """Phá khóa cưỡng chế / Chuyển giao Key ngay trên danh sách hoặc form bản ghi plm.checkout."""
        self.ensure_one()
        is_admin = self.env.user.has_group('plm.group_plm_admin') or self.env.user.has_group('base.group_system')
        if not is_admin:
            raise UserError(_("Chỉ Quản trị viên PLM hoặc Trưởng phòng mới có quyền thực hiện Phá khóa cưỡng chế."))

        if self.documentid:
            return self.documentid.action_force_unlock()

        self.with_context(skip_checkin_audit=True).unlink()
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _("Phá khóa thành công"),
                'message': _("Đã giải phóng bản ghi check-out."),
                'type': 'success',
                'sticky': False,
            }
        }
