import os
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import UserError

from .models import lock
from .terminal import (
    alias,
    connection,
    device_lock,
    provision,
    require_admin,
    require_operator,
    roster,
    verify,
)

ADMIN = "base.group_system"
OPERATOR = ADMIN + ",hr_attendance_ronald_jack.group_hr"
JOB = "tdb.d2000.operation"
MAP = "tdb.d2000.mapping"
PREFIX = "hr_attendance_ronald_jack."


class DeviceLink(models.Model):
    _inherit = MAP

    device_uid = fields.Integer(readonly=True)
    provisioned_name = fields.Char(readonly=True)
    enrolled_at = fields.Datetime(readonly=True)

    def write(self, vals):
        if "employee_id" in vals and any(self.mapped("device_uid")):
            raise UserError(
                "Mã do Odoo tạo đã gắn với hồ sơ. Hãy đối chiếu thiết bị trước khi đổi."
            )
        return super().write(vals)


class Employee(models.Model):
    _inherit = "hr.employee"

    d2000_alias = fields.Char(
        string="Tên gửi lên máy", size=24, groups=OPERATOR, copy=False
    )
    d2000_links = fields.One2many(MAP, "employee_id", groups=OPERATOR)
    d2000_code = fields.Char(compute="_device_status", groups=OPERATOR, string="Mã máy")
    d2000_name = fields.Char(
        compute="_device_status", groups=OPERATOR, string="Tên đọc từ máy"
    )
    d2000_state = fields.Char(
        compute="_device_status", groups=OPERATOR, string="Trạng thái"
    )
    d2000_finger = fields.Datetime(
        compute="_device_status", groups=OPERATOR, string="Máy xác nhận đăng ký lúc"
    )
    d2000_managed = fields.Boolean(compute="_device_status", groups=OPERATOR)

    @api.depends(
        "d2000_links.present",
        "d2000_links.device_name",
        "d2000_links.enrolled_at",
        "d2000_links.device_uid",
    )
    def _device_status(self):
        for e in self:
            link = e.d2000_links[:1]
            e.d2000_code = link.code
            e.d2000_name = link.device_name
            e.d2000_finger = link.enrolled_at
            e.d2000_managed = bool(link.device_uid and link.present)
            e.d2000_state = (
                ("Có trên máy" if link.present else "Cần đối chiếu")
                if link
                else "Chưa liên kết"
            )

    @api.model_create_multi
    def create(self, vals_list):
        employees = super().create(vals_list)
        if not self.env.context.get("d2000_from_device"):
            for emp in employees.sudo():
                company = emp.company_id
                if company.d2000_auto and emp.active and company == self.env.company:
                    emp._enqueue("create", automatic=True)
        return employees

    def _enqueue(self, kind, automatic=False):
        require_operator(self.env)
        self.check_access("write")
        if not self or any(
            not e.active or e.company_id != self.env.company for e in self
        ):
            raise UserError("Chọn nhân viên đang làm việc trong công ty hiện tại.")
        jobs = self.env[JOB].sudo()
        if jobs.search_count(
            [("employee_id", "in", self.ids), ("state", "=", "pending")]
        ):
            raise UserError("Đã có yêu cầu chờ. Xem Nhật ký D2000.")
        values = []
        for emp in self:
            if kind == "create" and emp.d2000_links:
                raise UserError(
                    "Đã có mã liên kết trong lựa chọn. Chỉ chọn nhân viên chưa có mã."
                )
            if kind == "rename" and not emp.d2000_managed:
                raise UserError("Chỉ đổi tên tài khoản thường do Odoo này tạo.")
            values.append(
                {
                    "employee_id": emp.id,
                    "company_id": emp.company_id.id,
                    "kind": kind,
                    "automatic": automatic,
                    "sent_name": alias(emp.d2000_alias or emp.name),
                }
            )
        jobs.create(values)
        self.env.ref(PREFIX + "cron_send").sudo()._trigger()
        return (
            self.env["ir.actions.actions"]._for_xml_id(PREFIX + "act_operations")
            if not automatic
            else None
        )

    def action_d2000_send(self):
        lock(self.env, operator=True)
        return self._enqueue("create")

    def action_d2000_rename(self):
        self.ensure_one()
        lock(self.env)
        return self._enqueue("rename")

    def action_d2000_check(self):
        self.ensure_one()
        self.env[MAP].action_sync_users()
        return {"type": "ir.actions.client", "tag": "reload"}

    def action_d2000_enroll(self):
        self.ensure_one()
        require_operator(self.env)
        self.check_access("write")
        if os.getenv("D2000_ALLOW_ENROLL") != "1":
            raise UserError(
                "Chưa bật đăng ký từ xa trên máy chủ. Có thể đăng ký trực tiếp tại D2000."
            )
        device_lock(self.env)
        lock(self.env, operator=True)
        link = self.d2000_links
        if (
            not self.active
            or self.company_id != self.env.company
            or not self.d2000_managed
            or link.enrolled_at
        ):
            raise UserError("Chỉ đăng ký lần đầu cho tài khoản mới do Odoo tạo.")
        ok = False
        try:
            with connection(self.env) as c:
                verify(c, link.device_uid, link.code, link.provisioned_name)
                ok = c.enroll_user(uid=link.device_uid, user_id=link.code, temp_id=0)
        except UserError:
            ok = False
        if ok:
            models.Model.write(link.sudo(), {"enrolled_at": fields.Datetime.now()})
        self.env[JOB].sudo().create(
            {
                "employee_id": self.id,
                "company_id": self.company_id.id,
                "kind": "enroll",
                "state": "done" if ok else "check",
                "code": link.code,
                "note": "Máy xác nhận đăng ký"
                if ok
                else "Chưa xác nhận. Kiểm tra tại máy.",
            }
        )
        return self.env["ir.actions.actions"]._for_xml_id(PREFIX + "act_operations")


class Company(models.Model):
    _inherit = "res.company"
    d2000_sync_error = fields.Char(readonly=True, string="Lỗi đồng bộ D2000")

    d2000_auto = fields.Boolean(
        string="Tự gửi nhân viên mới xuống D2000", groups=ADMIN, copy=False
    )
    d2000_last = fields.Datetime(
        string="Đọc lịch sử thành công", readonly=True, groups=OPERATOR, copy=False
    )
    d2000_live = fields.Datetime(
        string="Tín hiệu bộ lắng nghe", readonly=True, groups=OPERATOR, copy=False
    )


class Operation(models.Model):
    _name = JOB
    _description = "Nhật ký gửi D2000"
    _order = "id desc"
    _rec_name = "employee_id"

    employee_id = fields.Many2one(
        "hr.employee", ondelete="set null", string="Nhân viên"
    )
    company_id = fields.Many2one("res.company", required=True)
    kind = fields.Selection(
        [("create", "Tạo mã"), ("rename", "Đổi tên"), ("enroll", "Đăng ký vân tay")],
        required=True,
        string="Thao tác",
    )
    sent_name = fields.Char(string="Tên gửi")
    code = fields.Char(string="Mã máy")
    automatic = fields.Boolean(string="Tự động")
    state = fields.Selection(
        [
            ("pending", "Đang chờ"),
            ("done", "Đã xác nhận"),
            ("check", "Cần kiểm tra"),
            ("cancel", "Đã hủy"),
        ],
        default="pending",
        required=True,
        string="Kết quả",
    )
    note = fields.Char(string="Chi tiết")

    def _heartbeat(self, live=False):
        self.env.company.sudo().write(
            {"d2000_live" if live else "d2000_last": fields.Datetime.now()}
        )

    def action_cancel(self):
        lock(self.env)
        self.check_access("read")
        self.filtered(lambda j: j.state == "pending").sudo().write({"state": "cancel"})
        return {"type": "ir.actions.client", "tag": "reload"}

    def action_delete_failed(self):
        require_admin(self.env)
        if not self:
            raise UserError("Chọn ít nhất một mục cần xóa.")
        self.unlink()
        return {"type": "ir.actions.client", "tag": "reload"}

    def unlink(self):
        require_admin(self.env)
        if any(job.state not in ("check", "cancel") for job in self):
            raise UserError("Chỉ xóa được yêu cầu lỗi hoặc đã hủy. Yêu cầu đang chờ và đã gửi được giữ lại.")
        if any(job.company_id not in self.env.companies for job in self):
            raise UserError("Chỉ xóa lịch sử thuộc công ty đang được phép truy cập.")
        return super(Operation, self.sudo()).unlink()

    def _run_queue(self):
        require_admin(self.env)
        jobs = self.sudo().search([("state", "=", "pending")], order="id", limit=3)
        if not jobs:
            return
        device_lock(self.env)
        lock(self.env)
        # Check row versions before any hardware side effect. A cancellation
        # committed during a wait must not turn into a write to the clock.
        self.env.cr.execute(
            "SELECT id FROM tdb_d2000_operation WHERE id IN %s FOR UPDATE",
            (tuple(jobs.ids),),
        )
        for job in jobs:
            try:
                with self.env.cr.savepoint():
                    job.with_company(job.company_id)._send()
            except UserError as exc:
                job.write({"state": "check", "note": str(exc)})
            except Exception:  # noqa: BLE001 - do not retry an uncertain hardware write
                job.write(
                    {
                        "state": "check",
                        "note": "Kiểm tra mã trên máy trước khi gửi lại.",
                    }
                )

    def _send(self):
        self.ensure_one()
        emp = self.employee_id
        if (
            not emp
            or not emp.active
            or emp.company_id != self.company_id
            or (self.automatic and not self.company_id.d2000_auto)
        ):
            self.write({"state": "cancel"})
            return
        if (
            not self.sent_name
            or not self.sent_name.isprintable()
            or self.sent_name.isdigit()
            or alias(emp.d2000_alias or emp.name) != self.sent_name
        ):
            raise UserError("Hãy kiểm tra lại tên gửi.")
        links = self.env[MAP].sudo()
        if not links.search_count(
            [("company_id", "=", self.company_id.id), ("present", "=", True)]
        ):
            raise UserError("Tải tên từ D2000 trước khi gửi.")
        link = emp.d2000_links
        with connection(self.env) as c:
            if self.kind == "create" and not link:
                reserved = set(links.search([]).mapped("code"))
                reserved.update(
                    self.env["tdb.d2000.log"].sudo().search([]).mapped("code")
                )
                uid, code = provision(c, self.sent_name, reserved)
                link = links.create(
                    {
                        "code": code,
                        "device_uid": uid,
                        "company_id": self.company_id.id,
                        "employee_id": emp.id,
                        "present": True,
                        "device_name": self.sent_name,
                        "provisioned_name": self.sent_name,
                    }
                )
            elif self.kind == "rename" and emp.d2000_managed:
                u = verify(c, link.device_uid, link.code, link.provisioned_name)
                if (
                    u.password
                    or u.card
                    or u.group_id not in ("0", "")
                    or c.user_packet_size != 72
                    or len(self.sent_name) > 24
                ):
                    raise UserError(
                        "Có thẻ, mật khẩu, nhóm riêng hoặc firmware không phù hợp. Đổi tên trực tiếp trên máy."
                    )
                if any(
                    str(other.user_id) != link.code
                    and alias(other.name).casefold().replace(" ", "")
                    == self.sent_name.casefold().replace(" ", "")
                    for other in roster(c)
                ):
                    raise UserError("Tên mới trùng tài khoản khác trên máy.")
                c.set_user(
                    uid=u.uid,
                    user_id=link.code,
                    name=self.sent_name,
                    privilege=u.privilege,
                    password=u.password,
                    card=u.card,
                    group_id=u.group_id,
                )
                verify(c, u.uid, link.code, self.sent_name)
                models.Model.write(
                    link,
                    {"device_name": self.sent_name, "provisioned_name": self.sent_name},
                )
            else:
                raise UserError("Liên kết đã đổi. Hãy kiểm tra lại.")
        self.write(
            {
                "state": "done",
                "code": link.code,
                "note": "Đã đọc lại và xác nhận trên máy.",
            }
        )


class Dashboard(models.TransientModel):
    _name = "tdb.d2000.panel"
    _description = "Tổng quan D2000"

    company_id = fields.Many2one(
        "res.company", default=lambda self: self.env.company, readonly=True
    )
    auto = fields.Boolean(
        string="Tự gửi nhân viên tạo mới",
        groups=ADMIN, default=lambda self: self.env.company.d2000_auto if self.env.is_system() else False,
    )
    last_sync = fields.Datetime(related="company_id.d2000_last")
    live = fields.Datetime(related="company_id.d2000_live")
    summary = fields.Char(compute="_summary", string="Kết nối")
    counts = fields.Char(compute="_summary", string="Dữ liệu")

    @api.depends("company_id")
    def _summary(self):
        for p in self:
            M = self.env[MAP]
            n = M.search_count([("present", "=", True)])
            linked = M.search_count(
                [("present", "=", True), ("employee_id", "!=", False)]
            )
            jobs = self.env[JOB].search_count([("state", "=", "pending")])
            p.counts = f"{n} mã trên máy · {linked} đã liên kết · {jobs} chờ gửi"
            p.summary = (
                "Có tín hiệu gần đây"
                if p.live and fields.Datetime.now() - p.live < timedelta(seconds=90)
                else "Chưa có tín hiệu trực tiếp gần đây"
            )

    def action_save(self):
        self.ensure_one()
        require_admin(self.env)
        if self.company_id != self.env.company:
            raise UserError("Kiểm tra công ty đang chọn.")
        if self.auto and not self.env[MAP].search_count(
            [("present", "=", True), ("company_id", "=", self.env.company.id)]
        ):
            raise UserError("Tải tên từ D2000 trước khi bật tự động.")
        self.env.company.write({"d2000_auto": self.auto})
        return {"type": "ir.actions.act_window_close"}
