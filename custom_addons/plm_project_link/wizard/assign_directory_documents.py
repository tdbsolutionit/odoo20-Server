from odoo import _, api, fields, models, Command
from odoo.exceptions import AccessError, UserError


class DmsDirectory(models.Model):
    _inherit = "dms.directory"

    can_assign_cad_documents = fields.Boolean(compute="_compute_can_assign_cad_documents")
    plm_engineering_part_ids = fields.Many2many(
        "product.product", "plm_dms_directory_engineering_part_rel", "directory_id", "part_id",
        string="Linh kiện kỹ thuật", groups="base.group_system", copy=False,
    )

    @api.depends_context("uid", "company")
    @api.depends("is_hidden", "is_recycle_bin", "permission_create")
    def _compute_can_assign_cad_documents(self):
        for directory in self:
            directory.can_assign_cad_documents = directory.has_cad_assignment_access()

    def has_cad_assignment_access(self):
        self.ensure_one()
        return bool(
            self.exists() and self.env.user.has_group("base.group_user")
            and self.has_access("read") and not self.is_hidden and not self.is_recycle_bin
            and self._can_upload_to_directory()
            and self._can_create_file_here()
        )

    def _check_cad_assignment_directory(self):
        self.ensure_one()
        if not self.has_cad_assignment_access():
            raise AccessError(_("Bạn không có quyền gán tài liệu CAD hoặc linh kiện vào thư mục này."))

    def action_assign_cad_documents(self):
        self._check_cad_assignment_directory()
        return {
            "type": "ir.actions.act_window",
            "name": _("Assign CAD Documents / Parts"),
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
        parts = self.env["product.product"]
        assigned_parts = []
        if parts.has_access("read"):
            assigned_parts = parts.search_read(
                [("id", "in", directory.sudo().plm_engineering_part_ids.ids)],
                ["name", "engineering_code", "engineering_revision", "engineering_state", "write_date"],
                order="name, engineering_revision desc",
            )
        part_state_labels = dict(parts._fields["engineering_state"]._description_selection(self.env))
        for part in assigned_parts:
            part["write_date"] = fields.Datetime.to_string(part["write_date"])
            part["engineering_state_label"] = part_state_labels.get(part["engineering_state"], "")
        result = {
            "documents": [],
            "parts": assigned_parts,
            "part_form_view_id": self.env.ref("product.product_normal_form_view").id,
            "can_unassign": directory.has_cad_assignment_access(),
        }
        attachments = self.env["ir.attachment"]
        if not attachments.has_access("read"):
            return result
        if assigned_parts:
            part_ids = {part["id"] for part in assigned_parts}
            models_3d = attachments.search([
                ("linkedcomponents", "in", list(part_ids)),
                ("is_plm", "=", True),
                ("document_type", "=", "3d"),
                ("preview", "!=", False),
            ], order="write_date desc, id desc")
            previews = {}
            # Pick the most recent readable model linked to this exact part record.
            for model_3d in models_3d:
                for part_id in part_ids.intersection(model_3d.linkedcomponents.ids):
                    previews.setdefault(part_id, model_3d.id)
            for part in assigned_parts:
                part["preview_document_id"] = previews.get(part["id"], False)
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
        result.update(documents=documents, form_view_id=self.env.ref("plm.view_attachment_form_plm_hinerit").id)
        return result

    def unassign_cad_entries(self, document_ids, part_ids):
        """Remove links to this folder while keeping the underlying PLM records."""
        self._check_cad_assignment_directory()
        documents = self.env["ir.attachment"].browse(document_ids).exists()
        parts = self.env["product.product"].browse(part_ids).exists()
        for records in (documents, parts):
            if records:
                records.check_access("read")
                records.check_access("write")

        if documents:
            if len(documents.try_lock_for_update(allow_referencing=True)) != len(documents):
                raise UserError(_("A CAD document is being updated. Try again."))
            documents = documents.sudo()
            documents.invalidate_recordset(["plm_dms_directory_id"])
            documents.filtered(lambda document: (
                document.is_plm and not document.res_field and document.plm_dms_directory_id == self
            )).write({"plm_dms_directory_id": False})
        if parts:
            directory = self.sudo()
            linked_parts = directory.plm_engineering_part_ids & parts.sudo()
            if linked_parts:
                directory.write({"plm_engineering_part_ids": [Command.unlink(part.id) for part in linked_parts]})
        return True


class AssignDirectoryDocuments(models.TransientModel):
    _name = "plm.assign.directory.documents"
    _description = "Gán tài liệu CAD và linh kiện cho thư mục DMS"

    directory_id = fields.Many2one("dms.directory", string="Destination Folder", required=True)
    document_ids = fields.Many2many("ir.attachment", string="CAD Documents")
    part_ids = fields.Many2many("product.product", string="Engineering Parts")

    def action_confirm(self):
        self.ensure_one()
        directory = self.directory_id
        directory._check_cad_assignment_directory()
        documents = self.document_ids
        parts = self.part_ids
        if not documents and not parts:
            raise UserError(_("Hãy chọn tài liệu CAD hoặc linh kiện cần gán."))
        if parts:
            parts.check_access("read")
            parts.check_access("write")
            if any(not part.engineering_code for part in parts):
                raise UserError(_("Hãy chọn linh kiện có mã kỹ thuật."))
        if documents:
            self._assign_documents(documents, directory)
        if parts:
            directory.sudo().write({"plm_engineering_part_ids": [Command.link(part.id) for part in parts]})
        return {"type": "ir.actions.act_window_close", "infos": {"cad_documents_assigned": True}}

    def _assign_documents(self, documents, directory):
        documents.check_access("read")
        documents.check_access("write")
        if any(not doc.is_plm or doc.res_field for doc in documents):
            raise UserError(_("Hãy chọn tài liệu CAD cần gán."))
        if len(documents.try_lock_for_update(allow_referencing=True)) != len(documents):
            raise UserError(_("Có tài liệu đang được cập nhật. Vui lòng thử lại."))
        # Only the folder link is administrator-restricted. The caller's
        # document and destination permissions have both been checked.
        documents = documents.sudo()
        documents.invalidate_recordset(["plm_dms_directory_id"])
        if documents.filtered(lambda doc: doc.plm_dms_directory_id and doc.plm_dms_directory_id != directory):
            raise UserError(_("Một tài liệu được chọn đã thuộc thư mục khác."))
        documents.filtered(lambda doc: not doc.plm_dms_directory_id).write({
            "plm_dms_directory_id": directory.id,
        })
