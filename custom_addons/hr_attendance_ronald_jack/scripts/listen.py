# Run inside an Odoo shell only. Never expose a new HTTP endpoint.
from odoo.addons.hr_attendance_ronald_jack.listener import run

run(env)  # noqa: F821 - supplied by odoo-bin shell
