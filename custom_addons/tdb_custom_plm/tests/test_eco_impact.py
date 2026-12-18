from lxml import etree

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import Form, TransactionCase, tagged
from odoo.tools.safe_eval import safe_eval


@tagged('post_install', '-at_install', 'tdb_eco_impact')
class TestEcoImpact(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Product = cls.env['product.product']
        cls.original = Product.create({'name': 'ECO component', 'engineering_code': 'QA-ECO-COMP', 'is_storable': True})
        cls.original.product_tmpl_id._tdb_internal_write({'engineering_state': 'released'})
        cls.replacement = Product.create({
            'name': 'ECO component', 'engineering_code': 'QA-ECO-COMP', 'engineering_revision': 1,
            'is_storable': True,
        })
        cls.replacement.product_tmpl_id._tdb_internal_write({'engineering_state': 'released'})
        cls.eco = cls.original.activity_schedule(
            'activity_validation.mail_activity_change_request', user_id=cls.env.uid)
        cls.eco.action_in_progress()
        cls.eco.action_to_eco()
        cls.eco.tdb_eco_revision_ids.replacement_part_id = cls.replacement

    def _make_bom(self, code):
        product = self.env['product.product'].create({'name': code, 'engineering_code': code})
        return self.env['mrp.bom'].create({
            'type': 'normal', 'product_tmpl_id': product.product_tmpl_id.id, 'product_id': product.id,
            'bom_line_ids': [Command.create({
                'product_id': self.original.id, 'product_qty': 3, 'uom_id': self.original.uom_id.id,
            })],
        })

    def test_revision_editor_shows_fields_for_selected_type(self):
        revision = self.eco.tdb_eco_revision_ids
        self.assertEqual(revision.original_name, self.original.display_name)
        self.assertEqual(revision.replacement_name, self.replacement.display_name)

        arch = etree.fromstring(self.eco.get_view(
            self.env.ref('mail.mail_activity_view_form_popup').id, 'form')['arch'])
        editor, = arch.xpath("//field[@name='tdb_eco_revision_ids']")
        list_fields = editor.xpath('./list/field/@name')
        self.assertIn('original_name', list_fields)
        self.assertIn('replacement_name', list_fields)

        relation_fields = {'original_part_id', 'replacement_part_id',
                           'original_document_id', 'replacement_document_id'}
        self.assertFalse(relation_fields.intersection(list_fields))
        fields = {node.get('name'): node for node in editor.xpath('./form//field')}
        for kind in ('part', 'document'):
            visible_fields = {name for name in relation_fields
                              if not safe_eval(fields[name].get('invisible'), {'kind': kind})}
            self.assertEqual(visible_fields, {f'original_{kind}_id', f'replacement_{kind}_id'})

    def test_first_affected_revision_defaults_to_linked_part(self):
        self.eco.tdb_eco_revision_ids.unlink()
        popup = self.env.ref('mail.mail_activity_view_form_popup')
        editor = Form(self.eco, view=popup)
        with editor.tdb_eco_revision_ids.new() as revision:
            self.assertEqual(revision.kind, 'part')
            self.assertEqual(revision.original_part_id, self.original)
            self.assertFalse(revision.replacement_part_id)
            revision.kind = 'document'
            self.assertFalse(revision.original_part_id)
            revision.kind = 'part'
            revision.original_part_id = self.original

        next_revision = editor.tdb_eco_revision_ids.new()
        self.assertFalse(next_revision.original_part_id)
        self.assertFalse(self.eco.tdb_eco_revision_ids)
        editor.save()
        self.assertEqual(self.eco.tdb_eco_revision_ids.original_part_id, self.original)

    def test_conversion_adds_linked_part_once(self):
        eco = self.replacement.activity_schedule(
            'activity_validation.mail_activity_change_request', user_id=self.env.uid)
        self.assertFalse(eco.tdb_eco_revision_ids)
        eco.action_in_progress()
        action = eco.action_to_eco()
        self.assertEqual((action['res_id'], action['target'], action['path']),
                         (eco.id, 'current', 'plm-change-order'))
        self.assertEqual(eco.action_tdb_open_activity_record()['id'], action['id'])
        line, = eco.tdb_eco_revision_ids
        self.assertEqual(line.kind, 'part')
        self.assertEqual(line.original_part_id, self.replacement)
        self.assertEqual(line.original_revision, 1)
        self.assertFalse(line.replacement_part_id)
        eco.action_to_eco()
        self.assertEqual(eco.tdb_eco_revision_ids, line)
        line.unlink()
        eco.action_to_exception()
        eco.action_to_eco()
        self.assertFalse(eco.tdb_eco_revision_ids)

    def test_conversion_previews_manufacturing_bom_without_applying(self):
        manufacturing = self._make_bom('QA-ECO-INITIAL-MBOM')
        engineering = self._make_bom('QA-ECO-INITIAL-EBOM')
        engineering.type = 'ebom'
        coordinator = self.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'QA ECO coordinator', 'login': 'qa_eco_impact_coordinator',
            'group_ids': [Command.set([
                self.env.ref('base.group_user').id,
                self.env.ref('tdb_custom_plm.group_review_manager').id,
            ])],
        })
        eco = self.original.with_user(coordinator).activity_schedule(
            'activity_validation.mail_activity_change_request', user_id=coordinator.id)
        eco.action_in_progress()
        eco.action_to_eco()

        impact, = eco.tdb_eco_bom_impact_ids
        self.assertEqual(impact.bom_id, manufacturing)
        self.assertFalse(impact.selected)
        self.assertFalse(impact.applied_at)
        self.assertEqual(manufacturing.bom_line_ids.product_id, self.original)
        self.assertIn('Select a replacement revision', impact.summary)
        eco.action_to_eco()
        self.assertEqual(eco.tdb_eco_bom_impact_ids, impact)

    def test_selected_bom_and_operational_impact(self):
        selected, untouched = self._make_bom('QA-ECO-ASSEMBLY-1'), self._make_bom('QA-ECO-ASSEMBLY-2')
        mo = self.env['mrp.production'].create({
            'product_id': self.original.id, 'product_qty': 1, 'uom_id': self.original.uom_id.id,
        })
        irrelevant_mo = self.env['mrp.production'].create({
            'product_id': self.replacement.id, 'product_qty': 1, 'uom_id': self.replacement.uom_id.id,
        })
        partner = self.env['res.partner'].create({'name': 'ECO fixture supplier'})
        purchase = self.env['purchase.order'].create({
            'partner_id': partner.id, 'order_line': [Command.create({
                'product_id': part.id, 'product_qty': 5, 'uom_id': part.uom_id.id, 'price_unit': 1,
            }) for part in (self.original, self.replacement)],
        })
        warehouse = self.env['stock.warehouse'].search([('company_id', '=', self.env.company.id)], limit=1)
        quant = self.env['stock.quant'].create({
            'product_id': self.original.id, 'location_id': warehouse.lot_stock_id.id,
            'quantity': 5, 'reserved_quantity': 2,
        })
        eco_page = self.eco.with_context(tdb_eco_full_page=True)
        orders = eco_page.action_tdb_review_impact_orders()
        purchases = eco_page.action_tdb_review_impact_purchases()
        stock = eco_page.action_tdb_review_impact_stock()
        self.assertEqual([action['target'] for action in (orders, purchases, stock)], ['new'] * 3)
        self.assertIn(mo.id, orders['domain'][0][2])
        self.assertNotIn(irrelevant_mo.id, orders['domain'][0][2])
        self.assertEqual(purchases['domain'][0][2],
                         purchase.order_line.filtered(lambda line: line.product_id == self.original).ids)
        self.assertIn(quant.id, stock['domain'][0][2])
        self.eco.write({
            'tdb_eco_production_decision': 'Keep existing order',
            'tdb_eco_purchase_decision': 'Review with purchasing',
            'tdb_eco_stock_decision': 'Use reserved stock on the original order',
        })
        self.assertEqual(eco_page.action_tdb_refresh_bom_impact()['tag'], 'soft_reload')
        self.assertEqual(self.eco.tdb_eco_bom_impact_ids.bom_id, selected | untouched)
        row = self.eco.tdb_eco_bom_impact_ids.filtered(lambda item: item.bom_id == selected)
        row.selected = True
        self.assertEqual(eco_page.action_tdb_apply_bom_impact()['tag'], 'soft_reload')
        self.eco.action_tdb_apply_bom_impact()
        self.assertEqual(row.applied_bom_id, selected)
        self.assertTrue(row.applied_at)
        self.assertEqual(selected.bom_line_ids.product_id, self.replacement)
        self.assertEqual(selected.bom_line_ids.product_qty, 3)
        self.assertEqual(selected.bom_line_ids.uom_id, self.original.uom_id)
        self.assertEqual(untouched.bom_line_ids.product_id, self.original)
        self.assertEqual(mo.product_id, self.original)
        self.assertEqual(len(purchase.order_line), 2)
        self.assertEqual((quant.quantity, quant.reserved_quantity), (5, 2))
        arch = etree.fromstring(self.eco.get_view(
            self.env.ref('mail.mail_activity_view_form_popup').id, 'form')['arch'])
        self.assertTrue(arch.xpath("//button[@name='action_tdb_apply_bom_impact']"))

    def test_stale_preview_blocks_every_selected_bom(self):
        first = self._make_bom('QA-ECO-STALE-1')
        second = self._make_bom('QA-ECO-STALE-2')
        self.eco.action_tdb_refresh_bom_impact()
        self.eco.tdb_eco_bom_impact_ids.write({'selected': True})
        second.bom_line_ids.product_qty = 7
        with self.assertRaisesRegex(UserError, 'Refresh BoM Impact'):
            self.eco.action_tdb_apply_bom_impact()
        self.assertEqual(first.bom_line_ids.product_id, self.original)
        self.assertFalse(self.eco.tdb_eco_bom_impact_ids.filtered('applied_at'))

    def test_released_bom_creates_one_copy_on_explicit_draft_revision(self):
        original_bom = self._make_bom('QA-ECO-RELEASED-ASM')
        parent = original_bom.product_id
        parent.product_tmpl_id._tdb_internal_write({'engineering_state': 'released'})
        self.eco.action_tdb_refresh_bom_impact()
        impact = self.eco.tdb_eco_bom_impact_ids
        impact.selected = True
        with self.assertRaisesRegex(UserError, 'next Draft revision'):
            self.eco.action_tdb_apply_bom_impact()
        draft_id, _ = parent.NewRevision()
        draft = self.env['product.product'].browse(draft_id)
        self.eco.action_tdb_refresh_bom_impact()
        impact = self.eco.tdb_eco_bom_impact_ids
        impact.selected = True
        self.eco.action_tdb_apply_bom_impact()
        self.eco.action_tdb_apply_bom_impact()
        self.assertEqual(original_bom.bom_line_ids.product_id, self.original)
        self.assertEqual(impact.applied_bom_id.product_id, draft)
        self.assertEqual(impact.applied_bom_id.bom_line_ids.product_id, self.replacement)
        self.assertEqual(impact.applied_bom_id.bom_line_ids.product_qty, 3)
        self.assertEqual(self.env['mrp.bom'].search_count([('product_id', '=', draft.id)]), 1)
