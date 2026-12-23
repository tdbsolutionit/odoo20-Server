"""One physical device per database. Never expose raw SDK exceptions."""

import os
import time
import unicodedata
from contextlib import contextmanager

from odoo.exceptions import UserError

DEVICE_LOCK = 726451802


def alias(name):
    name = (name or "").replace("Đ", "D").replace("đ", "d")
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return " ".join(ascii_name.split())


def require_admin(env):
    if not env.su and not env.user.has_group("base.group_system"):
        raise UserError("Cần quyền quản trị hệ thống.")


def require_operator(env):
    if not env.su and not env.user.has_group("hr_attendance_ronald_jack.group_hr"):
        require_admin(env)


def device_lock(env):
    require_operator(env)
    # The real-time listener yields to waiting transactions every two seconds.
    with env.cr.savepoint():
        env.cr.execute("SELECT pg_advisory_xact_lock(%s)", (DEVICE_LOCK,))


@contextmanager
def connection(env, *, reboot=False):
    from zk import ZK

    require_operator(env)
    for model in ("tdb.d2000.log", "tdb.d2000.mapping"):
        if env[model].sudo().search_count([("company_id", "!=", env.company.id)]):
            raise UserError("Hãy chọn công ty đã dùng trong lần tải đầu.")
    host = os.getenv("D2000_HOST", "").strip()
    mac = os.getenv("D2000_MAC", "").strip().upper()
    key = os.getenv("D2000_COMM_KEY", "")
    if not host or not mac or not key.isascii() or not key.isdigit():
        raise UserError(
            "Hãy cấu hình D2000_HOST, D2000_MAC và D2000_COMM_KEY trên máy chủ."
        )
    try:
        device = ZK(
            host,
            port=4370,
            timeout=15,
            password=int(key),
            ommit_ping=True,
            verbose=False,
        )
        device.helper.test_tcp = lambda: 0
        c = device.connect()
        try:
            if c.get_mac().upper() != mac:
                raise UserError("Thiết bị không khớp cấu hình đã đăng ký.")
            yield c
        finally:
            try:
                c.disconnect()
            except Exception:
                if not reboot:
                    raise
    except UserError:
        raise
    except Exception:  # noqa: BLE001, S110 - redact vendor exceptions
        pass
    else:
        return
    raise UserError(
        "Không xác nhận được phản hồi D2000. Đối chiếu danh sách trên máy trước khi thử lại."
    )


def roster(c):
    users = c.get_users()
    codes = {str(u.user_id).strip() for u in users}
    if not codes or "" in codes or len(codes) != len(users) or len(users) != c.users:
        raise UserError("Danh sách trống, thiếu hoặc trùng mã. Không thay đổi dữ liệu.")
    return users


def provision(c, name, reserved):
    from zk import const

    users = roster(c)
    if c.user_packet_size not in (28, 72) or len({u.uid for u in users}) != len(users):
        raise UserError("Định dạng hoặc UID không hợp lệ.")
    if (
        not name
        or not name.isascii()
        or not name.isprintable()
        or len(name) > (8 if c.user_packet_size == 28 else 24)
    ):
        raise UserError("Cần tên ngắn không dấu, tối đa 8 hoặc 24 ký tự tùy máy.")
    if any(
        alias(u.name).casefold().replace(" ", "") == name.casefold().replace(" ", "")
        for u in users
    ):
        raise UserError("Tên đã có trên máy. Kiểm tra và liên kết mã hiện có.")
    used = set(reserved) | {str(u.user_id) for u in users}
    uid = (
        max(
            [int(u.uid) for u in users]
            + [
                int(code)
                for code in used
                if code.isascii() and code.isdigit() and int(code) <= 65535
            ]
        )
        + 1
    )
    if uid > 65535 or (c.users_cap and c.users >= c.users_cap):
        raise UserError("Hết mã hoặc máy đã đầy.")
    code = str(uid)
    c.set_user(uid=uid, user_id=code, name=name, privilege=const.USER_DEFAULT)
    verify(c, uid, code, name)
    return uid, code


def verify(c, uid, code, name):
    from zk import const

    matches = [u for u in roster(c) if u.uid == uid or str(u.user_id) == code]
    if len(matches) == 1:
        u = matches[0]
        if (u.uid, str(u.user_id), u.name, u.privilege) == (
            uid,
            code,
            name,
            const.USER_DEFAULT,
        ):
            return u
    raise UserError("UID, mã, tên hoặc quyền đã thay đổi. Kiểm tra trực tiếp trên máy.")


def wait_event(env, seconds):
    # Only use a live event as a signal. Import canonical rows from the history
    # so SDK differences in status, punch or timestamps cannot double-count.
    deadline = time.monotonic() + seconds
    device_lock(env)
    with connection(env) as c:
        stream = c.live_capture(new_timeout=2)
        try:
            for event in stream:
                if event is not None:
                    return True
                env.cr.execute(
                    "SELECT EXISTS(SELECT 1 FROM pg_locks WHERE locktype='advisory' AND objid=%s AND NOT granted)",
                    (DEVICE_LOCK,),
                )
                if env.cr.fetchone()[0] or time.monotonic() >= deadline:
                    return False
            raise UserError("Luồng sự kiện đã đóng.")
        finally:
            stream.close()
            c.reg_event(0)
