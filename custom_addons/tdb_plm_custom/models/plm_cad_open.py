from odoo import _, api, models
from odoo.exceptions import AccessError


ASSEMBLY_CHECK_IN = "assembly-check-in"
ASSEMBLY_CHECK_IN_CONTEXT = object()


class PlmCadOpen(models.Model):
    _inherit = "plm.cad.open"

    @api.model_create_multi
    def create(self, vals_list):
        if any(vals.get("operation_type") == ASSEMBLY_CHECK_IN for vals in vals_list):
            if not self.env.su or self.env.context.get("tdb_assembly_check_in") is not ASSEMBLY_CHECK_IN_CONTEXT:
                raise AccessError(_("Only a completed Assembly check-in can record this operation."))
        return super().create(vals_list)

    def write(self, vals):
        if vals.get("operation_type") == ASSEMBLY_CHECK_IN or any(
            row.operation_type == ASSEMBLY_CHECK_IN for row in self
        ):
            raise AccessError(_("A completed Assembly check-in operation cannot be changed."))
        return super().write(vals)
