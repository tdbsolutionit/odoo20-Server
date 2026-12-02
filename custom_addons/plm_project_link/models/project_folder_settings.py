from odoo import fields, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    plm_project_directory_id = fields.Many2one(
        'dms.directory', string='Thư mục đích của menu Dự án', ondelete='set null',
        check_company=True,
    )


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    plm_project_directory_id = fields.Many2one(
        related='company_id.plm_project_directory_id', readonly=False,
        domain="[('parent_id', '=', False), ('is_hidden', '=', False), "
               "('company_id', 'in', [False, company_id])]",
    )
