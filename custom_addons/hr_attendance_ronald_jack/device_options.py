from zk import const
import re

# Every read and write is constrained to this device catalogue.
groups = {
    "Màn hình và âm thanh": """DtFmt|Định dạng ngày giờ (mã máy)
VoiceOn|Thông báo bằng giọng nói
VOLUME|Âm lượng (mức)
KeyPadBeep|Tiếng bíp bàn phím
NewLng|Ngôn ngữ giao diện
Language|Mã ngôn ngữ hệ thống
ShowScore|Hiện điểm đối chiếu vân tay
TOState|Trở về trạng thái ban đầu (giây)
TOPin|Thời gian chờ nhập mã (giây)
TOMenu|Tự thoát menu (giây)""",
    "Chấm công": """AlarmReRec|Khoảng chống chấm trùng (mã máy)
AlarmAttLog|Ngưỡng cảnh báo nhật ký chấm công
AlarmOpLog|Ngưỡng cảnh báo nhật ký thao tác
WorkCode|Mã công việc (chế độ)
DaylightSavingTimeOn|Đổi giờ mùa hè
DaylightSavingTime|Giá trị giờ mùa hè
~DSTF|Hỗ trợ giờ mùa hè
~SSR|Báo cáo trên máy (SSR)""",
    "Nguồn và chế độ nghỉ": """IdleMinute|Thời gian chờ khi không sử dụng (phút)
IdlePower|Chế độ nghỉ
AutoPowerOff|Lịch tắt máy
AutoPowerOn|Lịch bật máy
AutoPowerSuspend|Lịch ngủ""",
    "Vân tay và thẻ": """MThreshold|Ngưỡng nhận dạng 1:N
VThreshold|Ngưỡng xác minh 1:1
EThreshold|Ngưỡng đăng ký vân tay
MSpeed|So khớp tốc độ cao
Must1To1|Bắt buộc xác minh 1:1
OnlyPINCard|Chỉ kiểm tra số thẻ
MustEnroll|Yêu cầu thẻ đã đăng ký
LockOn|Thời gian điều khiển khóa (mã máy)
UnlockPerson|Số người mở khóa""",
    "Mạng và giao tiếp": """DeviceID|Số máy
NetworkOn|Kết nối mạng
DHCP|DHCP
IPAddress|Địa chỉ IP
NetMask|Mặt nạ mạng
GATEIPAddress|Cổng mặc định
HiSpeedNet|Tốc độ mạng
TCPPort|Cổng TCP
UDPPort|Cổng UDP
RS232On|RS-232
RS485On|RS-485
RS232BaudRate|Tốc độ cổng nối tiếp (baud)""",
    "Hệ thống và bộ nhớ": """~Platform|Nền tảng
~ProductTime|Ngày sản xuất
~ZKFPVersion|Phiên bản thuật toán vân tay
~PIN2Width|Độ dài mã người dùng
~ExtendFmt|Định dạng mở rộng
~UserExtFmt|Hồ sơ người dùng mở rộng""",
    "Chuông": "\n".join(f"AutoAlarm{i}|Chuông {i}" for i in range(1, 7)),
    "Chuyển trạng thái": "\n".join(f"AS{i}|Khung tự chuyển {i}" for i in range(1, 17)),
}
catalog = {
    k: (group, label)
    for group, lines in groups.items()
    for k, label in (l.split("|") for l in lines.splitlines())
}
binary = "VoiceOn KeyPadBeep ShowScore NetworkOn DHCP RS232On RS485On MSpeed Must1To1 OnlyPINCard MustEnroll DaylightSavingTimeOn ~DSTF ~SSR".split()
limits = {
    "VoiceOn": (0, 1),
    "KeyPadBeep": (0, 1),
    "ShowScore": (0, 1),
    "VOLUME": (0, 2),
    "TOMenu": (10, 120),
    "TOPin": (5, 60),
    "TOState": (5, 120),
    "DtFmt": (0, 9),
    "AlarmAttLog": (1, 99),
    "AlarmOpLog": (1, 99),
    "AlarmReRec": (0, 60),
}
private = {"IPAddress", "NetMask", "GATEIPAddress"}


def read(c, k):
    if k not in catalog:
        raise ValueError()
    res = c._ZK__send_command(const.CMD_OPTIONS_RRQ, k.encode() + b"\0", 1024)
    if not res.get("status"):
        return ""
    name, sep, v = c._ZK__data.split(b"\0")[0].partition(b"=")
    if not sep or name != k.encode():
        return ""
    return v.decode("ascii", errors="ignore").strip()[:64]


def row(c, k):
    group, label = catalog[k]
    v = read(c, k)
    shown = v or "Không đọc được"
    if k in binary and v in ("0", "1"):
        shown = ["Tắt", "Bật"][int(v)]
    if k.startswith("AS") and v == "-1":
        shown = "Không chuyển"
    if k.startswith("AutoAlarm") and v == "65535":
        shown = "Tắt"
    if k == "HiSpeedNet" and v == "8":
        shown = "Tự động"
    bounds = limits.get(k)
    if bounds and (not v.isdecimal() or not bounds[0] <= int(v) <= bounds[1]):
        bounds = None
    return dict(
        key=k,
        label=label,
        group=group,
        value=v,
        shown=shown,
        bounds=bounds,
        hidden=k in private,
    )


def snapshot(c):
    rows = [row(c, k) for k in catalog]
    c.read_sizes()
    for k, label, v in [
        ("firmware", "Firmware", c.get_firmware_version()),
        ("users", "Người dùng", f"{c.users} / {c.users_cap}"),
        ("fingers", "Mẫu vân tay", f"{c.fingers} / {c.fingers_cap}"),
        ("records", "Lượt chấm", f"{c.records} / {c.rec_cap}"),
        ("cards", "Thẻ", str(c.cards)),
    ]:
        rows.append(
            dict(
                key=k,
                label=label,
                group="Hệ thống và bộ nhớ",
                value=v,
                shown=v,
                hidden=False,
            )
        )
    return dict(
        options=rows,
        message=f"Đọc được {sum(bool(r['value']) for r in rows)}/{len(rows)} mục. Có nút chỉnh cho {sum(bool(r.get('bounds')) for r in rows)} mục.",
    )


def change(c, d, problem):
    k = d.get("option", "")
    v = d.get("value", "")
    if (
        k not in limits
        or not isinstance(v, str)
        or not re.fullmatch("0|[1-9][0-9]{0,2}", v)
        or not limits[k][0] <= int(v) <= limits[k][1]
    ):
        raise problem("Mục hoặc giá trị ngoài phạm vi cho phép.")
    before = row(c, k)
    if not before["bounds"] or before["value"] != d.get("old") or before["value"] == v:
        raise problem("Giá trị đã thay đổi hoặc chưa đọc được. Hãy tải lại.")
    res = c._ZK__send_command(const.CMD_OPTIONS_WRQ, (k + "=" + v).encode(), 1024)
    if not res.get("status"):
        raise problem("Máy từ chối lệnh. Đọc lại trước khi thử tiếp.")
    after = row(c, k)
    if after["value"] != v:
        raise problem("Chưa xác nhận được giá trị mới. Kiểm tra lại trên D2000.")
    return dict(
        updated=after,
        message="Đã đọc lại "
        + after["label"]
        + " = "
        + after["shown"]
        + ". Kiểm tra hiệu lực trên máy.",
    )
