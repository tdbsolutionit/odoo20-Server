from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    for name in (
        'rule_linked_plm_project_members',
        'rule_plm_item_project_access',
        'access_project_dms_category',
        'access_project_dms_tag',
    ):
        rule = env.ref(f'plm_project_link.{name}', raise_if_not_found=False)
        if rule:
            rule.unlink()
