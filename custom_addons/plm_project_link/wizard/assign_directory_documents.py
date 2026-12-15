from odoo import _, fields, models
from odoo.exceptions import AccessError, UserError


class DmsDirectory(models.Model):
    _inherit = "dms.directory"

    def _check_cad_assignment_directory(self):
        self.ensure_one()
        if not self.env.user.has_group("base.group_system"):
            raise AccessError(_("Chỉ quản trị viên có quyền gán tài liệu CAD cho thư mục."))
        self.check_access("read")
        if self.is_hidden or self.is_recycle_bin:
            raise UserError(_("Thư mục này không thể nhận tài liệu CAD."))

    def action_assign_cad_documents(self):
        self._check_cad_assignment_directory()
        return {
            "type": "ir.actions.act_window",
            "name": _("Gán tài liệu CAD"),
            "res_model": "plm.assign.directory.documents",
            "views": [(self.env.ref("plm_project_link.view_assign_directory_documents_form").id, "form")],
            "target": "new",
            "context": {"default_directory_id": self.id},
        }

    def get_assigned_cad_documents(self):
        self.ensure_one()
        directory = self.exists()
        if not directory or not directory.has_access("read") or directory.is_hidden or directory.is_recycle_bin:
            return {"documents": []}
        attachments = self.env["ir.attachment"]
        if not attachments.has_access("read"):
            return {"documents": []}
        # The assignment field is restricted to administrators. Resolve the
        # link with sudo, then apply the caller's CAD read rules to each result.
        ids = attachments.sudo().search([
            ("plm_dms_directory_id", "=", directory.id),
            ("is_plm", "=", True),
            ("res_field", "=", False),
        ]).ids
        documents = attachments.search_read(
            [("id", "in", ids)],
            ["name", "engineering_code", "engineering_revision", "engineering_state",
             "key_holder_id", "write_date"],
            order="name, engineering_revision desc",
        )
        state_labels = dict(attachments._fields["engineering_state"]._description_selection(self.env))
        labels = self.env["dms.tag"]._cad_revision_tag_labels({doc["engineering_revision"] for doc in documents})
        for document in documents:
            document["write_date"] = fields.Datetime.to_string(document["write_date"])
            document["revision_tag"] = labels[document["engineering_revision"]]
            document["engineering_state_label"] = state_labels.get(document["engineering_state"], "")
        return {
            "documents": documents,
            "form_view_id": self.env.ref("plm.view_attachment_form_plm_hinerit").id,
        }


class AssignDirectoryDocuments(models.TransientModel):
    _name = "plm.assign.directory.documents"
    _description = "Gán tài liệu CAD cho thư mục DMS"

    directory_id = fields.Many2one("dms.directory", string="Thư mục đích", required=True)
    document_ids = fields.Many2many("ir.attachment", string="Tài liệu CAD", required=True)

    def action_confirm(self):
        self.ensure_one()
        directory = self.directory_id
        directory._check_cad_assignment_directory()
        documents = self.document_ids
        if not documents or any(not doc.is_plm or doc.res_field for doc in documents):
            raise UserError(_("Hãy chọn tài liệu CAD cần gán."))
        documents.check_access("write")
        if len(documents.try_lock_for_update(allow_referencing=True)) != len(documents):
            raise UserError(_("Có tài liệu đang được cập nhật. Vui lòng thử lại."))
        documents.invalidate_recordset(["plm_dms_directory_id"])
        if documents.filtered(lambda doc: doc.plm_dms_directory_id and doc.plm_dms_directory_id != directory):
            raise UserError(_("Một tài liệu được chọn đã thuộc thư mục khác."))
        documents.filtered(lambda doc: not doc.plm_dms_directory_id).write({
            "plm_dms_directory_id": directory.id,
        })
        return {"type": "ir.actions.act_window_close", "infos": {"cad_documents_assigned": True}}
