from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.fields import Domain
from odoo.tools import SQL


class DmsDirectory(models.Model):
    _inherit = 'dms.directory'

    restrict_viewers = fields.Boolean(string='Chỉ người được chọn mới xem', copy=False)
    viewer_ids = fields.Many2many(
        'res.users', 'tdb_dms_directory_viewer_rel', 'directory_id', 'user_id',
        string='Người được xem', copy=False, groups='base.group_user',
        domain="[('share', '=', False), ('active', '=', True)]",
    )
    can_manage_viewers = fields.Boolean(compute='_compute_can_manage_viewers')
    can_edit_viewers_inline = fields.Boolean(compute='_compute_can_manage_viewers')

    @api.depends('restrict_viewers', 'leader_ids')
    @api.depends_context('uid', 'company')
    def _compute_can_manage_viewers(self):
        can_edit_form = self.browse().has_access('write')
        for folder in self:
            folder.can_manage_viewers = folder.restrict_viewers and (
                self.env.is_system() or self.env.user in folder.sudo().leader_ids
            )
            folder.can_edit_viewers_inline = folder.can_manage_viewers and can_edit_form

    @api.constrains('viewer_ids', 'leader_ids', 'company_id', 'restrict_viewers')
    def _check_viewer_company(self):
        for folder in self.sudo():
            if folder.restrict_viewers and any(
                user.share or (folder.company_id and folder.company_id not in user.company_ids)
                for user in folder.viewer_ids | folder.leader_ids
            ):
                raise ValidationError(_('Chỉ chọn người dùng nội bộ có quyền vào công ty của thư mục.'))

    @api.model
    def _restricted_subtree_ids(self):
        return SQL("""(
            SELECT child.id FROM dms_directory child
            WHERE EXISTS (
                SELECT 1 FROM dms_directory folder
                WHERE folder.restrict_viewers AND starts_with(child.parent_path, folder.parent_path)
            )
        )""")

    @api.model
    def _viewer_scope(self, field_name='id'):
        """Require approval at every restricted ancestor, including the directory itself."""
        if self.env.is_system():
            return Domain.TRUE
        return Domain(field_name, 'not in', SQL("""(
            SELECT child.id FROM dms_directory child
            WHERE EXISTS (
                SELECT 1 FROM dms_directory folder
                WHERE folder.restrict_viewers AND starts_with(child.parent_path, folder.parent_path)
                  AND (
                      NOT %s OR (folder.company_id IS NOT NULL AND NOT (folder.company_id = ANY(%s)))
                      OR (
                          NOT EXISTS (SELECT 1 FROM dms_directory_leader_rel l
                                      WHERE l.directory_id = folder.id AND l.user_id = %s)
                          AND NOT EXISTS (SELECT 1 FROM tdb_dms_directory_viewer_rel v
                                          WHERE v.directory_id = folder.id AND v.user_id = %s)
                      )
                  )
            )
        )""", self.env.user.has_group('base.group_user'), self.env.companies.ids,
            self.env.uid, self.env.uid))

    @api.model
    def _folder_read_grant(self, field_name):
        """Allow authorized members to read a private subtree and navigate to it."""
        grant = Domain(field_name, 'in', self._restricted_subtree_ids())
        if field_name != 'id':
            return grant
        return grant | Domain('id', 'in', SQL("""(
            SELECT DISTINCT parent.id FROM dms_directory parent
            JOIN dms_directory folder ON starts_with(folder.parent_path, parent.parent_path)
            WHERE folder.restrict_viewers AND (
                EXISTS (SELECT 1 FROM dms_directory_leader_rel l
                        WHERE l.directory_id = folder.id AND l.user_id = %s)
                OR EXISTS (SELECT 1 FROM tdb_dms_directory_viewer_rel v
                           WHERE v.directory_id = folder.id AND v.user_id = %s)
            )
        )""", self.env.uid, self.env.uid))

    @api.model
    def _grant_viewer_read(self, domain, operator, operation, field_name):
        acting = self.sudo(False)
        if operation != 'read' or not acting.env.user.has_group('base.group_user'):
            return domain
        grant = acting._folder_read_grant(field_name) & Domain('is_hidden', '=', False)
        return Domain(domain) | grant if operator == 'in' else Domain(domain) & ~grant

    @api.model
    def _get_permission_domain(self, operator, value, operation):
        return self._grant_viewer_read(
            super()._get_permission_domain(operator, value, operation), operator, operation, 'id',
        )

    @api.model
    def _access_domain(self, operation):
        return super()._access_domain(operation) & self._viewer_scope()

    def _restricted_ancestors(self):
        records = self.sudo()
        ancestor_ids = {
            int(ancestor_id) for path in records.mapped('parent_path') if path
            for ancestor_id in path.strip('/').split('/')
        }
        return records.browse(ancestor_ids).filtered('restrict_viewers')

    def _check_private_move(self, destination, *, moving_directories=False):
        if self.env.is_system():
            return
        parents = destination._restricted_ancestors()
        for source in self:
            original = source.parent_id if moving_directories else source
            if (moving_directories and source.restrict_viewers) or original._restricted_ancestors() != parents:
                raise AccessError(_('Chỉ quản trị viên mới được di chuyển dữ liệu vào hoặc ra khỏi thư mục riêng.'))

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.is_system() and any(
            key in vals or f'default_{key}' in self.env.context
            for vals in vals_list for key in ('restrict_viewers', 'viewer_ids', 'leader_ids')
        ):
            raise AccessError(_('Chỉ quản trị viên mới được cấu hình quyền khi tạo thư mục.'))
        return super().create(vals_list)

    def write(self, vals):
        if not self.env.is_system():
            if {'restrict_viewers', 'leader_ids'} & vals.keys():
                raise AccessError(_('Chỉ quản trị viên mới được cấu hình người phụ trách và chế độ giới hạn.'))
            if 'viewer_ids' in vals:
                self._check_manage_viewers()
                if any(command[0] not in (
                    fields.Command.LINK, fields.Command.UNLINK, fields.Command.CLEAR, fields.Command.SET,
                ) for command in vals['viewer_ids']):
                    raise AccessError(_('Chỉ được chọn hoặc bỏ người xem có sẵn.'))
                other_vals = {key: value for key, value in vals.items() if key != 'viewer_ids'}
                if other_vals:
                    self.write(other_vals)
                return self.sudo().write({'viewer_ids': vals['viewer_ids']})
            if 'parent_id' in vals or vals.get('is_root_directory'):
                self._check_private_move(self.browse(vals.get('parent_id')), moving_directories=True)
        result = super().write(vals)
        if {'restrict_viewers', 'viewer_ids', 'leader_ids', 'parent_id', 'is_root_directory'} & vals.keys():
            self._invalidate_dms_permissions()
        return result

    def check_access_token(self, access_token=False):
        if access_token and not self.sudo(False)._passes_viewer_scope():
            return False
        return super().check_access_token(access_token)

    def _passes_viewer_scope(self):
        return bool(self.sudo().search(Domain('id', '=', self.id) & self._viewer_scope(), limit=1))

    def action_manage_viewers(self):
        self.ensure_one()
        self._check_manage_viewers()
        wizard = self.env['dms.directory.viewers.wizard'].create({
            'directory_id': self.id,
            'viewer_ids': [fields.Command.set(self.sudo().viewer_ids.ids)],
            'original_viewer_ids': self.sudo().viewer_ids.ids,
        })
        return {
            'type': 'ir.actions.act_window', 'name': _('Người được xem'),
            'res_model': wizard._name, 'res_id': wizard.id,
            'view_mode': 'form', 'target': 'new',
        }

    def _check_manage_viewers(self):
        self.check_access('read')
        if any(not folder.can_manage_viewers for folder in self):
            raise AccessError(_('Bạn không có quyền quản lý người xem của thư mục này.'))


class DmsFile(models.Model):
    _inherit = 'dms.file'

    @api.model
    def _get_permission_domain(self, operator, value, operation):
        return self.env['dms.directory']._grant_viewer_read(
            super()._get_permission_domain(operator, value, operation),
            operator, operation, 'directory_id',
        )

    @api.model
    def _access_domain(self, operation):
        return super()._access_domain(operation) & self.env['dms.directory']._viewer_scope('directory_id')

    def write(self, vals):
        if 'directory_id' in vals and not self.env.is_system():
            self.check_access('write')
            self.directory_id._check_private_move(self.env['dms.directory'].browse(vals['directory_id']))
        return super().write(vals)

    def check_access_token(self, access_token=False):
        if access_token:
            directory = self.sudo().directory_id.with_env(self.env).sudo(False)
            if not directory._passes_viewer_scope():
                return False
        return super().check_access_token(access_token)


class DmsDirectoryViewersWizard(models.TransientModel):
    _name = 'dms.directory.viewers.wizard'
    _description = 'Manage directory viewers'

    directory_id = fields.Many2one('dms.directory', required=True, readonly=True)
    viewer_ids = fields.Many2many('res.users', string='Người được xem')
    original_viewer_ids = fields.Json(readonly=True)

    def action_apply(self):
        self.ensure_one()
        self.check_access('write')
        folder = self.directory_id
        folder._check_manage_viewers()
        if not folder.try_lock_for_update(allow_referencing=True):
            raise UserError(_('Thư mục đang được cập nhật. Vui lòng mở lại danh sách người xem.'))
        folder.invalidate_recordset(['leader_ids', 'viewer_ids', 'restrict_viewers', 'can_manage_viewers'])
        folder._check_manage_viewers()
        if set(folder.sudo().viewer_ids.ids) != set(self.original_viewer_ids or []):
            raise UserError(_('Danh sách người xem đã thay đổi. Vui lòng mở lại để cập nhật.'))
        folder.write({'viewer_ids': [fields.Command.set(self.viewer_ids.ids)]})
        return {'type': 'ir.actions.act_window_close'}
