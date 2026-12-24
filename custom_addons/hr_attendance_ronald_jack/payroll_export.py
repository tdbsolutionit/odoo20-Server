import base64
import csv
import io

from odoo import fields, models
from odoo.exceptions import UserError


class PayrollAttendanceExport(models.TransientModel):
    _name = "tdb.d2000.payroll.export"
    _description = "Xuất bảng công đã duyệt để tính lương"

    date_start = fields.Date(
        string="Từ ngày", required=True,
        default=lambda self: fields.Date.context_today(self).replace(day=1),
    )
    date_end = fields.Date(
        string="Đến ngày", required=True, default=fields.Date.context_today
    )
    file_data = fields.Binary(string="Tệp CSV", readonly=True)
    file_name = fields.Char(readonly=True)

    def action_export(self):
        self.ensure_one()
        if not (
            self.env.user.has_group("base.group_system")
            or self.env.user.has_group("hr_attendance_ronald_jack.group_manager")
        ):
            raise UserError("Bạn cần quyền Quản lý D2000 để xuất bảng công.")
        if self.date_end < self.date_start:
            raise UserError("Ngày kết thúc phải bằng hoặc sau ngày bắt đầu.")

        days = self.env["tdb.d2000.day"].sudo().search(
            [
                ("company_id", "=", self.env.company.id),
                ("day", ">=", self.date_start),
                ("day", "<=", self.date_end),
                ("attendance_id", "!=", False),
                ("employee_id", "!=", False),
            ],
            order="day, employee_id, id",
        )

        stream = io.StringIO(newline="")
        writer = csv.writer(stream, delimiter=";")
        writer.writerow(
            [
                "Ngày",
                "Mã nhân viên D2000",
                "Tên nhân viên",
                "Giờ vào (giờ địa phương người xuất)",
                "Giờ ra (giờ địa phương người xuất)",
                "Giờ công Odoo",
                "Số lượt chấm",
            ]
        )
        for day in days:
            attendance = day.attendance_id.sudo()
            check_in = fields.Datetime.context_timestamp(self, attendance.check_in)
            check_out = fields.Datetime.context_timestamp(self, attendance.check_out)
            writer.writerow(
                [
                    day.day.isoformat(),
                    day.mapping_id.code,
                    day.employee_id.name,
                    check_in.strftime("%Y-%m-%d %H:%M:%S"),
                    check_out.strftime("%Y-%m-%d %H:%M:%S"),
                    f"{attendance.worked_hours:.2f}",
                    day.total,
                ]
            )

        filename = f"bang-cong-da-duyet-{self.date_start}-{self.date_end}.csv"
        self.write(
            {
                "file_data": base64.b64encode(stream.getvalue().encode("utf-8-sig")),
                "file_name": filename,
            }
        )
        return {
            "type": "ir.actions.act_url",
            "url": (
                f"/web/content?model={self._name}&id={self.id}"
                "&field=file_data&filename_field=file_name&download=true"
            ),
            "target": "self",
        }
