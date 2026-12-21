from collections import Counter, defaultdict
from datetime import datetime, timedelta

OFFSET = timedelta(hours=7)


def prepare(rows):
    seen = Counter()
    for code, stamp, status, punch in rows:
        if not code.isdigit() or not code.isascii():
            raise ValueError("Mã không hợp lệ")
        local = datetime.fromisoformat(stamp)
        if local.tzinfo or local.microsecond:
            raise ValueError("Cần giờ địa phương của D2000")
        key = f"{code}/{stamp}/{status}/{punch}"
        seen[key] += 1
        yield {
            "token": f"{key}/{seen[key]}",
            "code": code,
            "local": stamp.replace("T", " "),
            "status": status,
            "punch": punch,
        }


def summarize(logs, today):
    groups = defaultdict(list)
    for r in logs:
        groups[r["code"], r["local"][:10]].append(r["local"])
    for (code, day), times in sorted(groups.items(), key=lambda x: x[0][::-1]):
        start, end = min(times), max(times)
        reasons = []
        if day < "2016-05-13" or day > today:
            reasons.append("Kiểm tra ngày máy")
        if day == today:
            reasons.append("Chưa hết ngày")
        if start == end:
            reasons.append("Thiếu lượt")
        yield {
            "code": code,
            "day": day,
            "first": start,
            "last": end if start != end else "",
            "total": len(times),
            "issue": ", ".join(reasons),
        }
