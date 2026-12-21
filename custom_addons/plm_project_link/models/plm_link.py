from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.addons.plm_project.models.project_project import FOLDERS
from odoo.tools import SQL

MANAGER_GROUP = 'plm_project.group_plm_project_manager'


def _check_manager(env):
    if not env.user.has_group(MANAGER_GROUP):
        raise UserError(_('Chỉ nhóm Quản lý dự án mới được gỡ.'))


class DmsTag(models.Model):
    _inherit = "dms.tag"

    def _cad_revision_tag_labels(self, revisions, create=False):
        names = {revision: f"Rev {revision}" for revision in revisions}
        if not names:
            return {}
        category = self.env.ref("plm_project_link.category_cad_revisions").sudo()
        tags = self.sudo().with_context(lang="en_US", active_test=False)
        domain = [("category_id", "=", category.id), ("name", "in", list(names.values()))]
        found = {tag.name: tag for tag in tags.search(domain)}
        if create and (set(names.values()) != found.keys() or any(not tag.active for tag in found.values())):
            if not category.try_lock_for_update():
                raise UserError(_("Tag phiên bản đang được cập nhật. Vui lòng thử lại."))
            found = {tag.name: tag for tag in tags.search(domain)}
            tags.browse([tag.id for tag in found.values() if not tag.active]).write({"active": True})
            for tag in tags.create([
                {"name": name, "category_id": category.id}
                for name in sorted(set(names.values()) - found.keys())
            ]):
                found[tag.name] = tag
        return {revision: found[name].name if name in found else name for revision, name in names.items()}

    @api.model
    def _ensure_existing_cad_revision_tags(self):
        rows = self.env["ir.attachment"].sudo()._read_group([
            ("is_plm", "=", True),
            ("res_field", "=", False),
            ("plm_dms_directory_id", "!=", False),
        ], ["engineering_revision"])
        self._cad_revision_tag_labels((revision for revision, in rows), create=True)


class IrAttachment(models.Model):
    _inherit = 'ir.attachment'

    @api.depends('name', 'is_plm', 'engineering_code', 'engineering_revision', 'engineering_state')
    @api.depends_context('cad_assignment_label')
    def _compute_display_name(self):
        super()._compute_display_name()
        if self.env.context.get('cad_assignment_label'):
            for document in self.filtered('is_plm'):
                document.display_name = _('%s · Rev %s · %s') % (
                    document.name or document.engineering_code or '',
                    document.engineering_revision,
                    dict(document._fields['engineering_state'].selection).get(
                        document.engineering_state, document.engineering_state or ''
                    ),
                )

    plm_project_id = fields.Many2one('project.project', string='Dự án', index=True, ondelete='set null')
    plm_folder = fields.Selection(FOLDERS, string='Thư mục dự án')
    plm_dms_directory_id = fields.Many2one(
        'dms.directory', string='Thư mục quyền CAD (DMS)', index=True,
        ondelete='set null', copy=False, groups='base.group_system',
        help='Members of the PLM Project groups can read this CAD revision if they can read this folder.',
    )
    has_cad_folder = fields.Boolean(compute="_compute_has_cad_folder", search="_search_has_cad_folder")

    @api.depends("plm_dms_directory_id")
    def _compute_has_cad_folder(self):
        for document in self:
            document.has_cad_folder = bool(document.sudo().plm_dms_directory_id)

    @api.model
    def _search_has_cad_folder(self, operator, value):
        if operator not in ("in", "not in"):
            return NotImplemented
        return [("id", operator, SQL(
            "(SELECT id FROM ir_attachment WHERE plm_dms_directory_id IS NOT NULL)",
            to_flush=self._fields["plm_dms_directory_id"],
        ))]

    @api.model_create_multi
    def create(self, vals_list):
        documents = super().create(vals_list)
        if self.env.context.get("default_plm_dms_directory_id") or any(
            vals.get("plm_dms_directory_id") for vals in vals_list
        ):
            documents._ensure_cad_revision_tags()
        return documents

    def write(self, vals):
        result = super().write(vals)
        if vals.get("plm_dms_directory_id") or "engineering_revision" in vals:
            self._ensure_cad_revision_tags()
        return result

    def _ensure_cad_revision_tags(self):
        docs = self.sudo().filtered(lambda d: d.is_plm and not d.res_field and d.plm_dms_directory_id)
        self.env["dms.tag"]._cad_revision_tag_labels(set(docs.mapped("engineering_revision")), create=True)

    def action_lock_key(self):
        self.check_access('write')
        return super().action_lock_key()

    def action_plm_unassign(self):
        _check_manager(self.env)
        for doc in self:
            project = doc.plm_project_id
            if not project:
                continue
            name = doc.engineering_code or doc.name
            doc.with_context(check=False).write({'plm_project_id': False, 'plm_folder': False})
            project.message_post(
                body=_('Đã gỡ tài liệu "%s" khỏi dự án.') % name,
                subtype_xmlid='mail.mt_note')
        return True


class ProductProduct(models.Model):
    _inherit = 'product.product'

    plm_project_id = fields.Many2one('project.project', string='Dự án', index=True, ondelete='set null')
    plm_folder = fields.Selection(FOLDERS, string='Thư mục dự án')

    def action_plm_unassign(self):
        _check_manager(self.env)
        for part in self:
            project = part.plm_project_id
            if not project:
                continue
            name = part.engineering_code or part.display_name
            part.with_context(check=False).write({'plm_project_id': False, 'plm_folder': False})
            project.message_post(
                body=_('Đã gỡ part "%s" khỏi dự án.') % name,
                subtype_xmlid='mail.mt_note')
        return True


class ProjectProject(models.Model):
    _inherit = 'project.project'

    plm_doc_info_ids = fields.One2many('ir.attachment', 'plm_project_id', domain=[('plm_folder', '=', 'info')])
    plm_doc_cad_ids = fields.One2many('ir.attachment', 'plm_project_id', domain=[('plm_folder', '=', 'cad')])
    plm_doc_production_ids = fields.One2many('ir.attachment', 'plm_project_id', domain=[('plm_folder', '=', 'production')])
    plm_doc_quality_ids = fields.One2many('ir.attachment', 'plm_project_id', domain=[('plm_folder', '=', 'quality')])
    plm_doc_maintenance_ids = fields.One2many('ir.attachment', 'plm_project_id', domain=[('plm_folder', '=', 'maintenance')])
    plm_part_info_ids = fields.One2many('product.product', 'plm_project_id', domain=[('plm_folder', '=', 'info')])
    plm_part_cad_ids = fields.One2many('product.product', 'plm_project_id', domain=[('plm_folder', '=', 'cad')])
    plm_part_production_ids = fields.One2many('product.product', 'plm_project_id', domain=[('plm_folder', '=', 'production')])
    plm_part_quality_ids = fields.One2many('product.product', 'plm_project_id', domain=[('plm_folder', '=', 'quality')])
    plm_part_maintenance_ids = fields.One2many('product.product', 'plm_project_id', domain=[('plm_folder', '=', 'maintenance')])
