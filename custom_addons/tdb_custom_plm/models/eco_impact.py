import hashlib
import json

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError


_RECORD_IMPACT = object()


class EcoImpactActivity(models.Model):
    _inherit = 'mail.activity'

    tdb_eco_bom_impact_ids = fields.One2many('tdb.plm.eco.bom.impact', 'eco_id', copy=False)
    tdb_eco_production_decision = fields.Text(string='Manufacturing Decision', copy=False)
    tdb_eco_purchase_decision = fields.Text(string='Purchasing Decision', copy=False)
    tdb_eco_stock_decision = fields.Text(string='Inventory Decision', copy=False)

    def _tdb_open_impact_order(self):
        self.ensure_one()
        self.check_access('write')
        self._tdb_check_manage_plm()
        self.lock_for_update(allow_referencing=True)
        if not self.tdb_is_eco_order or not self.active or self.plm_state != 'eco':
            raise UserError(_('Open a Change Order before editing its impact review.'))

    def write(self, vals):
        decisions = {
            'tdb_eco_production_decision': 'mrp.group_mrp_user',
            'tdb_eco_purchase_decision': 'purchase.group_purchase_user',
            'tdb_eco_stock_decision': 'stock.group_stock_user',
        }
        for field in decisions.keys() & vals.keys():
            for order in self:
                order.check_access('write')
                order.lock_for_update(allow_referencing=True)
                if not order.tdb_is_eco_order or not order.active or order.plm_state != 'eco':
                    raise UserError(_('Decisions can only be recorded on an open Change Order.'))
                if not (order._tdb_plm_action_access()[0] or self.env.user.has_group(decisions[field])):
                    raise AccessError(_('Only the ECO coordinator or the responsible team can record this decision.'))
        return super().write(vals)

    def unlink(self):
        if self.tdb_eco_bom_impact_ids.filtered('applied_at'):
            raise UserError(_('A Change Order with applied BoM changes must be kept for traceability.'))
        return super().unlink()

    def _tdb_impact_parts(self):
        self.ensure_one()
        self.check_access('read')
        if not self.tdb_is_eco_order:
            raise UserError(_('Open a Change Order to review its impact.'))
        parts = self.tdb_eco_revision_ids.filtered(lambda line: line.kind == 'part').original_part_id
        parts.check_access('read')
        return parts

    def action_tdb_refresh_bom_impact(self):
        self._tdb_open_impact_order()
        self._tdb_refresh_bom_impact()
        return self._tdb_refresh_change_order_view()

    def _tdb_refresh_change_order_view(self):
        if self.env.context.get('tdb_eco_full_page'):
            return {'type': 'ir.actions.client', 'tag': 'soft_reload'}
        return self._tdb_open_change_order()

    def _tdb_refresh_bom_impact(self):
        original = self._tdb_impact_parts()
        if not original:
            raise UserError(_('Add an affected Part revision before reviewing BoM impact.'))
        Bom = self.env['mrp.bom']
        lines = self.env['mrp.bom.line'].search([
            ('product_id', 'in', original.ids),
            ('bom_id.active', '=', True),
            ('bom_id.type', '=', 'normal'),
        ])
        pending = self.tdb_eco_bom_impact_ids.filtered(lambda item: not item.applied_at)
        pending.with_context(_tdb_record_impact=_RECORD_IMPACT).unlink()
        applied = self.tdb_eco_bom_impact_ids.filtered('applied_at')
        boms = Bom.search([('id', 'in', (lines.bom_id - applied.bom_id).ids)])
        impact_model = self.env['tdb.plm.eco.bom.impact'].with_context(_tdb_record_impact=_RECORD_IMPACT)
        if boms:
            impact_model.create([self._tdb_bom_preview(bom) for bom in boms])

    def _tdb_bom_preview(self, bom):
        parts = self.tdb_eco_revision_ids.filtered(lambda line: line.kind == 'part')
        by_product = {line.original_part_id.id: line.replacement_part_id for line in parts}
        lines = bom.bom_line_ids.sorted('id')
        proposed = []
        for line in lines.filtered(lambda record: record.product_id.id in by_product):
            replacement = by_product[line.product_id.id]
            proposed.append(_('%(old)s (Rev %(old_revision)s) → %(new)s · %(quantity)s %(unit)s',
                              old=line.product_id.display_name, old_revision=line.product_id.engineering_revision,
                              new=('%s (Rev %s)' % (replacement.display_name, replacement.engineering_revision)
                                   if replacement else _('Select a replacement revision')),
                              quantity=line.product_qty, unit=line.uom_id.display_name))
        snapshot = [
            str(bom.write_date), bom.product_tmpl_id.engineering_state, bom.active, bom.type,
            [[line.id, str(line.write_date), line.product_id.id, line.product_qty, line.uom_id.id,
              by_product[line.product_id.id].id if line.product_id.id in by_product else None] for line in lines],
            [[operation.id, str(operation.write_date)] for operation in bom.operation_ids.sorted('id')],
            [[byproduct.id, str(byproduct.write_date)] for byproduct in bom.byproduct_ids.sorted('id')],
        ]
        return {
            'eco_id': self.id, 'bom_id': bom.id, 'summary': '\n'.join(proposed),
            'signature': hashlib.sha256(json.dumps(snapshot).encode()).hexdigest(),
        }

    def action_tdb_apply_bom_impact(self):
        self._tdb_open_impact_order()
        pending = self.tdb_eco_bom_impact_ids.filtered(lambda item: item.selected and not item.applied_at)
        if not pending:
            return self._tdb_refresh_change_order_view()
        super()._tdb_check_eco_ready()
        pending.bom_id.check_access('write')
        pending.bom_id.product_tmpl_id.lock_for_update(allow_referencing=True)
        pending.bom_id.lock_for_update(allow_referencing=True)
        pending.bom_id.bom_line_ids.lock_for_update(allow_referencing=True)
        pending.bom_id.operation_ids.lock_for_update(allow_referencing=True)
        pending.bom_id.byproduct_ids.lock_for_update(allow_referencing=True)
        parts = self.tdb_eco_revision_ids.filtered(lambda line: line.kind == 'part')
        parts._check_revision_pair()
        replacements = {line.original_part_id: line.replacement_part_id for line in parts}
        parts.replacement_part_id.product_tmpl_id.lock_for_update(allow_referencing=True)
        with self.env.cr.savepoint():
            for item in pending.sorted(lambda item: item.bom_id.id):
                if not item.bom_id or self._tdb_bom_preview(item.bom_id)['signature'] != item.signature:
                    raise UserError(_('A selected BoM or replacement changed. Refresh BoM Impact and review it again.'))
                item._tdb_apply_replacements(replacements)
        return self._tdb_refresh_change_order_view()

    def _tdb_check_eco_ready(self):
        super()._tdb_check_eco_ready()
        for order in self.filtered(lambda item: item.active and item.tdb_is_eco_order and item.plm_state != 'cancel'):
            if order.tdb_eco_bom_impact_ids.filtered(lambda item: item.selected and not item.applied_at):
                raise UserError(_('Apply or clear the selected BoMs before completing the ECO.'))

    def action_tdb_review_impact_orders(self):
        parts = self._tdb_impact_parts()
        orders = self.env['mrp.production'].search([
            ('state', 'not in', ['done', 'cancel']),
            '|', ('product_id', 'in', parts.ids),
            ('move_raw_ids', 'any', [('product_id', 'in', parts.ids), ('state', '!=', 'cancel')]),
        ])
        return self._tdb_impact_records_action(_('Affected Manufacturing Orders'), orders)

    def action_tdb_review_impact_purchases(self):
        parts = self._tdb_impact_parts()
        lines = self.env['purchase.order.line'].search([
            ('product_id', 'in', parts.ids), ('state', 'in', ['draft', 'sent', 'to approve', 'purchase']),
        ]).filtered(lambda line: (line.uom_id or line.product_id.uom_id).compare(
            line.product_qty, line.qty_received) > 0)
        action = self._tdb_impact_records_action(_('Affected Purchase Lines'), lines)
        action['views'] = [(self.env.ref('tdb_custom_plm.eco_impact_purchase_list').id, 'list'), (False, 'form')]
        return action

    def action_tdb_review_impact_stock(self):
        parts = self._tdb_impact_parts()
        quants = self.env['stock.quant'].search([
            ('product_id', 'in', parts.ids), ('location_id.usage', '=', 'internal'),
            '|', ('quantity', '!=', 0), ('reserved_quantity', '!=', 0),
        ])
        action = self._tdb_impact_records_action(_('Affected Inventory'), quants)
        action['views'] = [(self.env.ref('tdb_custom_plm.eco_impact_quant_list').id, 'list'), (False, 'form')]
        return action

    def _tdb_impact_records_action(self, name, records):
        return {
            'type': 'ir.actions.act_window', 'name': name, 'res_model': records._name,
            'view_mode': 'list,form', 'domain': [('id', 'in', records.ids)],
            'target': 'new' if self.env.context.get('tdb_eco_full_page') else 'current',
            'context': {'create': False, 'edit': False, 'delete': False},
        }


class EcoImpactRevision(models.Model):
    _inherit = 'tdb.plm.eco.revision'

    def _check_editable_eco(self, orders):
        super()._check_editable_eco(orders)
        if orders.tdb_eco_bom_impact_ids.filtered('applied_at'):
            raise UserError(_('The affected revisions are fixed once the ECO has applied a BoM change.'))


class EcoBomImpact(models.Model):
    _name = 'tdb.plm.eco.bom.impact'
    _description = 'ECO Manufacturing BoM Impact'
    _order = 'id'

    eco_id = fields.Many2one('mail.activity', required=True, ondelete='cascade', index=True)
    bom_id = fields.Many2one('mrp.bom', string='Affected BoM', readonly=True, ondelete='set null')
    summary = fields.Text(string='Proposed Component Changes', readonly=True)
    signature = fields.Char(required=True, readonly=True)
    selected = fields.Boolean(string='Apply')
    applied_bom_id = fields.Many2one('mrp.bom', string='Resulting BoM', readonly=True, ondelete='set null')
    applied_at = fields.Datetime(readonly=True)
    applied_by = fields.Many2one('res.users', readonly=True)

    _unique_bom = models.Constraint('UNIQUE(eco_id, bom_id)', 'This BoM is already on the ECO impact review.')

    @api.model_create_multi
    def create(self, vals_list):
        if self.env.context.get('_tdb_record_impact') is not _RECORD_IMPACT:
            raise AccessError(_('Use Refresh BoM Impact to create the preview.'))
        return super().create(vals_list)

    def write(self, vals):
        if self.env.context.get('_tdb_record_impact') is not _RECORD_IMPACT:
            if set(vals) - {'selected'} or self.filtered('applied_at'):
                raise AccessError(_('Only unapplied BoM selections can be edited.'))
            for order in self.eco_id:
                order._tdb_open_impact_order()
        return super().write(vals)

    def unlink(self):
        if self.env.context.get('_tdb_record_impact') is not _RECORD_IMPACT or self.filtered('applied_at'):
            raise AccessError(_('BoM impact history is managed by the Change Order.'))
        return super().unlink()

    def _tdb_apply_replacements(self, replacements):
        self.ensure_one()
        source = self.bom_id
        affected = source.bom_line_ids.filtered(lambda line: line.product_id in replacements)
        if not affected:
            raise UserError(_('The selected BoM no longer uses an affected Part.'))
        for line in affected:
            replacement = replacements[line.product_id]
            if not replacement or replacement.engineering_state != 'released':
                raise UserError(_('Release the replacement for %s before applying the ECO.', line.product_id.display_name))
            if replacement.product_template_attribute_value_ids.product_attribute_value_id != (
                    line.product_id.product_template_attribute_value_ids.product_attribute_value_id):
                raise UserError(_('The replacement for %s must match its variant.', line.product_id.display_name))
            if not line.uom_id._has_common_reference(replacement.uom_id):
                raise UserError(_('The replacement for %s uses an incompatible unit.', line.product_id.display_name))
        template = source.product_tmpl_id
        target = source
        if template.engineering_code and template.engineering_state != 'draft':
            if template.engineering_state not in ('released', 'undermodify'):
                raise UserError(_('Finish the existing review before revising BoM %s.', source.display_name))
            target = self._tdb_copy_released_bom(source)

        for line in target.bom_line_ids.filtered(lambda record: record.product_id in replacements):
            line.write({'product_id': replacements[line.product_id].id,
                        'product_qty': line.product_qty, 'uom_id': line.uom_id.id})
        self.with_context(_tdb_record_impact=_RECORD_IMPACT).write({
            'applied_bom_id': target.id, 'applied_at': fields.Datetime.now(), 'applied_by': self.env.uid,
        })

    def _tdb_copy_released_bom(self, source):
        previous = source.product_tmpl_id
        successors = previous.search([
            ('engineering_code', '=', previous.engineering_code), ('company_id', '=', previous.company_id.id),
            ('engineering_branch_parent_id', '=', previous.engineering_branch_parent_id),
            ('engineering_revision', '=', previous.engineering_revision + 1), ('engineering_state', '=', 'draft'),
        ])
        if len(successors) != 1:
            raise UserError(_('Create the next Draft revision of %s using the PLM revision action, then apply the ECO.',
                              previous.display_name))
        successors._tdb_lock()
        if successors.engineering_state != 'draft':
            raise UserError(_('The destination revision is no longer Draft.'))
        if (source.bom_line_ids.bom_product_template_attribute_value_ids
                or source.operation_ids.bom_product_template_attribute_value_ids
                or source.byproduct_ids.bom_product_template_attribute_value_ids):
            raise UserError(_('Revise this variant-specific BoM using the PLM revision action, then select its Draft BoM.'))
        product = self.env['product.product']
        if source.product_id:
            attributes = source.product_id.product_template_attribute_value_ids.product_attribute_value_id
            product = successors.product_variant_ids.filtered(
                lambda variant: variant.product_template_attribute_value_ids.product_attribute_value_id == attributes)
            if len(product) != 1:
                raise UserError(_('The Draft revision has no unique matching variant.'))
        existing = self.env['mrp.bom'].search_count([
            ('product_tmpl_id', '=', successors.id), ('type', '=', 'normal'),
            ('product_id', 'in', [False, *product.ids]),
        ])
        if existing:
            raise UserError(_('The Draft revision already has a Manufacturing BoM. Select that Draft BoM in the ECO.'))
        return source._tdb_copy_to_draft_revision_for_eco(successors, product)
