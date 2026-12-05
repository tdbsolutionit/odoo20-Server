from odoo.tools.sql import column_exists


def migrate(cr, version):
    # Website's field may not be in the registry yet when DMS views are loaded.
    if column_exists(cr, 'ir_ui_view', 'visibility'):
        cr.execute("ALTER TABLE ir_ui_view ALTER COLUMN visibility SET DEFAULT 'public'")
