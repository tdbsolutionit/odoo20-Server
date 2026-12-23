{
    "name": "TDB - Ronald Jack D2000",
    "version": "20.0.1.8.0",
    "license": "LGPL-3",
    "author": "TDB Solution",
    "depends": ["hr_attendance"],
    "external_dependencies": {"python": ["pyzk==0.9"]},
    "data": ["roles.xml", "ir.access.csv", "purge.xml", "views.xml", "employees.xml", "controls.xml", "portal.xml", "cleanup.xml", "workspace.xml", "live_cron.xml"],
    "assets": {
        "web.assets_backend": [
            "hr_attendance_ronald_jack/static/src/live_list.js",
            "hr_attendance_ronald_jack/static/src/web/workspace.js",
            "hr_attendance_ronald_jack/static/src/web/workspace.xml",
            "hr_attendance_ronald_jack/static/src/web/workspace.scss",
        ]
    },
    "installable": True,
}
