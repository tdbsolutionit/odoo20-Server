# -*- coding: utf-8 -*-
# Copyright 2026 TDB Solution Co., Ltd.
"""
Wizard Bàn giao & Chuyển giao Key (Force Unlock & Key Transfer):
1. Quản trị viên / Trưởng phòng: Cưỡng chế chuyển giao Key (Force Unlock) khi kỹ sư vắng mặt hoặc đổi nhân sự.
2. Kỹ sư đang giữ Key: Tự nguyện bàn giao Key cho kỹ sư khác hoặc nhả Key tự do khi hoàn tất phần việc.
"""
import logging
from markupsafe import Markup
from odoo import models, fields, api, _
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class PlmTransferKeyWizard(models.TransientModel):
    _name = "plm.transfer.key.wizard"
    _description = "Wizard bàn giao và chuyển giao quyền giữ Key tài liệu PLM"

    document_id = fields.Many2one(
        "ir.attachment",
        string="Document",
        required=True,
        readonly=True,
        help="CAD document undergoing Key Holder transfer."
    )
    document_name = fields.Char(
        related="document_id.name",
        string="Document Name",
        readonly=True
    )
    current_key_holder_id = fields.Many2one(
        "res.users",
        string="Current Key Holder",
        readonly=True,
        help="Engineer currently holding exclusive Check-in rights."
    )
    is_admin = fields.Boolean(
        string="Is Administrator",
        compute="_compute_is_admin"
    )
    is_holder = fields.Boolean(
        string="Is Key Holder",
        compute="_compute_is_holder"
    )

    def _compute_is_admin(self):
        for rec in self:
            rec.is_admin = (
                rec.env.user.has_group('plm.group_plm_admin')
                or rec.env.user.has_group('base.group_system')
                or rec.env.is_admin()
            )

    @api.depends('current_key_holder_id')
    @api.depends_context('uid', 'tdb_force_unlock')
    def _compute_is_holder(self):
        for rec in self:
            rec.is_holder = bool(
                rec.current_key_holder_id and rec.current_key_holder_id == self.env.user
                and not rec.env.context.get('tdb_force_unlock')
            )

    transfer_type_holder = fields.Selection(
        selection=[
            ('to_user', 'Chuyển giao cho kỹ sư khác'),
            ('release', 'Mở khóa tài liệu (Trả Key)'),
        ],
        string="Tác vụ thực hiện",
        default='to_user',
        required=True,
    )
    transfer_type_admin = fields.Selection(
        selection=[
            ('to_user', 'Chuyển giao cho kỹ sư khác'),
            ('release', 'Thu hồi Key bắt buộc (Force Unlock)'),
        ],
        string="Tác vụ thực hiện",
        default='to_user',
        required=True,
    )
    transfer_type = fields.Selection(
        selection=[
            ('to_user', 'Chuyển giao cho kỹ sư khác'),
            ('release', 'Mở khóa / Trả Key'),
        ],
        string="Tác vụ thực hiện",
        default='to_user',
    )
    new_key_holder_id = fields.Many2one(
        "res.users",
        string="Kỹ sư nhận Key mới",
        domain="[('share', '=', False)]",
        help="Chọn kỹ sư sẽ tiếp nhận quyền giữ Key."
    )
    reason = fields.Text(
        string="Lý do chuyển giao / Thu hồi",
        required=False,
    )
    release_all_checkouts = fields.Boolean(
        string="Hủy toàn bộ trạng thái Check-out cục bộ",
        default=True,
        help="Tự động hủy các phiên Check-out trước đó để kỹ sư mới có thể Check-out ngay."
    )

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        doc_id = res.get('document_id') or self.env.context.get('default_document_id')
        if doc_id:
            doc = self.env['ir.attachment'].browse(doc_id)
            doc._check_not_previous_revision()
            if doc.engineering_state not in ('draft', False):
                raise UserError(_("Tài liệu '%s' đã ở trạng thái Ban hành (%s). Không thể chuyển giao hoặc mở khóa Key.") % (
                    doc.name or doc.engineering_code, doc.engineering_state
                ))
            is_admin = self.env.user.has_group('plm.group_plm_admin') or self.env.user.has_group('base.group_system') or self.env.is_admin()
            is_holder = (doc.key_holder_id == self.env.user)
            explicit_force = self.env.context.get('tdb_force_unlock', False)
            if (explicit_force and (not is_admin or is_holder or not doc.key_holder_id)) or (not explicit_force and not is_holder):
                raise UserError(_("Bạn không có quyền chuyển giao hoặc mở khóa Key cho tài liệu này."))
            res['current_key_holder_id'] = doc.key_holder_id.id if doc.key_holder_id else False
            res['is_holder'] = is_holder and not explicit_force
        return res

    def action_confirm_transfer(self):
        """Xác nhận chuyển giao quyền giữ Key và ghi nhận nhật ký kiểm toán."""
        self.ensure_one()
        doc = self.document_id
        doc.check_access('read')
        scope = doc._key_scope()
        scope._lock_checkout_documents()
        if scope != doc._key_scope():
            raise UserError(_("Lượt Check-out đã thay đổi. Vui lòng mở lại hộp thoại."))
        doc._check_not_previous_revision()
        if doc.engineering_state not in ('draft', False):
            raise UserError(_("Tài liệu '%s' đã ở trạng thái Ban hành (%s). Không thể chuyển giao hoặc mở khóa Key.") % (
                doc.name or doc.engineering_code, doc.engineering_state
            ))
        is_admin = self.env.user.has_group('plm.group_plm_admin') or self.env.user.has_group('base.group_system') or self.env.is_admin()
        is_holder = (doc.key_holder_id == self.env.user)
        explicit_force = self.env.context.get('tdb_force_unlock', False)

        if (explicit_force and (not is_admin or is_holder or not doc.key_holder_id)) or (not explicit_force and not is_holder):
            raise UserError(_("Bạn không có quyền chuyển giao hoặc mở khóa Key. Chỉ Quản trị viên PLM hoặc người đang giữ Key mới được phép thực hiện."))

        prev_holder = doc.key_holder_id
        if self.current_key_holder_id and self.current_key_holder_id != prev_holder:
            raise UserError(_("Người giữ Key đã thay đổi. Vui lòng mở lại hộp thoại."))
        prev_name = prev_holder.name if prev_holder else _("Chưa có ai")

        force_unlock = explicit_force
        action_type = self.transfer_type_admin if force_unlock else self.transfer_type_holder
        reason = (self.reason or '').strip()
        if action_type != 'to_user' and not reason:
            message = _("Vui lòng nhập lý do khi thực hiện Buộc mở khóa.") if force_unlock else _(
                "Vui lòng nhập lý do khi mở khóa và trả Key về trạng thái tự do."
            )
            raise UserError(message)
        reason_text = reason or _("Không có ghi chú")
        checkouts = scope._plm_checkouts()
        if len(scope) > 1 and any(member.key_holder_id != prev_holder for member in scope):
            raise UserError(_("Người giữ Key trong lượt Assembly đã thay đổi. Vui lòng kiểm tra lại."))
        root = doc.key_transfer_root_id or checkouts.checkout_root_id.with_env(doc.env)

        if action_type == 'to_user':
            if not self.new_key_holder_id:
                raise UserError(_("Vui lòng chọn kỹ sư tiếp nhận Key mới."))
            if prev_holder and prev_holder == self.new_key_holder_id:
                raise UserError(_("Kỹ sư tiếp nhận phải khác với kỹ sư đang giữ Key hiện tại."))

            new_holder = self.new_key_holder_id
            new_name = new_holder.name

            checkouts.with_context(skip_checkin_audit=True).unlink()
            scope.sudo().write({
                'key_holder_id': new_holder.id,
                'key_transfer_root_id': root.id if len(scope) > 1 else False,
                'engineering_writable': False,
            })

            # Ghi nhận nhật ký kiểm toán vào Chatter
            action_name = _("Chuyển giao quyền giữ Key (Force Unlock)") if force_unlock else _("Chuyển giao quyền giữ Key")
            audit_msg = Markup(_(
                "<p>"
                "%s<br/>"
                "Người thực hiện: %s<br/>"
                "Kỹ sư từng giữ Key: %s<br/>"
                "Kỹ sư nhận Key mới: %s<br/>"
                "Lý do: %s<br/>"
                "Trạng thái: Đã chuyển giao Key thành công."
                "</p>"
            )) % (action_name, self.env.user.name, prev_name, new_name, reason_text)

            doc.message_post(body=audit_msg, message_type='notification')
            _logger.warning(
                f">>> [TDB PLM TRANSFER KEY] {self.env.user.name} đã chuyển giao Key tài liệu "
                f"{doc.name} (ID {doc.id}) từ '{prev_name}' sang '{new_name}'"
            )

        else:
            if not doc.key_holder_id:
                raise UserError(_("Tài liệu hiện tại chưa có ai giữ Key. Không cần thực hiện thu hồi/mở khóa."))

            # Thu hồi / Unlock quyền giữ Key (Chuyển sang trạng thái tự do)
            checkouts.with_context(skip_checkin_audit=True).unlink()
            scope.sudo().write({
                'key_holder_id': False,
                'key_transfer_root_id': False,
                'engineering_writable': False,
            })


            action_name = _("Force Unlock") if force_unlock else _("Unlock")
            status_desc = (
                _("Đã buộc mở khóa. Kỹ sư khác có thể Check-out để nhận Key.")
                if force_unlock else
                _("Đã mở khóa. Kỹ sư khác có thể Check-out để nhận Key.")
            )
            audit_msg = Markup(_(
                "<p>"
                "%s<br/>"
                "Người thực hiện: %s<br/>"
                "Kỹ sư từng giữ Key: %s<br/>"
                "Lý do: %s<br/>"
                "Trạng thái: %s"
                "</p>"
            )) % (action_name, self.env.user.name, prev_name, reason_text, status_desc)

            doc.message_post(body=audit_msg, message_type='notification')
            _logger.warning(
                f">>> [TDB PLM RELEASE KEY] {self.env.user.name} đã thực hiện {action_name} cho tài liệu {doc.name} (ID {doc.id})"
            )

        if force_unlock:
            self.env['plm.document.history'].sudo().create({
                'document_id': doc.id,
                'event_type': 'force_unlock',
                'version': _("Force Unlock"),
                'version_number': 0,
                'user_id': self.env.uid,
                'previous_key_holder_id': prev_holder.id,
                'description': _("%(action)s\nNgười giữ Key trước đó: %(holder)s\nLý do: %(reason)s",
                                 action=action_name, holder=prev_name, reason=reason_text),
            })

        # Phát thông báo bus real-time để các máy trạm khác cập nhật tức thời
        scope._notify_plm_document_update()

        return {
            'type': 'ir.actions.client',
            'tag': 'reload',
        }
