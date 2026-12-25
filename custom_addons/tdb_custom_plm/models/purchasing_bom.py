from collections import defaultdict

from odoo import _, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_round


class ManufacturingBom(models.Model):
    _inherit = "mrp.bom"

    def action_purchasing_bom(self):
        self.ensure_one()
        self.check_access("read")
        product = self.product_id or self.product_tmpl_id.product_variant_ids
        return {
            "type": "ir.actions.act_window",
            "name": _("Purchasing BoM"),
            "res_model": "tdb.purchasing.bom",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_bom_id": self.id,
                "default_product_id": product.id if len(product) == 1 else False,
                "default_quantity": self.product_qty,
            },
        }


class PurchasingBom(models.TransientModel):
    _name = "tdb.purchasing.bom"
    _description = "Purchasing BoM"

    bom_id = fields.Many2one("mrp.bom", required=True, readonly=True)
    template_id = fields.Many2one(related="bom_id.product_tmpl_id")
    product_id = fields.Many2one("product.product", required=True)
    quantity = fields.Float(required=True, digits="Product Unit")
    uom_id = fields.Many2one(related="bom_id.uom_id")

    def _requirements(self):
        totals = defaultdict(float)
        issues = {}
        sources = {}

        def expand(bom, variant, batches, path):
            if bom.id in path:
                raise UserError(_("Circular BoM reference at %s.", variant.display_name))
            for line in bom.bom_line_ids:
                if line._skip_bom_line(variant):
                    continue
                part = line.product_id
                qty = line.uom_id._compute_quantity(
                    line.product_qty * batches, part.uom_id, round=False,
                )
                if not qty:
                    continue
                if part not in sources:
                    routes = part.route_ids | part.categ_id.total_route_ids
                    actions = set(routes.rule_ids.filtered(
                        lambda rule: not rule.company_id or rule.company_id == self.env.company
                    ).mapped("action"))
                    child = self.env["mrp.bom"]
                    if {"buy", "manufacture"} <= actions:
                        issues[part] = _("Choose Buy or Manufacture")
                    elif "buy" not in actions:
                        child = child._bom_find(part, company_id=self.env.company.id)[part]
                        if child and not child.bom_line_ids:
                            child = self.env["mrp.bom"]
                            issues[part] = _("Missing manufacturing BoM")
                        elif not child and "manufacture" in actions:
                            issues[part] = _("Missing manufacturing BoM")
                        elif not child and not part.purchase_ok:
                            issues[part] = _("Confirm sourcing")
                    sources[part] = child
                child = sources[part]
                if child:
                    output = part.uom_id._compute_quantity(qty, child.uom_id, round=False)
                    expand(child, part, output / child.product_qty, path | {bom.id})
                else:
                    totals[part] += qty

        expand(self.bom_id, self.product_id, self.quantity / self.bom_id.product_qty, set())
        return totals, issues

    def _line_values(self, part, qty, issue):
        offer_info = part._select_seller(quantity=qty, uom_id=part.uom_id)
        seller = offer_info.get("supplierinfo")
        if not seller:
            offers = part._get_filtered_sellers(quantity=None)
            seller = offers.sorted(lambda offer: (
                offer.sequence, offer.uom_id._compute_quantity(offer.min_qty, part.uom_id, round=False),
            ))[:1]
        unit = seller.uom_id or part.uom_id
        purchase_qty = part.uom_id._compute_quantity(qty, unit, round=False)
        if not part.purchase_ok and not issue:
            issue = _("Confirm sourcing")
        if seller:
            purchase_qty = max(purchase_qty, seller.min_qty)
            # Count whole vendor packs for components stocked in individual units.
            if part.uom_id == self.env.ref("uom.product_uom_unit") and unit.factor > 1:
                purchase_qty = float_round(purchase_qty, precision_digits=0, rounding_method="UP")
        return {
            "report_id": self.id,
            "product_id": part.id,
            "required_qty": qty,
            "purchase_uom_id": unit.id,
            "purchase_qty": purchase_qty if seller and not issue else 0,
            "supplier_id": seller.partner_id.id,
            "supplier_code": seller.product_code,
            "minimum_qty": seller.min_qty,
            "lead_days": seller.delay,
            "review": issue or (False if seller else _("Missing supplier")),
        }

    def action_view(self):
        self.ensure_one()
        self.check_access("read")
        bom = self.bom_id
        bom.check_access("read")
        if bom.type != "normal" or not bom.active or self.quantity <= 0:
            raise UserError(_("Select an active Manufacturing BoM and a positive quantity."))
        if self.product_id not in (bom.product_id or bom.product_tmpl_id.product_variant_ids):
            raise UserError(_("Select a variant covered by this BoM."))
        report = self.with_company(bom.company_id or self.env.company)
        totals, issues = report._requirements()
        if not totals:
            raise UserError(_("No components for this variant."))
        lines = report.env["tdb.purchasing.bom.line"].create([
            report._line_values(part, qty, issues.get(part)) for part, qty in totals.items()
        ])
        return {
            "type": "ir.actions.act_window",
            "name": _("Purchasing BoM") + " ? " + bom.display_name,
            "res_model": lines._name,
            "view_mode": "list",
            "domain": [("id", "in", lines.ids)],
            "target": "current",
        }


class PurchasingBomLine(models.TransientModel):
    _name = "tdb.purchasing.bom.line"
    _description = "Purchasing BoM Line"

    report_id = fields.Many2one("tdb.purchasing.bom", required=True, ondelete="cascade")
    bom_id = fields.Many2one(related="report_id.bom_id")
    bom_revision = fields.Integer(related="bom_id.engineering_revision")
    output_qty = fields.Float(related="report_id.quantity")
    output_uom_id = fields.Many2one(related="report_id.uom_id")
    product_id = fields.Many2one("product.product", required=True)
    code = fields.Char(related="product_id.engineering_code")
    revision = fields.Integer(related="product_id.engineering_revision")
    required_qty = fields.Float(digits="Product Unit")
    uom_id = fields.Many2one(related="product_id.uom_id")
    supplier_id = fields.Many2one("res.partner")
    supplier_code = fields.Char()
    minimum_qty = fields.Float(digits="Product Unit")
    purchase_qty = fields.Float(digits="Product Unit")
    purchase_uom_id = fields.Many2one("uom.uom")
    lead_days = fields.Integer()
    review = fields.Char()
