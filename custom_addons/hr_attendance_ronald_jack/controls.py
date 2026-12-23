from datetime import datetime, timedelta, timezone

from odoo import fields, models
from odoo.exceptions import UserError

from . import device_options
from .terminal import connection, device_lock, require_admin


class DeviceControl(models.TransientModel):
    _name = "tdb.d2000.control"
    _description = "Cài đặt máy chấm công D2000"

    company_id = fields.Many2one(
        "res.company", default=lambda self: self.env.company, required=True
    )
    lines = fields.One2many("tdb.d2000.setting", "control_id")
    clock = fields.Char(readonly=True, string="Đồng hồ D2000")
    result = fields.Char(readonly=True, string="Kết quả")

    def _guard(self):
        self.ensure_one()
        require_admin(self.env)
        self.check_access("write")
        if self.company_id != self.env.company:
            raise UserError("Chọn lại đúng công ty.")
        device_lock(self.env)

    def _show(self):
        return dict(
            type="ir.actions.act_window",
            res_model=self._name,
            res_id=self.id,
            views=[(False, "form")],
            target="current",
            name="Cài đặt máy D2000",
        )

    def action_read(self):
        self._guard()
        with connection(self.env) as c:
            rows = device_options.snapshot(c)["options"]
            stamp = c.get_time()
        values = []
        for r in rows:
            bounds = r.get("bounds")
            values.append(
                (
                    0,
                    0,
                    dict(
                        section=r["group"],
                        label=r["label"],
                        option=r["key"],
                        shown="Đã ẩn" if r["hidden"] else r["shown"],
                        original="" if r["hidden"] else r["value"],
                        interval=f"{bounds[0]} – {bounds[1]}" if bounds else False,
                    ),
                )
            )
        self.write(
            dict(
                lines=[(5, 0, 0)] + values,
                clock=str(stamp),
                result="Đã tải thông số. Chỉ thay đổi từng dòng sau khi kiểm tra.",
            )
        )
        return self._show()

    def action_sync_time(self):
        self._guard()
        with connection(self.env) as c:
            now = datetime.now(timezone(timedelta(hours=7))).replace(
                tzinfo=None, microsecond=0
            )
            if not c.set_time(now):
                raise UserError("Chưa xác nhận giờ.")
            actual = c.get_time()
        self.write(
            dict(
                clock=str(actual),
                result="Đã đọc lại giờ máy. Hãy đối chiếu giờ Việt Nam.",
            )
        )
        return self._show()

    def action_restart(self):
        self._guard()
        with connection(self.env, reboot=True) as c:
            if not c.restart():
                raise UserError("Chưa xác nhận khởi động lại.")
        self.write(
            dict(lines=[(5, 0, 0)], clock=False, result="Chờ máy sẵn sàng rồi tải lại.")
        )
        return self._show()


class DeviceSetting(models.TransientModel):
    _name = "tdb.d2000.setting"
    _description = "Thông số máy D2000"

    control_id = fields.Many2one("tdb.d2000.control", required=True, ondelete="cascade")
    section = fields.Char(string="Nhóm")
    label = fields.Char(string="Thông số")
    option = fields.Char(string="Mã")
    shown = fields.Char(string="Hiện tại")
    original = fields.Char()
    interval = fields.Char(string="Phạm vi")
    proposed = fields.Char(string="Giá trị mới")

    def action_apply(self):
        self.ensure_one()
        require_admin(self.env)
        self.check_access("write")
        panel = self.control_id
        panel._guard()
        if self.option not in device_options.limits:
            raise UserError("Thông số chỉ xem.")
        with connection(self.env) as c:
            row = device_options.change(
                c,
                dict(option=self.option, value=self.proposed or "", old=self.original),
                UserError,
            )["updated"]
        self.write(dict(shown=row["shown"], original=row["value"], proposed=False))
        panel.result = "Đã xác minh " + row["label"] + " = " + row["shown"]
        return panel._show()
