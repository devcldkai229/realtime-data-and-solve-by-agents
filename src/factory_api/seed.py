"""Deterministic seed data for 6 factory devices."""

from __future__ import annotations

import math
import time
from datetime import datetime, timedelta, timezone

from factory_api.db import FactoryDB

DEVICES = ["MOTOR_01", "LINE_01", "CONVEYOR_01", "PRESS_01", "GAS_01", "PROBE_01"]


def seed(db: FactoryDB, *, now: float | None = None) -> None:
    now = now or time.time()
    if db.list_rows("spare_parts"):
        return
    _maintenance(db, now)
    _parts(db)
    _shifts(db, now)
    _orders(db, now)
    _manuals(db)
    db.conn.commit()


def _maintenance(db: FactoryDB, now: float) -> None:
    templates = [
        ("INSPECTION", "Kiểm tra định kỳ, bôi trơn ổ đỡ"),
        ("REPAIR", "Thay vòng bi phía tải"),
        ("CALIBRATION", "Hiệu chuẩn cảm biến"),
        ("INSPECTION", "Kiểm tra dây đai / cách điện"),
        ("REPAIR", "Xử lý rung / sụt áp"),
    ]
    n = 0
    for code in DEVICES:
        for i, (tt, summary) in enumerate(templates):
            n += 1
            db.insert(
                "maintenance_history",
                {
                    "id": f"MH-{n:04d}",
                    "device_code": code,
                    "performed_at": now - (30 + i * 25) * 86400,
                    "task_type": tt,
                    "summary": f"{code}: {summary}",
                    "parts": ["BEARING-6205-2RS"] if tt == "REPAIR" else [],
                },
            )


def _parts(db: FactoryDB) -> None:
    rows = [
        ("BEARING-6205-2RS", "Vòng bi 6205-2RS", "MOTOR_01", 6, 7),
        ("BELT-A45", "Dây đai A45", "MOTOR_01", 3, 5),
        ("FUSE-32A", "Cầu chì 32A", "LINE_01", 12, 2),
        ("SENSOR-VIB-01", "Cảm biến rung", "MOTOR_01", 2, 14),
        ("SENSOR-GAS-01", "Cảm biến khí", "GAS_01", 2, 10),
        ("PROBE-TC-K", "Cặp nhiệt K", "PROBE_01", 4, 8),
        ("SEAL-PRESS", "Phốt máy ép", "PRESS_01", 5, 6),
        ("ROLLER-CV", "Con lăn băng chuyền", "CONVEYOR_01", 8, 9),
    ]
    for sku, name, dev, qty, lead in rows:
        db.insert(
            "spare_parts",
            {"id": sku, "sku": sku, "name": name, "device_code": dev, "qty": qty, "lead_time_days": lead},
        )


def _shifts(db: FactoryDB, now: float) -> None:
    start = datetime.fromtimestamp(now, tz=timezone.utc).replace(hour=6, minute=0, second=0, microsecond=0)
    crews = [("Ca 1", "Nguyễn A"), ("Ca 2", "Trần B"), ("Ca 3", "Lê C")]
    n = 0
    for d in range(7):
        day = start + timedelta(days=d)
        for i, (crew, sup) in enumerate(crews):
            n += 1
            t0 = day + timedelta(hours=8 * i)
            t1 = t0 + timedelta(hours=8)
            sid = f"SHIFT-{t0.strftime('%Y-%m-%d')}-{i+1:02d}"
            db.insert(
                "shift_schedule",
                {
                    "id": f"SH-{n:03d}",
                    "shift_id": sid,
                    "start_at": t0.timestamp(),
                    "end_at": t1.timestamp(),
                    "crew": crew,
                    "supervisor": sup,
                },
            )


def _orders(db: FactoryDB, now: float) -> None:
    rows = [
        ("PO-4471", "Khung thép A", 400, now + 2 * 3600, 12_000_000, "RUNNING", 1),
        ("PO-4472", "Hộp giảm tốc", 80, now + 86400, 4_000_000, "QUEUED", 0),
        ("PO-4473", "Trục băng chuyền", 20, now + 3 * 86400, 2_500_000, "RUNNING", 0),
        ("PO-4474", "Chi tiết lò", 15, now + 5 * 86400, 8_000_000, "QUEUED", 0),
        ("PO-4475", "Bích áp suất", 60, now + 6 * 3600, 3_000_000, "RUNNING", 1),
    ]
    for code, product, qty, dl, pen, st, urg in rows:
        db.insert(
            "production_orders",
            {
                "id": code,
                "code": code,
                "product": product,
                "qty": qty,
                "deadline": dl,
                "penalty_vnd": pen,
                "status": st,
                "urgent": urg,
            },
        )


def _manuals(db: FactoryDB) -> None:
    docs = [
        (
            "MOTOR_01",
            "ISO 10816 nhóm 2 — rung động",
            "Động cơ 15–75 kW lắp cứng: zone A < 1.4 mm/s RMS, B 1.4–2.8, C 2.8–4.5, D > 4.5. "
            "Đo tại gối đỡ trước và sau, ba trục.",
        ),
        (
            "MOTOR_01",
            "Bảo trì vòng bi MOTOR_01",
            "Thay vòng bi 6205-2RS khi rung zone C kéo dài. Kiểm tra độ căng dây đai A45, võng 10-15 mm.",
        ),
        (
            "GAS_01",
            "An toàn khí lò",
            "Theo dõi tốc độ tăng ppm/phút hơn giá trị tuyệt đối. Trên 5 ppm/min: thông gió. "
            "Trên 10 ppm/min: cân nhắc dừng khu vực lò.",
        ),
        (
            "LINE_01",
            "Sụt áp đường dây",
            "Điện áp danh định 380 V. Cảnh báo khi lệch quá 10%. Dòng cảnh báo 80 A, tới hạn 100 A.",
        ),
        (
            "CONVEYOR_01",
            "Kẹt cơ khí băng chuyền",
            "Tốc độ giảm khi tải không đổi là dấu hiệu kẹt. Đối chiếu dòng MOTOR_01 trên mỗi kg tải.",
        ),
        (
            "PRESS_01",
            "Áp suất lò / máy ép",
            "dP/dt quan trọng hơn bar tuyệt đối. Mất tương quan với PROBE_01 trong 10 phút: nghi ngờ cảm biến.",
        ),
        (
            "PROBE_01",
            "Sốc nhiệt đầu dò",
            "Ramp quá nhanh gây sốc nhiệt. Setpoint vận hành 600–900 °C. Cảnh báo 950 °C.",
        ),
        (
            "LINE_01",
            "Quy trình cô lập điện",
            "Cô lập LINE_01 trước khi sửa MOTOR_01. Khóa LOTO, kiểm tra cầu chì FUSE-32A.",
        ),
    ]
    for i, (dev, title, body) in enumerate(docs, start=1):
        db.insert("manuals", {"id": f"MAN-{i:02d}", "title": title, "device_code": dev, "body": body})
    _ = math.pi
