from odoo.tests.common import TransactionCase


class TestNavigation(TransactionCase):
    def test_clean_menu_and_hours(self):
        ref = lambda name: self.env.ref("hr_attendance_ronald_jack." + name)
        self.assertFalse(ref("menu_workspace").active)
        self.assertFalse(ref("menu_portal").active)
        self.assertFalse(ref("menu_panel").active)
        self.assertEqual(ref("menu_mapping").parent_id, ref("menu_people_group"))
        self.assertEqual(ref("menu_calendar").parent_id, ref("menu_settings_group"))
        mapping = self.env["tdb.d2000.mapping"].create({
            "code": "87654", "company_id": self.env.company.id,
        })
        day = self.env["tdb.d2000.day"].create({
            "mapping_id": mapping.id, "day": "2026-01-10",
            "first": "2026-01-10 08:00:00", "last": "2026-01-10 17:30:00",
        })
        self.assertEqual(day.span_hours, 9.5)
        day.last = False
        self.assertEqual(day.span_hours, 0)
