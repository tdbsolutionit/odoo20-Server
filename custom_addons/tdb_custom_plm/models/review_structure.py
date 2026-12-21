"""Prevent editing an approved structure through its child records."""
from contextvars import ContextVar
from typing import NamedTuple

from odoo import _, api, models
from odoo.exceptions import UserError
from odoo.fields import Domain


# Upstream copies BoMs through code that replaces the Odoo context.
# Keep this permission local to the conversion and its database cursor.
class _ReleasedBomConversion(NamedTuple):
    cursor: object
    template_id: int
    created_bom_ids: set[int]


_released_bom_conversion = ContextVar('tdb_released_bom_conversion', default=None)
_DATE_BOM_COPY = object()
_DATE_BOM_FLAGS = object()


def _conversion_scope(env):
    scope = _released_bom_conversion.get()
    return scope if scope and scope.cursor is env.cr else None


class ReviewBom(models.Model):
    _inherit = 'mrp.bom'

    def _tdb_copy_to_draft_revision_for_eco(self, product_template, product):
        self.ensure_one()
        return self.with_context(_tdb_date_bom_copy=_DATE_BOM_COPY).copy({
            'product_tmpl_id': product_template.id,
            'product_id': product.id,
            'source_id': False,
        }).with_env(self.env)

    @api.depends('type', 'bom_line_ids.product_id.engineering_state')
    def _obsolete_compute(self):
        indicator = self._fields['obsolete_presents_computed']
        for bom in self:
            obsolete = bom.type != 'ebom' and any(
                product.engineering_state == 'obsoleted' for product in bom.bom_line_ids.product_id
            )
            # The revision workflow also calls this compute directly.
            with self.env.protecting([indicator], bom):
                bom.obsolete_presents_computed = obsolete
            if not bom.id:
                bom.obsolete_presents = obsolete
            elif not self.env.cr.readonly and bom.obsolete_presents != obsolete:
                # A derived indicator can be refreshed on a protected revision.
                super(ReviewBom, bom.sudo()).write({'obsolete_presents': obsolete})

    def updateWhereUsed(self, prodBrws, defaultUpdate=False):
        return super(ReviewBom, self.with_context(_tdb_date_bom_flags=_DATE_BOM_FLAGS)).updateWhereUsed(
            prodBrws, defaultUpdate=defaultUpdate,
        )

    @api.model
    def _bom_find_domain(self, products, picking_type=None, company_id=False, bom_type=False):
        domain = super()._bom_find_domain(products, picking_type, company_id, bom_type)
        if not bom_type:
            domain = Domain(domain) & Domain('type', '!=', 'ebom')
        return domain

    def _tdb_protected_boms(self):
        scope = _conversion_scope(self.env)
        if scope:
            return self - self.browse(scope.created_bom_ids)
        return self

    @api.model_create_multi
    def create(self, vals_list):
        template_ids = [
            vals.get('product_tmpl_id') or self.env.context.get('default_product_tmpl_id')
            for vals in vals_list
        ]
        scope = _conversion_scope(self.env)
        templates = self.env['product.template'].browse([value for value in template_ids if value])
        copied_lines = {}
        if scope:
            templates -= templates.browse(scope.template_id)
            vals_list = [dict(vals) for vals in vals_list]
            for index, (vals, template_id) in enumerate(zip(vals_list, template_ids)):
                if template_id == scope.template_id and 'bom_line_ids' in vals:
                    # The new parent must be identified before its lines can be written.
                    copied_lines[index] = vals.pop('bom_line_ids')
        templates._tdb_assert_content_editable()
        records = super().create(vals_list)
        if scope:
            scope.created_bom_ids.update(
                record.id for record, template_id in zip(records, template_ids)
                if template_id == scope.template_id and record.product_tmpl_id.id == template_id
            )
        records._tdb_protected_boms().product_tmpl_id._tdb_assert_content_editable()
        for index, lines in copied_lines.items():
            records[index].write({'bom_line_ids': lines})
        records.product_tmpl_id._tdb_notify_live()
        return records

    def write(self, vals):
        if self.env.context.get('_tdb_date_bom_flags') is _DATE_BOM_FLAGS and set(vals) == {'obsolete_presents_recursive'}:
            return super().write(vals)

        templates = self.product_tmpl_id
        protected_boms = self._tdb_protected_boms()
        protected_templates = protected_boms.product_tmpl_id
        if vals.get('product_tmpl_id'):
            target = self.env['product.template'].browse(vals['product_tmpl_id'])
            if protected_boms or templates != target:
                protected_templates |= target
            templates |= target
        protected_templates._tdb_assert_content_editable()
        result = super().write(vals)
        templates._tdb_notify_live()
        return result

    def unlink(self):
        self.product_tmpl_id._tdb_assert_content_editable()
        self.product_tmpl_id._tdb_notify_live()
        return super().unlink()


class ReviewBomLine(models.Model):
    _inherit = 'mrp.bom.line'

    @api.depends('product_id', 'bom_id.type')
    def _compute_child_bom_id(self):
        engineering_lines = self.filtered(lambda line: line.bom_id.type == 'ebom')
        super(ReviewBomLine, self - engineering_lines)._compute_child_bom_id()
        child_boms = self.env['mrp.bom']._bom_find(engineering_lines.product_id, bom_type='ebom')
        for line in engineering_lines:
            line.child_bom_id = child_boms[line.product_id]

    @api.model_create_multi
    def create(self, vals_list):
        boms = self.env['mrp.bom'].browse([
            vals.get('bom_id') or self.env.context.get('default_bom_id')
            for vals in vals_list if vals.get('bom_id') or self.env.context.get('default_bom_id')
        ])
        boms._tdb_protected_boms().product_tmpl_id._tdb_assert_content_editable()
        records = super().create(vals_list)
        records.bom_id._tdb_protected_boms().product_tmpl_id._tdb_assert_content_editable()
        records.bom_id.product_tmpl_id._tdb_notify_live()
        return records

    def write(self, vals):
        boms = self.bom_id
        if vals.get('bom_id'):
            boms |= self.env['mrp.bom'].browse(vals['bom_id'])
        boms._tdb_protected_boms().product_tmpl_id._tdb_assert_content_editable()
        result = super().write(vals)
        boms.product_tmpl_id._tdb_notify_live()
        return result

    def unlink(self):
        self.bom_id._tdb_protected_boms().product_tmpl_id._tdb_assert_content_editable()
        self.bom_id.product_tmpl_id._tdb_notify_live()
        return super().unlink()


class ReviewBomConversion(models.Model):
    _inherit = 'product.product'

    @api.model
    def GetLatestIds(self, vals, forceCADProperties=False):
        if self.env.context.get('_tdb_date_bom_copy') is _DATE_BOM_COPY:
            return []
        return super().GetLatestIds(vals, forceCADProperties=forceCADProperties)

    @api.model
    def _create_normalBom(self, product_id, processed_ids):
        template = self.browse(product_id).product_tmpl_id
        if template.engineering_state != 'released' or not (
            self.env.su or self.env.user.has_group('tdb_custom_plm.group_review_admin')
        ):
            return super()._create_normalBom(product_id, processed_ids)

        # The scheduled job catches errors per product. Roll back an incomplete copy.
        with self.env.cr.savepoint():
            template._tdb_lock()
            template._tdb_check_worker()
            if template.engineering_state != 'released':
                return super()._create_normalBom(product_id, processed_ids)

            scope = _ReleasedBomConversion(self.env.cr, template.id, set())
            token = _released_bom_conversion.set(scope)
            try:
                result = super()._create_normalBom(product_id, processed_ids)
                if scope.created_bom_ids:
                    # A concurrent conversion with an older snapshot must fail its row lock.
                    self.env.cr.execute(
                        'UPDATE product_template SET write_date = write_date WHERE id = %s',
                        [template.id],
                    )
                return result
            finally:
                _released_bom_conversion.reset(token)


class ReviewDateBom(models.Model):
    _inherit = 'plm.temporary_date_compute'

    def scheduler_update_obsolete_bom(self, compute_type):
        boms = self.env['mrp.bom'].search([
            ('obsolete_presents', '=', True),
            ('type', '=', 'normal'),
            '|', ('product_tmpl_id.engineering_code', '=', False),
            ('product_tmpl_id.engineering_state', '=', 'draft'),
        ])
        if boms:
            wizard = self.with_context(active_ids=boms.ids).create({'compute_type': compute_type})
            wizard.action_compute_bom()
            wizard.unlink()

    def _tdb_released_replacements(self, bom):
        if bom.type != 'normal':
            raise UserError(_('Only Manufacturing BoMs can be updated by revision.'))

        replacements = {}
        Product = self.env['product.product']
        for product in bom.bom_line_ids.product_id:
            if product.engineering_state != 'obsoleted' or not product.engineering_code:
                continue
            candidates = Product.search([
                ('engineering_code', '=', product.engineering_code),
                ('company_id', '=', product.company_id.id),
                ('engineering_branch_parent_id', '=', product.engineering_branch_parent_id),
                ('engineering_state', '=', 'released'),
                ('engineering_revision', '>', product.engineering_revision),
            ], order='engineering_revision desc, id')
            attributes = product.product_template_attribute_value_ids.product_attribute_value_id
            replacement = candidates.filtered(
                lambda candidate: candidate.product_template_attribute_value_ids.product_attribute_value_id == attributes
            )[:1]
            if replacement:
                replacements[product.id] = replacement
        return replacements

    def updateObsoleteBom(self, bomIds=(), recursive=False):
        boms = self.env['mrp.bom'].browse(bomIds)
        checked = boms.browse()
        pending = boms
        while pending:
            bom = pending[0]
            checked |= bom
            replacements = self._tdb_released_replacements(bom)
            for line in bom.bom_line_ids:
                replacement = replacements.get(line.product_id.id)
                if replacement:
                    line.product_id = replacement
                    bom.updateWhereUsed(replacement)
            if recursive:
                pending |= bom.bom_line_ids.child_bom_id
            pending -= checked
            bom._obsolete_compute()
        return self._tdb_date_bom_action(boms)

    def copyObsoleteBom(self, bomIds=()):
        new_boms = self.env['mrp.bom'].browse()
        for bom in new_boms.browse(bomIds):
            if not self._tdb_released_replacements(bom):
                continue
            # Core PLM copy normally rebinds each line to the newest revision.
            # Keep its original component until the Released-only update runs.
            copied = bom.with_context(_tdb_date_bom_copy=_DATE_BOM_COPY).copy().with_env(self.env)
            copied.bom_line_ids.filtered('product_id.engineering_code').write({
                'engineering_state': 'draft',
                'source_id': False,
            })
            self.updateObsoleteBom(copied.ids)
            bom.active = False
            new_boms |= copied
        return self._tdb_date_bom_action(new_boms)

    def _tdb_date_bom_action(self, boms):
        return {
            'type': 'ir.actions.act_window',
            'name': _('Product Engineering'),
            'view_mode': 'form' if len(boms) == 1 else 'list,form',
            'res_model': 'mrp.bom',
            'res_id': boms.id if len(boms) == 1 else False,
            'domain': [('id', 'in', boms.ids)],
        }


class ReviewDateBomProduct(models.Model):
    _inherit = 'product.template'

    @api.model
    def updateObsoleteRecursive(self, prodBrws, presentsFlag=True):
        templates = self.with_context(_tdb_date_bom_flags=_DATE_BOM_FLAGS)
        return super(ReviewDateBomProduct, templates).updateObsoleteRecursive(
            prodBrws, presentsFlag=presentsFlag,
        )


class ReviewDocumentRelation(models.Model):
    _inherit = 'ir.attachment.relation'

    @api.model_create_multi
    def create(self, vals_list):
        parents = self.env['ir.attachment'].browse([
            vals.get('parent_id') or self.env.context.get('default_parent_id')
            for vals in vals_list if vals.get('parent_id') or self.env.context.get('default_parent_id')
        ])
        parents._tdb_assert_content_editable()
        records = super().create(vals_list)
        records.parent_id._tdb_assert_content_editable()
        records.parent_id._tdb_notify_live()
        return records

    def write(self, vals):
        parents = self.parent_id
        if vals.get('parent_id'):
            parents |= self.env['ir.attachment'].browse(vals['parent_id'])
        parents._tdb_assert_content_editable()
        result = super().write(vals)
        parents._tdb_notify_live()
        return result

    def unlink(self):
        self.parent_id._tdb_assert_content_editable()
        self.parent_id._tdb_notify_live()
        return super().unlink()
