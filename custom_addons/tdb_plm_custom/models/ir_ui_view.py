import re
from contextvars import ContextVar

from odoo import api, models
from odoo.fields import Domain


_LOOKUP_FIELDS = frozenset({'id', 'name', 'key', 'model', 'type', 'mode', 'active', 'priority'})
_LOOKUP_OPERATORS = frozenset({
    '=', '!=', '=?', 'in', 'not in', 'like', 'not like', 'ilike', 'not ilike', '=like', '=ilike',
    '<', '<=', '>', '>=',
})
legacy_cad_view_lookup = ContextVar('legacy_cad_view_lookup', default=False)


class IrUiView(models.Model):
    _inherit = 'ir.ui.view'

    @api.model
    def search(self, domain, offset=0, limit=None, order=None):
        # Legacy CAD clients use XML-RPC search to discover PLM view IDs.
        if (
            not legacy_cad_view_lookup.get()
            or self.has_access('read')
            or not self.env.user.has_group('plm.group_plm_integration_user')
        ):
            return super().search(domain, offset=offset, limit=limit, order=order)

        lookup = Domain(domain)
        if any(
            condition.field_expr not in _LOOKUP_FIELDS or condition.operator not in _LOOKUP_OPERATORS
            for condition in lookup.iter_conditions()
        ):
            self.check_access('read')
        if order:
            for term in order.split(','):
                match = re.fullmatch(r'\s*(\w+)(?:\s+(?:asc|desc))?\s*', term, flags=re.IGNORECASE)
                if not match or match[1] not in _LOOKUP_FIELDS:
                    self.check_access('read')

        view_ids = self.env['ir.model.data'].sudo().search([
            ('model', '=', self._name),
            ('module', 'in', ['plm', 'tdb_plm_custom']),
        ]).mapped('res_id')
        scoped_domain = Domain.AND([lookup, [('id', 'in', view_ids)]])
        matches = super(IrUiView, self.sudo().with_context(active_test=True)).search(
            scoped_domain, offset=offset, limit=limit, order=order,
        )
        return self.browse(matches.ids)
