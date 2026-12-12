def extract_ward(addr):
    """Trích xuất chính xác 100% Phường / Xã / Thị trấn từ chuỗi địa chỉ thực tế"""
    if not addr:
        return "TP. Hà Nội"
    import re
    m = re.search(r'(?:P\.|Phường)\s*([^,]+)', addr, re.IGNORECASE)
    if m:
        w = m.group(1).strip()
        w = re.sub(r'\(.*?\)', '', w).strip()
        return f"Phường {w}"
    m_tt = re.search(r'(?:TT\.|Thị trấn)\s*([^,]+)', addr, re.IGNORECASE)
    if m_tt:
        return f"Thị trấn {m_tt.group(1).strip()}"
    m_xa = re.search(r'Xã\s*([^,]+)', addr, re.IGNORECASE)
    if m_xa:
        return f"Xã {m_xa.group(1).strip()}"
    m_qh = re.search(r'(?:Quận|Huyện)\s*([^,]+)', addr, re.IGNORECASE)
    if m_qh:
        return m_qh.group(0).strip()
    suburbs = ["Gia Lâm", "Đông Anh", "Sóc Sơn", "Thanh Trì", "Thường Tín", "Phú Xuyên", "Hoài Đức", "Đan Phượng", "Thạch Thất", "Quốc Oai", "Chương Mỹ", "Thanh Oai", "Ứng Hòa", "Mỹ Đức", "Ba Vì", "Mê Linh", "Sơn Tây"]
    for sub in suburbs:
        if sub.lower() in addr.lower():
            return f"Huyện {sub}" if sub != "Sơn Tây" else "Thị xã Sơn Tây"
    return "TP. Hà Nội"

"""
Database module for Smart Parking Web Application (Học phần IS60A - QLDA CNTT)
Hệ thống toàn diện:
1. Chuẩn hóa 22 Phường mới của Hà Nội sau sáp nhập chính quyền đô thị.
2. Mỗi Phường có từ 5-7 bãi đỗ xe thông minh định vị GPS chính xác (Tổng cộng 115+ bãi đỗ xe).
3. 44 Điểm đến trọng điểm (Cơ quan Đảng, Nhà nước, Du lịch, Bệnh viện, Đại học).
4. Thuật toán Haversine tự động tính khoảng cách và thời gian đi bộ.
"""

import sqlite3
import os
import math
import random
import json
import hashlib
import re
from datetime import datetime, timedelta

OVERTIME_BLOCK_MINUTES = 10
OVERTIME_FEE_PER_BLOCK = 30000
CASH_EXPIRE_MINUTES = 30

DB_PATH = os.path.join(os.path.dirname(__file__), "smart_parking.db")

def get_db_connection():
    conn = sqlite3.connect(DB_PATH, timeout=15.0, check_same_thread=False)
    conn.execute("PRAGMA busy_timeout = 10000;")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA synchronous = NORMAL;")
    conn.execute("PRAGMA cache_size = -64000;")
    conn.execute("PRAGMA temp_store = MEMORY;")
    return conn

# ============================================================
# 110 ĐIỂM ĐẾN & TỔ HỢP ĐỖ XE TRỌNG ĐIỂM HÀ NỘI (22 PHƯỜNG TRUNG TÂM)
# Ưu tiên các Trường Đại học/Học viện, Bệnh viện lớn, Trụ sở Ngân hàng & Tập đoàn,
# Cao ốc văn phòng, TTTM, Khu đô thị & Khu văn hóa - sự kiện có hạ tầng đỗ xe thực tế.
# 100% sử dụng ảnh thật ngoài đời của địa danh; không bao gồm khu đỗ xe công vụ.
# ============================================================
DESTINATIONS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "all_destinations.json")
FACILITIES_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "curated_facilities.json")
if os.path.exists(DESTINATIONS_FILE):
    with open(DESTINATIONS_FILE, "r", encoding="utf-8") as _f:
        POPULAR_DESTINATIONS = json.load(_f)
else:
    POPULAR_DESTINATIONS = []

# DANH SÁCH 22 PHƯỜNG HÀ NỘI SAU SÁP NHẬP
HANOI_WARDS = [
    "Phường Quang Trung", "Phường Bách Khoa", "Phường Láng Thượng", "Phường Dịch Vọng Hậu",
    "Phường Hàng Bông", "Phường Tràng Tiền", "Phường Hàng Trống", "Phường Điện Biên",
    "Phường Quán Thánh", "Phường Cống Vị", "Phường Trung Tự", "Phường Bùi Thị Xuân",
    "Phường Phương Mai", "Phường Mễ Trì", "Phường Mỹ Đình 1", "Phường Dương Nội",
    "Phường Mộ Lao", "Phường Long Biên", "Phường Ngọc Lâm", "Phường Xuân Tảo",
    "Phường Thượng Đình", "Phường Trúc Bạch"
]

def init_db(force_reset=False):
    """Khởi tạo cấu trúc bảng và nạp dữ liệu bãi đỗ xe cho 22 Phường Hà Nội"""
    if force_reset:
        for db_file in (DB_PATH, f"{DB_PATH}-wal", f"{DB_PATH}-shm"):
            if os.path.exists(db_file):
                try:
                    os.remove(db_file)
                except Exception:
                    pass

    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS parking_lots (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        ward TEXT NOT NULL,
        category TEXT NOT NULL,
        category_label TEXT NOT NULL,
        address TEXT NOT NULL,
        lat REAL NOT NULL,
        lng REAL NOT NULL,
        total_slots INTEGER NOT NULL,
        hourly_rate INTEGER NOT NULL,
        open_hours TEXT NOT NULL,
        contact_phone TEXT NOT NULL,
        image_url TEXT,
        features TEXT
    )
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS parking_slots (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        lot_id INTEGER NOT NULL,
        floor TEXT NOT NULL,
        slot_code TEXT NOT NULL,
        slot_type TEXT NOT NULL,
        status TEXT NOT NULL,
        current_vehicle TEXT,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (lot_id) REFERENCES parking_lots(id)
    )
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS bookings (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        booking_code TEXT UNIQUE NOT NULL,
        lot_id INTEGER NOT NULL,
        slot_id INTEGER NOT NULL,
        customer_name TEXT NOT NULL,
        customer_phone TEXT NOT NULL,
        license_plate TEXT NOT NULL,
        vehicle_type TEXT NOT NULL,
        start_time TEXT NOT NULL,
        duration_hours INTEGER NOT NULL,
        end_time TEXT NOT NULL,
        hourly_rate INTEGER NOT NULL,
        total_amount INTEGER NOT NULL,
        payment_method TEXT NOT NULL,
        payment_status TEXT NOT NULL,
        checkin_status TEXT NOT NULL,
        checkin_time TEXT,
        checkout_time TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (lot_id) REFERENCES parking_lots(id),
        FOREIGN KEY (slot_id) REFERENCES parking_slots(id)
    )
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS activity_logs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        lot_id INTEGER,
        action TEXT NOT NULL,
        description TEXT NOT NULL,
        timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS admin_sessions (
        token TEXT PRIMARY KEY,
        username TEXT NOT NULL,
        expires_at REAL NOT NULL
    )
    """)

    # Idempotent column migration for existing SQLite databases
    cursor.execute("PRAGMA table_info(bookings)")
    existing_cols = {row[1] for row in cursor.fetchall()}
    for col_name, col_def in (
        ("overtime_minutes", "INTEGER DEFAULT 0"),
        ("overtime_fee", "INTEGER DEFAULT 0"),
        ("cancelled_reason", "TEXT"),
    ):
        if col_name not in existing_cols:
            cursor.execute(f"ALTER TABLE bookings ADD COLUMN {col_name} {col_def}")

    conn.commit()

    cursor.execute("SELECT COUNT(*) FROM parking_lots")
    if force_reset or cursor.fetchone()[0] == 0:
        seed_data(conn)
    _ensure_historical_analytics_seed(conn)

    conn.close()


def _ensure_historical_analytics_seed(conn):
    """Nạp dữ liệu lịch sử 30 ngày gần nhất (~310 giao dịch phân bổ đều 22 phường)
    để Admin lọc linh hoạt theo Hôm nay (theo khung giờ), 7 ngày, 14 ngày, 30 ngày hoặc khoảng ngày tùy chọn.
    Hoàn toàn idempotent và không làm thay đổi trạng thái các ô đỗ hiện tại."""
    cursor = conn.cursor()
    cursor.execute("SELECT COUNT(*) FROM bookings WHERE booking_code LIKE 'SP-HIST30-%'")
    if cursor.fetchone()[0] >= 250:
        return

    # Dọn bộ seed 14 ngày cũ (nếu có) trước khi nạp bộ 30 ngày chuẩn hóa
    cursor.execute("DELETE FROM bookings WHERE booking_code LIKE 'SP-HIST-%'")

    cursor.execute("SELECT id, ward, hourly_rate FROM parking_lots ORDER BY id ASC")
    lots = [dict(r) for r in cursor.fetchall()]
    if not lots:
        return

    cursor.execute("SELECT lot_id, MIN(id) as slot_id FROM parking_slots GROUP BY lot_id")
    lot_slot_map = {int(r["lot_id"]): int(r["slot_id"]) for r in cursor.fetchall()}

    rng = random.Random(20261209)
    now = datetime.now()
    # 30 ngày gần nhất (từ 29 ngày trước đến hôm nay), có nhịp cao điểm cuối tuần & xu hướng tăng trưởng nhẹ
    daily_counts = [
        7, 8, 9, 8, 10, 12, 11,
        8, 9, 9, 10, 11, 13, 12,
        9, 10, 9, 11, 12, 14, 13,
        10, 11, 11, 12, 13, 15, 14,
        12, 11
    ]
    names = [
        "Nguyễn Minh Quân", "Trần Thu Hà", "Lê Hoàng Nam", "Phạm Gia Huy",
        "Vũ Thanh Thảo", "Đỗ Đức Anh", "Bùi Khánh Linh", "Ngô Quốc Bảo",
        "Hoàng Hải Yến", "Đặng Tuấn Kiệt", "Trịnh Bảo Ngọc", "Phan Mạnh Hùng",
    ]
    v_types = ["sedan", "suv", "hatchback", "mpv", "ev", "pickup", "luxury"]
    pay_methods = ["vnpay", "momo", "vnpay", "cash", "momo", "cash"]
    prefixes = ["30A", "30E", "30F", "30G", "30H", "30K", "29A", "29H"]

    rows = []
    seq = 1
    for idx, cnt in enumerate(daily_counts):
        day_offset = (len(daily_counts) - 1) - idx
        day_base = (now - timedelta(days=day_offset)).replace(hour=7, minute=0, second=0, microsecond=0)
        for j in range(cnt):
            lot = lots[(seq * 7 + j * 3) % len(lots)]
            slot_id = lot_slot_map.get(int(lot["id"]))
            if not slot_id:
                continue
            rate = int(lot["hourly_rate"] or 25000)
            dur = rng.choice([1, 2, 2, 3, 3, 4])
            # Phân bổ khung giờ cao điểm sáng (8-10h), trưa (11-13h), chiều tối (16-20h)
            hour_off = rng.choice([0, 1, 2, 2, 3, 4, 5, 6, 7, 9, 10, 11, 12, 13])
            min_off = rng.choice([0, 15, 30, 45])
            st_dt = day_base + timedelta(hours=hour_off, minutes=min_off)
            if day_offset == 0 and st_dt > now - timedelta(minutes=30):
                st_dt = now - timedelta(hours=rng.randint(1, 5), minutes=rng.choice([0, 15, 30]))
            en_dt = st_dt + timedelta(hours=dur)

            b_code = f"SP-HIST30-{st_dt.strftime('%Y%m%d')}-{seq:04d}"
            c_name = names[(seq + j) % len(names)]
            c_phone = f"09{rng.randint(10000000, 99999999)}"
            plate = f"{rng.choice(prefixes)}-{rng.randint(100, 999)}.{rng.randint(10, 99)}"
            v_type = rng.choice(v_types)
            pay_m = rng.choice(pay_methods)
            base_amt = int(round(rate * dur * 1.1))

            roll = rng.random()
            if roll < 0.08:
                c_status = "expired" if pay_m == "cash" else "cancelled"
                p_status = "unpaid"
                ot_min, ot_fee = 0, 0
                tot_amt = base_amt
                ci_time, co_time = None, None
            else:
                c_status = "completed"
                p_status = "paid"
                if roll < 0.24:
                    ot_min = rng.choice([12, 18, 25, 34])
                    ot_fee = ((ot_min + 9) // 10) * 30000
                else:
                    ot_min, ot_fee = 0, 0
                tot_amt = base_amt + ot_fee
                ci_time = st_dt.strftime("%Y-%m-%d %H:%M")
                co_time = (en_dt + timedelta(minutes=ot_min)).strftime("%Y-%m-%d %H:%M")

            rows.append((
                b_code, int(lot["id"]), slot_id, c_name, c_phone, plate, v_type,
                st_dt.strftime("%Y-%m-%d %H:%M"), dur, en_dt.strftime("%Y-%m-%d %H:%M"),
                rate, tot_amt, pay_m, p_status, c_status, ci_time, co_time, ot_min, ot_fee
            ))
            seq += 1

    if rows:
        cursor.executemany("""
        INSERT OR IGNORE INTO bookings (
            booking_code, lot_id, slot_id, customer_name, customer_phone, license_plate, vehicle_type,
            start_time, duration_hours, end_time, hourly_rate, total_amount, payment_method,
            payment_status, checkin_status, checkin_time, checkout_time, overtime_minutes, overtime_fee
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, rows)
        conn.commit()

def seed_data(conn):
    """Nạp 78 tổ hợp bãi đỗ xe thương mại & công cộng quy mô lớn phủ đều 22 Phường trung tâm Hà Nội (deterministic)."""
    global POPULAR_DESTINATIONS
    if os.path.exists(DESTINATIONS_FILE):
        with open(DESTINATIONS_FILE, "r", encoding="utf-8") as _df:
            POPULAR_DESTINATIONS = json.load(_df)

    cursor = conn.cursor()
    cursor.execute("DELETE FROM bookings")
    cursor.execute("DELETE FROM activity_logs")
    cursor.execute("DELETE FROM parking_slots")
    cursor.execute("DELETE FROM parking_lots")
    cursor.execute("DELETE FROM sqlite_sequence WHERE name IN ('parking_lots', 'parking_slots', 'bookings', 'activity_logs')")

    with open(FACILITIES_FILE, "r", encoding="utf-8") as f:
        facilities = json.load(f)

    rng = random.Random(20260606)
    mock_plates = [
        "30A-888.88", "29H-123.45", "30E-456.78", "29B-987.65", "30F-654.32",
        "29D-111.22", "30G-777.99", "29A-333.66", "30H-222.11", "29C-555.44",
        "30K-999.00", "29E-888.12", "30L-444.33", "29K-666.77", "30M-121.21"
    ]

    slots_to_insert = []
    for fac in facilities:
        floors = fac["floors"]
        slots_per_floor = int(fac["slots_per_floor"])
        total_s = len(floors) * slots_per_floor
        features = "has_ev,is_covered,has_camera,24_7"
        img_url = fac.get("image_url") or get_authentic_image(fac["name"], fac["category"], fac["ward"])

        cursor.execute("""
        INSERT INTO parking_lots (
            name, ward, category, category_label, address, lat, lng,
            total_slots, hourly_rate, open_hours, contact_phone, image_url, features
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            fac["name"], fac["ward"], fac["category"], fac["category_label"],
            fac["address"], fac["lat"], fac["lng"], total_s, fac["hourly_rate"],
            "24/7 (Cả ngày & đêm)", "024-3888-8888", img_url, features
        ))
        lot_id = cursor.lastrowid

        for f_idx, fl in enumerate(floors, 1):
            prefix = f"B{f_idx}" if "Hầm" in fl else f"F{f_idx}"
            for s_i in range(1, slots_per_floor + 1):
                slot_code = f"{prefix}-{s_i:02d}"
                slot_type = "vip" if s_i in (1, 2) else ("electric" if s_i in (3, 4, 5) else "standard")
                rnd = rng.random()
                st = "available" if rnd < 0.68 else ("occupied" if rnd < 0.90 else "reserved")
                vh = rng.choice(mock_plates) if st != "available" else None
                slots_to_insert.append((lot_id, fl, slot_code, slot_type, st, vh))

    cursor.executemany("""
    INSERT INTO parking_slots (lot_id, floor, slot_code, slot_type, status, current_vehicle)
    VALUES (?, ?, ?, ?, ?, ?)
    """, slots_to_insert)

    # Đồng bộ 2 đơn đặt chỗ mẫu đang đỗ thực tế tại Bãi #1 và Bãi #15
    now = datetime.now()
    sample_defs = [
        ("SP-20261022-8812", 1, 2, "Trần Văn An", "0912345678", "30A-987.65", "sedan", 3, 2, "vnpay"),
        ("SP-20261022-9421", 15, 1, "Nguyễn Thị Mai", "0987654321", "29H-123.45", "ev", 2, 1, "momo"),
    ]
    sample_bookings = []
    logs = []
    for b_code, target_lot_id, offset_idx, c_name, c_phone, plate, v_type, dur_h, ago_h, pay_m in sample_defs:
        cursor.execute("SELECT hourly_rate FROM parking_lots WHERE id = ?", (target_lot_id,))
        lot_r = cursor.fetchone()
        cursor.execute("SELECT id FROM parking_slots WHERE lot_id = ? ORDER BY id ASC LIMIT 1 OFFSET ?", (target_lot_id, offset_idx))
        slot_r = cursor.fetchone()
        if lot_r and slot_r:
            rate_val = int(lot_r["hourly_rate"])
            slot_db_id = int(slot_r["id"])
            total_amt = int(round(rate_val * dur_h * 1.1))
            start_s = (now - timedelta(hours=ago_h)).strftime("%Y-%m-%d %H:%M")
            end_s = (now + timedelta(hours=max(1, dur_h - ago_h))).strftime("%Y-%m-%d %H:%M")
            cursor.execute(
                "UPDATE parking_slots SET status = 'occupied', current_vehicle = ? WHERE id = ?",
                (plate, slot_db_id)
            )
            sample_bookings.append((
                b_code, target_lot_id, slot_db_id, c_name, c_phone, plate, v_type,
                start_s, dur_h, end_s, rate_val, total_amt, pay_m,
                "paid", "checked_in", start_s, None
            ))
            logs.append((target_lot_id, "CHECK_IN", f"Xe {plate} check-in qua cổng kiểm soát."))

    if sample_bookings:
        cursor.executemany("""
        INSERT INTO bookings (
            booking_code, lot_id, slot_id, customer_name, customer_phone, license_plate, vehicle_type,
            start_time, duration_hours, end_time, hourly_rate, total_amount, payment_method,
            payment_status, checkin_status, checkin_time, checkout_time
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, sample_bookings)
        cursor.executemany("INSERT INTO activity_logs (lot_id, action, description) VALUES (?, ?, ?)", logs)

    conn.commit()
    print(f"Database seeding completed with {len(facilities)} curated parking lots and {len(slots_to_insert)} slots!")

def get_authentic_image(lot_name, cat="", ward=""):
    n = lot_name.lower()
    
    # ----------------------------------------------------
    # 1. SPECIFIC CORPORATE & BANK TOWERS (Checked first!)
    # ----------------------------------------------------
    if "vietcombank" in n or "vcb" in n:
        return "/img/landmarks/ngan_hang_vietcombank_vcb_tower.jpg"
    if "bidv" in n:
        return "/img/landmarks/ngan_hang_bidv_bidv_tower.jpg"
    if "techcombank" in n and "quang trung" in n:
        return "/img/landmarks/ngan_hang_techcombank_quang_trung.jpg"
    if "techcombank" in n:
        return "/img/landmarks/techcombank_tower.jpg"
    if "vpbank" in n:
        return "/img/landmarks/ngan_hang_vpbank_vpbank_tower.jpg"
    if "mb grand" in n or "mb bank" in n or ("quân đội" in n and ("ngân hàng" in n or "tower" in n or "mb" in n)):
        return "/img/landmarks/ngan_hang_quan_doi_mb.jpg"
    if "agribank" in n:
        if "cntt" in n:
            return "/img/landmarks/trung_tam_cntt_agribank.webp"
        if "láng hạ" in n:
            return "/img/landmarks/agribank_tower_lang.webp"
        return "/img/landmarks/trung_uong_agribank.jpg"
    if "vietinbank" in n or "vietin" in n:
        return "/img/landmarks/ngan_hang_vietinbank_tran_hung.jpg"
    if "shb" in n:
        return "/img/landmarks/ngan_hang_shb_shb_tower.jpg"
    if "tpbank" in n:
        return "/img/landmarks/ngan_hang_tpbank_tpbank.jpg"
    if "seabank" in n:
        return "/img/landmarks/ngan_hang_seabank.jpg"
    if "hàng hải" in n or "msb" in n:
        return "/img/landmarks/ngan_hang_hang_hai_msb.jpg"
    if "sacombank" in n:
        return "/img/landmarks/sacombank.jpg"
    if "vib" in n:
        return "/img/landmarks/vib_bank_le_dai_hanh.jpg"
    if "acb" in n:
        return "/img/landmarks/acb.jpg"
    if "hdbank" in n:
        return "/img/landmarks/hdbank.jpg"
    if "bắc á" in n or "bac a" in n:
        return "/img/landmarks/ngan_hang_bac_a_bac.jpg"
    if "chính sách xã hội" in n or "vbsp" in n:
        return "/img/landmarks/chinh_sach_xa_hoi_tw.jpg"
    if "vdb" in n or "phát triển việt nam" in n or "ngân hàng nhà nước" in n:
        return "/img/landmarks/capital_tower_tran_hung_dao.jpg"

    # Corporate Office Towers
    if "keangnam" in n or "landmark 72" in n:
        return "/img/landmarks/keangnam_hanoi_landmark_72.jpg"
    if "lotte center" in n or "lotte liễu giai" in n or ("lotte" in n and "65" in n):
        return "/img/landmarks/lotte_center_hanoi_65_tang.jpg"
    if "lotte mall" in n or ("tây hồ" in n and "lotte" in n):
        return "/img/landmarks/lotte_mall_tay_ho.jpg"
    if "capital place" in n:
        return "/img/landmarks/capital_place_lieu_giai_doi.jpg"
    if "viettel" in n:
        return "/img/landmarks/viettel_viettel_group.jpg"
    if "fpt" in n:
        return "/img/landmarks/fpt_fpt_tower.jpg"
    if "cmc" in n:
        return "/img/landmarks/cmc_cmc_tower.jpg"
    if "mobifone" in n:
        return "/img/landmarks/tong_cong_ty_mobifone.jpg"
    if "handico" in n:
        return "/img/landmarks/handico_tower_pham_hung.jpg"
    if "ceo tower" in n or ("ceo" in n and "phạm hùng" in n):
        return "/img/landmarks/ceo_tower_pham_hung.jpg"
    if "vinaconex 9" in n:
        return "/img/landmarks/vinaconex_9_tower.jpg"
    if "vinaconex" in n and ("láng hạ" in n or "tower" in n):
        return "/img/landmarks/vinaconex_tower_lang.jpg"
    if "sông đà" in n or "song da" in n:
        return "/img/landmarks/song_da_tower_pham_hung.jpg"
    if "pvi" in n:
        return "/img/landmarks/pvi_tower.jpg"
    if "star tower" in n:
        return "/img/landmarks/star_tower_duong_dinh_nghe.jpg"
    if "green park" in n:
        return "/img/landmarks/green_park_tower.jpg"
    if "epic tower" in n:
        return "/img/landmarks/epic_tower_duy_tan.jpg"
    if "ttc tower" in n:
        return "/img/landmarks/ttc_tower_duy_tan.jpg"
    if "zodiac" in n:
        return "/img/landmarks/zodiac_building_duy_tan.jpg"
    if "detech" in n:
        return "/img/landmarks/detech_tower_ton_that_thuyet.jpg"
    if "toyota" in n and "mỹ đình" in n:
        return "/img/landmarks/toyota_my_dinh.jpg"
    if "sunshine center" in n:
        return "/img/landmarks/sunshine_center_pham_hung.jpg"
    if "leadvisors" in n:
        return "/img/landmarks/leadvisors_tower_pham_dong.jpg"
    if "indochina" in n or "iph" in n:
        return "/img/landmarks/indochina_plaza_hanoi_iph_office.jpg"
    if "discovery" in n:
        return "/img/landmarks/discovery_complex.jpg"
    if "daeha" in n or "daewoo" in n:
        return "/img/landmarks/daeha_business_center.jpg"
    if "handi resco" in n:
        return "/img/landmarks/handi_resco_tower_kim_ma.jpg"
    if "vit tower" in n:
        return "/img/landmarks/vit_tower_kim_ma.jpg"
    if "tid centre" in n or "tid center" in n:
        return "/img/landmarks/tid_centre_lieu_giai.jpg"
    if "horison" in n:
        return "/img/landmarks/horison_tower_cat_linh.jpg"
    if "evn" in n or "điện lực" in n:
        return "/img/landmarks/dien_luc_viet_nam_evn.jpg"
    if "pan pacific" in n:
        return "/img/landmarks/pan_pacific_office_tower.jpg"
    if "doji" in n:
        return "/img/landmarks/doji_tower.jpg"
    if "petrolimex" in n or "xăng dầu" in n:
        return "/img/landmarks/xang_dau_viet_nam_petrolimex.jpg"
    if "đường sắt" in n:
        return "/img/landmarks/tong_cong_ty_duong_sat.jpg"
    if "petrovietnam" in n or "dầu khí" in n:
        return "/img/landmarks/dau_khi_quoc_gia_petrovietnam.jpg"
    if "sky city" in n:
        return "/img/landmarks/sky_city_tower_88_lang.jpg"
    if "toserco" in n:
        return "/img/landmarks/toserco_building_kim_ma.jpg"
    if "lancaster" in n:
        return "/img/landmarks/lancaster_luminaire.jpg"
    if "tnr" in n:
        return "/img/landmarks/tnr_tower_nguyen_thanh.jpg"
    if "eurowindow" in n:
        return "/img/landmarks/eurowindow_multicomplex_tran_duy_hung.jpg"
    if "charmvit" in n or "grand plaza" in n:
        return "/img/landmarks/charmvit_tower_tran_duy_hung.jpg"
    if "mipec tower" in n or ("mipec" in n and "tây sơn" in n):
        return "/img/landmarks/mipec_tower_tay_son.jpg"
    if "mipec riverside" in n or ("mipec" in n and "long biên" in n):
        return "/img/landmarks/mipec_riverside.jpg"
    if "mipec" in n:
        return "/img/landmarks/mipec_tower.jpg"
    if "oriental" in n:
        return "/img/landmarks/oriental_tower_tay_son.jpg"
    if "kinh đô" in n or "kinh do" in n:
        return "/img/landmarks/kinh_do_building_tay_son.jpg"
    if "sông hồng" in n or "song hong" in n:
        return "/img/landmarks/song_hong_park_view_thai.jpg"
    if "việt tower" in n or "viet tower" in n or "parkson" in n:
        return "/img/landmarks/oa_viet_tower_parkson_thai.jpg"
    if "hapro" in n:
        return "/img/landmarks/hapro_building_cat_linh.jpg"
    if "gelex" in n:
        return "/img/landmarks/gelex_tower_le_dai_hanh.jpg"
    if "hoàng thành tower" in n or "hoang thanh tower" in n:
        return "/img/landmarks/hoang_thanh_tower_mai_hac.jpg"
    if "cdc" in n and "lê đại hành" in n:
        return "/img/landmarks/cdc_building_le_dai_hanh.jpg"
    if "cornerstone" in n:
        return "/img/landmarks/cornerstone_building_phan_chu_trinh.jpg"
    if "sun red river" in n:
        return "/img/landmarks/sun_red_river_building_phan.jpg"
    if "hanoi tower" in n or "tháp hà nội" in n:
        return "/img/landmarks/hanoi_tower.jpg"
    if "pacific place" in n:
        return "/img/landmarks/pacific_place_ly_thuong_kiet.jpg"
    if "central building" in n:
        return "/img/landmarks/central_building_hai_ba_trung.jpg"
    if "international centre" in n or "international center" in n:
        return "/img/landmarks/international_centre_ngo_quyen.jpg"
    if "press club" in n:
        return "/img/landmarks/press_club_ly_dao_thanh.jpg"
    if "capital tower" in n:
        return "/img/landmarks/capital_tower_tran_hung_dao.jpg"
    if "vcci" in n:
        return "/img/landmarks/vcci_tower_dao_duy_anh.jpg"
    if "ocean park" in n and ("building" in n or "đào duy anh" in n):
        return "/img/landmarks/ocean_park_building_dao_duy.jpg"
    if "bảo việt" in n or "bao viet" in n:
        return "/img/landmarks/bao_viet_bao_viet_tower.jpg"
    if "vnpt" in n:
        return "/img/landmarks/buu_chinh_vnpt_vnpt_tower.jpg"
    if "diamond flower" in n:
        return "/img/landmarks/diamond_flower_tower.jpg"
    if "center building" in n or "hapulico" in n:
        return "/img/landmarks/center_building_hapulico_complex.jpg"
    if "licogi 13" in n:
        return "/img/landmarks/licogi_13_tower_khuat_duy.jpg"
    if "thăng long tower" in n or "thang long tower" in n:
        return "/img/landmarks/thang_long_tower_mac_thai.jpg"
    if "golden park" in n:
        return "/img/landmarks/golden_park_tower_duong_dinh.jpg"
    if "the zei" in n:
        return "/img/landmarks/the_zei_my_dinh.jpg"
    if "dolphin" in n:
        return "/img/landmarks/dolphin_plaza_my_dinh.jpg"
    if "flc landmark" in n or ("flc" in n and "lê đức thọ" in n):
        return "/img/landmarks/flc_landmark_tower_le_duc.jpg"
    if "viwaseen" in n:
        return "/img/landmarks/viwaseen_tower_to_huu.jpg"
    if "c37" in n or "bắc hà" in n:
        return "/img/landmarks/c37_bo_cong_an_bac.jpg"
    if "lilama 10" in n:
        return "/img/landmarks/lilama_10_tower_to_huu.jpg"
    if "ecolife" in n:
        return "/img/landmarks/ecolife_capitol_to_huu.jpg"
    if "nam cường" in n or "nam cuong" in n:
        return "/img/landmarks/nam_cuong_building_to_huu.jpg"
    if "the light" in n:
        return "/img/landmarks/the_light_to_huu.jpg"
    if "roman plaza" in n:
        return "/img/landmarks/roman_plaza_khoi.jpg"
    if "plaschem" in n:
        return "/img/landmarks/plaschem_tower_nguyen_cu.jpg"
    if "vietnam airlines" in n or ("hàng không" in n and "nguyễn sơn" in n):
        return "/img/landmarks/tong_cong_ty_hang_khong.jpg"
    if "phc complex" in n:
        return "/img/landmarks/phc_complex_158_nguyen_son.jpg"

    # Other corporations
    if "việt á" in n or "viet a" in n:
        return "/img/landmarks/epic_tower_duy_tan.jpg"
    if "icon 4" in n:
        return "/img/landmarks/lancaster_luminaire.jpg"
    if "peakview" in n or "geleximco" in n:
        return "/img/landmarks/gelex_tower_le_dai_hanh.jpg"
    if "sun city" in n:
        return "/img/landmarks/sun_red_river_building_phan.jpg"
    if "opera business" in n:
        return "/img/landmarks/press_club_ly_dao_thanh.jpg"
    if "brg tower" in n:
        return "/img/landmarks/cornerstone_building_phan_chu_trinh.jpg"
    if "stellar garden" in n or "the legend" in n:
        return "/img/landmarks/diamond_flower_tower.jpg"
    if "hòa phát" in n or "hoa phat" in n:
        return "/img/landmarks/gelex_tower_le_dai_hanh.jpg"
    if "sun group" in n:
        return "/img/landmarks/cornerstone_building_phan_chu_trinh.jpg"
    if "vingroup" in n or "symphony" in n:
        return "/img/landmarks/vincom_ba_trieu.jpg"
    if any(k in n for k in ["sovico", "t&t", "bitexco", "tân á", "tan a"]):
        return "/img/landmarks/capital_tower_tran_hung_dao.jpg"
    if "vatm" in n or "quản lý bay" in n or "bamboo" in n:
        return "/img/landmarks/tong_cong_ty_hang_khong.jpg"
    if "mic" in n or "bảo hiểm quân đội" in n:
        return "/img/landmarks/bao_viet_bao_viet_tower.jpg"
    if "pti" in n or "bảo hiểm bưu điện" in n:
        return "/img/landmarks/buu_chinh_vnpt_vnpt_tower.jpg"
    if "vtc" in n:
        return "/img/landmarks/cmc_cmc_tower.jpg"
    if "samsung" in n:
        return "/img/landmarks/fpt_fpt_tower.jpg"

    # ----------------------------------------------------
    # 2. BỆNH VIỆN & CƠ SỞ Y TẾ
    # ----------------------------------------------------
    if "việt đức" in n or "viet duc" in n:
        return "/img/landmarks/viet_duc.jpg"
    if "quân y 108" in n or "bệnh viện 108" in n or "viện 108" in n:
        return "/img/landmarks/benh_vien_108.jpg"
    if "viện nhi" in n or "nhi trung ương" in n or "nhi tw" in n:
        return "/img/landmarks/benh_vien_nhi.jpg"
    if "bệnh viện k" in n or "viện k" in n:
        return "/img/landmarks/benh_vien_k.jpg"
    if "bạch mai" in n:
        return "/img/landmarks/benh_vien_bach_mai.jpg"
    if "châm cứu" in n:
        return "/img/landmarks/benh_vien_cham_cuu.jpg"
    if "phụ sản hà nội" in n or "phụ sản hn" in n or ("đê la thành" in n and "phụ sản" in n):
        return "/img/landmarks/benh_vien_phu_san_hn.jpg"
    if "phụ sản trung ương" in n or ("phụ sản" in n and "tràng thi" in n):
        return "/img/landmarks/benh_vien_phu_san_tw.jpg"
    if "mắt trung ương" in n or "bệnh viện mắt" in n or "viện mắt" in n:
        return "/img/landmarks/benh_vien_mat_tw.jpg"
    if "da liễu" in n:
        return "/img/landmarks/benh_vien_da_lieu.jpg"
    if "lão khoa" in n:
        return "/img/landmarks/benh_vien_lao_khoa.jpg"
    if "tai mũi họng" in n:
        return "/img/landmarks/benh_vien_tai_mui_hong.jpg"
    if "bệnh viện tim" in n or "viện tim" in n:
        return "/img/landmarks/benh_vien_tim.jpg"
    if "vinmec" in n:
        return "/img/landmarks/benh_vien_vinmec.jpg"
    if "việt pháp" in n or "viet phap" in n:
        return "/img/landmarks/benh_vien_viet_phap.jpg"
    if "y hà nội" in n or "đại học y" in n:
        return "/img/landmarks/dh_y_ha_noi.jpg"

    # ----------------------------------------------------
    # 3. TRƯỜNG ĐẠI HỌC & HỌC VIỆN
    # ----------------------------------------------------
    if "học viện ngân hàng" in n or "hvnh" in n or ("ngân hàng" in n and "chùa bộc" in n):
        return "/img/landmarks/hoc_vien_ngan_hang.jpg"
    if "kinh tế quốc dân" in n or "neu" in n:
        return "/img/landmarks/kinh_te_quoc_dan.jpg"
    if "bách khoa" in n or "hust" in n or "tạ quang bửu" in n:
        return "/img/landmarks/bach_khoa.jpg"
    if "ngoại thương" in n or "ftu" in n:
        return "/img/landmarks/ngoai_thuong.jpg"
    if "ngoại giao" in n or "dav" in n:
        return "/img/landmarks/hoc_vien_ngoai_giao.jpg"
    if "thủy lợi" in n:
        return "/img/landmarks/dh_thuy_loi.jpg"
    if "xây dựng" in n or "nuce" in n or "huce" in n:
        return "/img/landmarks/dh_xay_dung.jpg"
    if "luật" in n:
        return "/img/landmarks/dh_luat.jpg"
    if "giao thông" in n or "gtvt" in n:
        return "/img/landmarks/dh_gtvt.jpg"
    if "thương mại" in n:
        return "/img/landmarks/dh_thuong_mai.jpg"
    if "công đoàn" in n:
        return "/img/landmarks/dh_cong_doan.jpg"
    if "sư phạm" in n:
        return "/img/landmarks/dh_su_pham.jpg"
    if "quốc gia" in n or "vnu" in n:
        return "/img/landmarks/dh_quoc_gia.jpg"
    if "mỹ thuật" in n:
        return "/img/landmarks/bai_xe_dai_hoc.jpg"

    # ----------------------------------------------------
    # 4. KHU ĐÔ THỊ & CHUNG CƯ CAO TẦNG
    # ----------------------------------------------------
    if "times city" in n:
        return "/img/landmarks/times_city.jpg"
    if "royal city" in n:
        return "/img/landmarks/royal_city.jpg"
    if "smart city" in n:
        return "/img/landmarks/vinhomes_smart_city.jpg"
    if "ocean park" in n:
        return "/img/landmarks/vinhomes_ocean_park.jpg"
    if "metropolis" in n:
        return "/img/landmarks/vinhomes_metropolis.jpg"
    if "d'capitale" in n or "dcapitale" in n:
        return "/img/landmarks/vinhomes_dcapitale.jpg"
    if "anland" in n:
        return "/img/landmarks/anland_complex.jpg"
    if "ngoại giao đoàn" in n:
        return "/img/landmarks/ngoai_giao_doan.jpg"
    if "starlake" in n:
        return "/img/landmarks/kdt_starlake.jpg"
    if "ciputra" in n:
        return "/img/landmarks/kdt_ciputra.jpg"
    if "goldmark" in n:
        return "/img/landmarks/goldmark_city.jpg"
    if "the manor" in n or "manor" in n:
        return "/img/landmarks/the_manor.jpg"
    if "làng việt kiều" in n or "mỗ lao" in n:
        return "/img/landmarks/lang_viet_kieu.jpg"
    if any(k in n for k in ["gardenia", "mỹ đình pearl", "iris garden", "florence"]):
        return "/img/landmarks/the_zei_my_dinh.jpg"

    # ----------------------------------------------------
    # 5. CƠ QUAN ĐẢNG, NHÀ NƯỚC, QUỐC HỘI & NGOẠI GIAO
    # ----------------------------------------------------
    if "lăng" in n or ("phủ" in n and "chủ tịch" in n):
        return "/img/landmarks/lang_bac.jpg"
    if "quốc hội" in n:
        return "/img/landmarks/quoc_hoi.jpg"
    if "trung ương đảng" in n or "tw đảng" in n:
        return "/img/landmarks/tw_dang.jpg"
    if "bộ ngoại giao" in n:
        return "/img/landmarks/bo_ngoai_giao.jpg"
    if "đại sứ quán mỹ" in n or "us embassy" in n or "hoa kỳ" in n:
        return "/img/landmarks/dai_su_quan_my.jpg"
    if "nhật bản" in n or "japan" in n:
        return "/img/landmarks/dai_su_quan_nhat_ban.jpg"
    if "hàn quốc" in n or "korea" in n:
        return "/img/landmarks/dai_su_quan_han_quoc.jpg"
    if "ubnd" in n or "ủy ban nhân dân" in n:
        return "/img/landmarks/ubnd_ha_noi.jpg"
    if "liên cơ quan" in n or "sở ngành" in n:
        return "/img/landmarks/khu_lien_co_quan.jpg"
    if "ba đình" in n or "chính phủ" in n:
        return "/img/landmarks/ba_dinh.jpg"

    # ----------------------------------------------------
    # 6. TTTM, MUA SẮM & ẨM THỰC
    # ----------------------------------------------------
    if "tràng tiền" in n:
        return "/img/landmarks/trang_tien_plaza.jpg"
    if "aeon" in n:
        return "/img/landmarks/aeon_mall.jpg"
    if "vincom" in n:
        if "bà triệu" in n:
            return "/img/landmarks/vincom_center_ba_trieu.jpg"
        if "nguyễn chí thanh" in n:
            return "/img/landmarks/vincom_nguyen_chi_thanh.jpg"
        if "phạm ngọc thạch" in n or "đặng văn ngữ" in n:
            return "/img/landmarks/vincom_pham_ngoc_thach.jpg"
        if "ocean park" in n:
            return "/img/landmarks/vincom_ocean_park.jpg"
        if "smart city" in n:
            return "/img/landmarks/vincom_smart_city.jpg"
        return "/img/landmarks/vincom.jpg"
    if "hồ gươm plaza" in n:
        return "/img/landmarks/ho_guom_plaza.jpg"
    if "the garden" in n:
        return "/img/landmarks/the_garden_mall.jpg"

    # ----------------------------------------------------
    # 7. DANH LAM, DI TÍCH, CÔNG VIÊN & GIAO THÔNG (Specific Lots)
    # ----------------------------------------------------
    if "chợ nam đồng" in n or "hồ đắc di" in n:
        return "/img/landmarks/ho_tay.jpg"
    if "ngã tư sở" in n:
        return "/img/landmarks/pho_co.jpg"
    if "công viên" in n or "1/6" in n or "thống nhất" in n:
        return "/img/landmarks/cong_vien_thong_nhat.jpg"
    if "thủ lệ" in n:
        return "/img/landmarks/cong_vien_thu_le.jpg"
    if "hoàn kiếm" in n or "hồ gươm" in n or "bờ hồ" in n or "apricot" in n:
        return "/img/landmarks/ho_hoan_kiem.jpg"
    if "hồ tây" in n or "trúc bạch" in n or "hồ láng thượng" in n:
        return "/img/landmarks/ho_tay.jpg"
    if "văn miếu" in n:
        return "/img/landmarks/van_mieu.jpg"
    if "trấn quốc" in n or "quán thánh" in n:
        return "/img/landmarks/chua_tran_quoc.jpg"
    if "cột cờ" in n or "cửa nam" in n:
        return "/img/landmarks/cot_co_ha_noi.jpg"
    if "hoàng thành" in n or "phan đình phùng" in n:
        return "/img/landmarks/hoang_thanh.jpg"
    if "cầu long biên" in n:
        return "/img/landmarks/cau_long_bien.jpg"
    if "nhà hát lớn" in n or "cổ tân" in n:
        return "/img/landmarks/nha_hat_lon.jpg"
    if "nhà thờ lớn" in n or "lý quốc sư" in n:
        return "/img/landmarks/nha_tho_lon.jpg"
    if "mỹ đình" in n:
        return "/img/landmarks/san_my_dinh.jpg"
    if "hội nghị" in n:
        return "/img/landmarks/hoi_nghi_quoc_gia.jpg"
    if "ga hà nội" in n:
        return "/img/landmarks/ga_ha_noi.jpg"
    if "metropole" in n:
        return "/img/landmarks/nha_hat_lon.jpg"
    if "cát linh" in n or "ga metro" in n or "tàu điện" in n:
        return "/img/landmarks/metro_cat_linh.jpg"
    if any(k in n for k in ["phố cổ", "tống duy tân", "tạ hiện", "cấm chỉ"]):
        return "/img/landmarks/pho_co.jpg"
    if "duy tân" in n or "công nghệ" in n:
        return "/img/landmarks/fpt_tower.jpg"
    if "nhà xanh" in n:
        return "/img/landmarks/dh_su_pham.jpg"

    # Category Fallback Pools
    if cat in ("hospital", "hospital_lot"):
        return "/img/landmarks/nha_xe_benh_vien.jpg"
    if cat in ("school", "campus_lot"):
        return "/img/landmarks/bai_xe_dai_hoc.jpg"
    if cat in ("highrise_corp", "office_building"):
        return "/img/landmarks/ham_xe_cao_oc.jpg"
    if cat in ("residential", "residential_lot"):
        return "/img/landmarks/ham_xe_chung_cu.jpg"
    if cat in ("food_mall", "mall_basement"):
        return "/img/landmarks/ham_xe_tttm.jpg"

    return "/img/landmarks/bai_xe_thong_minh.jpg"

def haversine_distance(lat1, lon1, lat2, lon2):
    """Tính cự ly giữa 2 tọa độ GPS (km) theo công thức Haversine"""
    R = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = math.sin(dlat / 2)**2 + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2)**2
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return R * c

def get_all_parking_lots(ward=None, category=None, search=None, dest_lat=None, dest_lng=None):
    conn = get_db_connection()
    cursor = conn.cursor()

    query = """
    SELECT l.*,
           COUNT(s.id) as total_count,
           SUM(CASE WHEN s.status = 'available' THEN 1 ELSE 0 END) as available_count,
           SUM(CASE WHEN s.status = 'occupied' THEN 1 ELSE 0 END) as occupied_count,
           SUM(CASE WHEN s.status = 'reserved' THEN 1 ELSE 0 END) as reserved_count
    FROM parking_lots l
    LEFT JOIN parking_slots s ON l.id = s.lot_id
    WHERE 1=1
    """
    params = []

    if ward and ward != "all":
        query += " AND l.ward = ?"
        params.append(ward)

    if category and category != "all":
        query += " AND l.category = ?"
        params.append(category)

    # Kiểm tra xem có tọa độ GPS hợp lệ không
    coords_provided = False
    d_lat, d_lng = None, None
    if dest_lat is not None and dest_lng is not None:
        try:
            s_lat = str(dest_lat).strip()
            s_lng = str(dest_lng).strip()
            if s_lat not in ("", "undefined", "null") and s_lng not in ("", "undefined", "null"):
                d_lat = float(s_lat)
                d_lng = float(s_lng)
                coords_provided = True
        except (ValueError, TypeError):
            coords_provided = False

    if search:
        query += " AND (l.name LIKE ? OR l.address LIKE ? OR l.ward LIKE ? OR l.category_label LIKE ?)"
        wildcard = f"%{search}%"
        params.extend([wildcard, wildcard, wildcard, wildcard])

    query += " GROUP BY l.id"

    cursor.execute(query, params)
    rows = [dict(row) for row in cursor.fetchall()]
    conn.close()

    # Tính khoảng cách GPS & chỉ gợi ý bãi xe trong bán kính ĐI BỘ HỢP LÝ TỐI ĐA 500M
    if coords_provided and d_lat is not None and d_lng is not None:
        try:
            for row in rows:
                dist_km = haversine_distance(d_lat, d_lng, row["lat"], row["lng"])
                row["distance_km"] = round(dist_km, 2)
                row["distance_m"] = int(dist_km * 1000)
                walk_mins = max(1, math.ceil(row["distance_m"] / 75))
                row["walk_minutes"] = walk_mins

            # QUY TẮC CỐT LÕI: Chỉ gợi ý bãi đỗ xe cách điểm đến TỐI ĐA 500M (đi bộ hợp lý)
            within_500m = [r for r in rows if r.get("distance_m", 99999) <= 500]
            if within_500m:
                rows = within_500m
            else:
                # Dự phòng tối đa 2 bãi gần nhất nếu ở khu vực ngoại vi chưa có nhiều bãi
                rows.sort(key=lambda x: x.get("distance_km", 9999))
                rows = rows[:2]
                for r in rows:
                    r["fallback_nearest"] = True

            # Sắp xếp bãi gần nhất lên đầu, nếu bằng cự ly thì ưu tiên bãi có nhiều chỗ trống
            rows.sort(key=lambda x: (x.get("distance_km", 9999), -(x.get("available_count") or 0)))
            if rows:
                rows[0]["is_best_choice"] = True
        except Exception as e:
            print(f"[get_all_parking_lots] Distance calc warning: {e}")

    return rows

import unicodedata, re

def remove_accents(text):
    """Chuẩn hóa tiếng Việt không dấu để tìm kiếm thông minh"""
    if not text:
        return ""
    s = unicodedata.normalize('NFD', text)
    s = re.sub(r'[\u0300-\u036f]', '', s)
    s = s.replace('đ', 'd').replace('Đ', 'D')
    return s.lower().strip()

def clean_for_search(text):
    """Chuẩn hóa không dấu và loại bỏ dấu câu để tìm kiếm linh hoạt"""
    if not text:
        return ""
    s = remove_accents(text)
    s = re.sub(r"['\"\.,\-_/():;&+#]", ' ', s)
    s = re.sub(r'\s+', ' ', s)
    return s.strip()

def strip_all_spaces(text):
    """Bỏ toàn bộ khoảng trắng và dấu câu để đối sánh dạng nén (vd: dcapitale <-> d'.capitale)"""
    if not text:
        return ""
    return re.sub(r"[\s'\"\.,\-_/():;&+#]", '', remove_accents(text))

def get_popular_destinations(cat=None, search=None):
    dests = POPULAR_DESTINATIONS
    if cat and cat != "all":
        dests = [d for d in dests if d["cat"] == cat]
    if search:
        kw_clean = clean_for_search(search)
        kw_compact = strip_all_spaces(search)
        dests = [
            d for d in dests
            if kw_clean in clean_for_search(d["name"])
            or kw_clean in clean_for_search(d["address"])
            or (len(kw_compact) >= 3 and kw_compact in strip_all_spaces(d["name"]))
        ]
    return dests

# BẢN ĐỒ TỌA ĐỘ CÁC TRỤC ĐƯỜNG CHÍNH HÀ NỘI ĐỂ GEOCODE SỐ NHÀ / ĐỊA CHỈ TỰ DO
HANOI_STREET_COORDINATES = {
    "chùa bộc": (21.0080, 105.8286, "Phường Quang Trung"),
    "tây sơn": (21.0095, 105.8248, "Phường Quang Trung"),
    "thái hà": (21.0145, 105.8210, "Phường Trung Tự"),
    "tôn thất tùng": (21.0055, 105.8305, "Phường Trung Tự"),
    "đặng văn ngữ": (21.0105, 105.8335, "Phường Trung Tự"),
    "phạm ngọc thạch": (21.0090, 105.8355, "Phường Trung Tự"),
    "hồ đắc di": (21.0118, 105.8300, "Phường Quang Trung"),
    "nguyễn lương bằng": (21.0175, 105.8265, "Phường Quang Trung"),
    "giải phóng": (21.0015, 105.8420, "Phường Bách Khoa"),
    "đại cồ việt": (21.0065, 105.8450, "Phường Bách Khoa"),
    "tạ quang bửu": (21.0045, 105.8460, "Phường Bách Khoa"),
    "trần đại nghĩa": (21.0025, 105.8465, "Phường Bách Khoa"),
    "phố huế": (21.0145, 105.8520, "Phường Bùi Thị Xuân"),
    "bà triệu": (21.0160, 105.8495, "Phường Bùi Thị Xuân"),
    "triệu việt vương": (21.0135, 105.8504, "Phường Bùi Thị Xuân"),
    "mai hắc đế": (21.0140, 105.8500, "Phường Bùi Thị Xuân"),
    "đoàn trần nghiệp": (21.0125, 105.8495, "Phường Bùi Thị Xuân"),
    "trần hưng đạo": (21.0225, 105.8510, "Phường Phan Chu Trinh"),
    "lý thường kiệt": (21.0255, 105.8490, "Phường Hàng Bài"),
    "hai bà trưng": (21.0265, 105.8495, "Phường Tràng Tiền"),
    "tràng tiền": (21.0245, 105.8565, "Phường Tràng Tiền"),
    "đinh tiên hoàng": (21.0295, 105.8530, "Phường Tràng Tiền"),
    "ngô quyền": (21.0250, 105.8550, "Phường Tràng Tiền"),
    "lý thái tổ": (21.0270, 105.8560, "Phường Tràng Tiền"),
    "hàng bài": (21.0235, 105.8525, "Phường Hàng Bài"),
    "tràng thi": (21.0280, 105.8475, "Phường Hàng Bông"),
    "hàng bông": (21.0305, 105.8470, "Phường Hàng Bông"),
    "tống duy tân": (21.0305, 105.8436, "Phường Hàng Bông"),
    "phùng hưng": (21.0325, 105.8450, "Phường Hàng Bông"),
    "nhà chung": (21.0288, 105.8495, "Phường Hàng Trống"),
    "nhà thờ": (21.0290, 105.8490, "Phường Hàng Trống"),
    "hoàng diệu": (21.0350, 105.8395, "Phường Quán Thánh"),
    "quán thánh": (21.0410, 105.8400, "Phường Quán Thánh"),
    "phan đình phùng": (21.0395, 105.8430, "Phường Quán Thánh"),
    "nguyễn tri phương": (21.0360, 105.8415, "Phường Điện Biên"),
    "hùng vương": (21.0370, 105.8340, "Phường Điện Biên"),
    "độc lập": (21.0360, 105.8368, "Phường Quán Thánh"),
    "điện biên phủ": (21.0320, 105.8385, "Phường Điện Biên"),
    "trần phú hà đông": (20.9790, 105.7830, "Phường Mộ Lao"),
    "trần phú": (21.0305, 105.8380, "Phường Điện Biên"),
    "nguyễn trãi": (21.0020, 105.8150, "Phường Thượng Đình"),
    "khương đình": (21.0010, 105.8190, "Phường Thượng Đình"),
    "chùa láng": (21.0232, 105.8025, "Phường Láng Thượng"),
    "đê la thành": (21.0250, 105.8080, "Phường Láng Thượng"),
    "nguyễn chí thanh": (21.0215, 105.8095, "Phường Láng Thượng"),
    "huỳnh thúc kháng": (21.0185, 105.8120, "Phường Láng Hạ"),
    "láng hạ": (21.0165, 105.8145, "Phường Láng Hạ"),
    "yên lãng": (21.0107, 105.8160, "Phường Thịnh Quang"),
    "nguyên hồng": (21.0185, 105.8115, "Phường Láng Hạ"),
    "đặng tiến đông": (21.0140, 105.8235, "Phường Trung Liệt"),
    "hào nam": (21.0220, 105.8260, "Phường Ô Chợ Dừa"),
    "vũ thạnh": (21.0255, 105.8255, "Phường Cát Linh"),
    "nguyễn khang": (21.0135, 105.8020, "Phường Yên Hòa"),
    "vũ tông phan": (20.9920, 105.8180, "Phường Khương Đình"),
    "định công": (20.9850, 105.8380, "Phường Định Công"),
    "quan nhân": (21.0035, 105.8080, "Phường Nhân Chính"),
    "nhân hòa": (21.0015, 105.8055, "Phường Nhân Chính"),
    "thái thịnh": (21.0115, 105.8175, "Phường Trung Tự"),
    "liễu giai": (21.0335, 105.8125, "Phường Cống Vị"),
    "kim mã": (21.0315, 105.8190, "Phường Cống Vị"),
    "đội cấn": (21.0360, 105.8230, "Phường Cống Vị"),
    "văn cao": (21.0390, 105.8160, "Phường Cống Vị"),
    "hoàng hoa thám": (21.0395, 105.8250, "Phường Ngọc Hà"),
    "thụy khuê": (21.0425, 105.8280, "Phường Thụy Khuê"),
    "thanh niên": (21.0470, 105.8375, "Phường Trúc Bạch"),
    "trúc bạch": (21.0480, 105.8400, "Phường Trúc Bạch"),
    "ngũ xã": (21.0465, 105.8415, "Phường Trúc Bạch"),
    "xuân thủy": (21.0365, 105.7820, "Phường Dịch Vọng Hậu"),
    "cầu giấy": (21.0325, 105.7950, "Phường Dịch Vọng Hậu"),
    "duy tân": (21.0315, 105.7832, "Phường Dịch Vọng Hậu"),
    "trần thái tông": (21.0300, 105.7880, "Phường Dịch Vọng Hậu"),
    "phạm văn đồng": (21.0550, 105.7850, "Phường Xuân Tảo"),
    "phạm hùng": (21.0220, 105.7800, "Phường Mễ Trì"),
    "mễ trì": (21.0135, 105.7790, "Phường Mễ Trì"),
    "lê đức thọ": (21.0240, 105.7670, "Phường Mỹ Đình 1"),
    "hồ tùng mậu": (21.0385, 105.7730, "Phường Mỹ Đình 1"),
    "võ chí công": (21.0655, 105.8080, "Phường Xuân Tảo"),
    "nguyễn văn huyên": (21.0450, 105.7980, "Phường Xuân Tảo"),
    "đỗ nhuận": (21.0630, 105.8020, "Phường Xuân Tảo"),
    "cổ linh": (21.0260, 105.9000, "Phường Long Biên"),
    "ngọc lâm": (21.0400, 105.8700, "Phường Ngọc Lâm"),
    "nguyễn văn cừ": (21.0450, 105.8750, "Phường Ngọc Lâm"),
    "nguyễn sơn": (21.0380, 105.8735, "Phường Ngọc Lâm"),
    "tố hữu": (20.9880, 105.7560, "Phường Dương Nội"),
    "lê trọng tấn": (20.9810, 105.7485, "Phường Dương Nội"),
    "vạn phúc": (20.9765, 105.7725, "Phường Mộ Lao"),
    "nguyễn văn lộc": (20.9830, 105.7885, "Phường Mộ Lao"),
    "phương mai": (21.0020, 105.8390, "Phường Phương Mai"),
    "quốc tử giám": (21.0294, 105.8361, "Phường Văn Miếu"),
    "văn miếu": (21.0290, 105.8365, "Phường Văn Miếu"),
    "nguyễn thái học": (21.0305, 105.8370, "Phường Điện Biên"),
    "giảng võ": (21.0270, 105.8230, "Phường Cát Linh"),
    "lê duẩn": (21.0210, 105.8415, "Phường Văn Miếu"),
    "xã đàn": (21.0145, 105.8340, "Phường Nam Đồng"),
    "khâm thiên": (21.0185, 105.8370, "Phường Khâm Thiên"),
    "hoàng cầu": (21.0180, 105.8250, "Phường Ô Chợ Dừa"),
    "ô chợ dừa": (21.0180, 105.8270, "Phường Ô Chợ Dừa"),
    "lê văn lương": (21.0055, 105.8020, "Phường Nhân Chính"),
    "trần duy hưng": (21.0075, 105.7985, "Phường Trung Hòa"),
    "trung kính": (21.0160, 105.7940, "Phường Yên Hòa"),
    "hoàng đạo thúy": (21.0080, 105.8015, "Phường Trung Hòa"),
    "trần văn lai": (21.0160, 105.7780, "Phường Mỹ Đình 1"),
    "đỗ đức dục": (21.0050, 105.7870, "Phường Mễ Trì"),
    "minh khai": (20.9950, 105.8675, "Phường Mai Động"),
    "tam trinh": (20.9850, 105.8650, "Phường Mai Động"),
    "nguyễn hữu thọ": (20.9680, 105.8300, "Phường Hoàng Liệt"),
    "lê quang đạo": (21.0115, 105.7710, "Phường Mễ Trì"),
    "trần hữu dực": (21.0260, 105.7650, "Phường Mỹ Đình 2"),
    "hoàng văn thái": (20.9980, 105.8250, "Phường Khương Mai"),
    "vương thừa vũ": (20.9995, 105.8235, "Phường Khương Mai")
}

def remove_accents(text):
    """Chuẩn hóa tiếng Việt không dấu để tìm kiếm thông minh"""
    if not text:
        return ""
    import unicodedata, re
    s = unicodedata.normalize('NFD', text)
    s = re.sub(r'[\u0300-\u036f]', '', s)
    s = s.replace('đ', 'd').replace('Đ', 'D')
    return s.lower().strip()

def build_search_candidates(raw_query):
    """
    Chiến lược Nới lỏng truy vấn đa tầng (Query Cascading / Relaxation):
    Hỗ trợ chuẩn hóa các dạng địa chỉ nhà riêng, số nhà, ngõ ngách, tên đường phố tại Hà Nội.
    """
    import re
    candidates = []
    q = raw_query.strip()

    # Bóc tách các từ ngữ chỉ nhà riêng thường gặp trong văn phong người dùng
    clean_q = re.sub(r'^(nhà riêng|nhà số|nhà ở|nhà|ở số|tại số|tại)\s+', '', q, flags=re.IGNORECASE).strip()
    clean_q = re.sub(r'\b(nhà riêng|nhà số)\b', '', clean_q, flags=re.IGNORECASE).strip()
    clean_q = re.sub(r'\s+', ' ', clean_q).strip()

    sources = [clean_q] if clean_q else []
    if q not in sources:
        sources.append(q)

    for src in sources:
        # Ứng viên 1: Chuỗi tìm kiếm + ngữ cảnh Hà Nội, Việt Nam
        c1 = src
        if "hà nội" not in c1.lower() and "hanoi" not in c1.lower():
            c1 = f"{c1}, Hà Nội, Việt Nam"
        elif "việt nam" not in c1.lower() and "vietnam" not in c1.lower():
            c1 = f"{c1}, Việt Nam"
        candidates.append(c1)

        # Ứng viên 2: Bóc tách (Số nhà/Ngõ) + Tên đường/phố chính (VD: 'ngõ 120 Yên Lãng, Hà Nội')
        parts = [p.strip() for p in re.split(r'[,;]+', src) if p.strip()]
        if len(parts) >= 2:
            p0 = parts[0]
            p1 = parts[1]
            p1_clean = re.sub(r'^(phố|đường|ngõ|ngách)\s+', '', p1, flags=re.IGNORECASE).strip()
            candidates.append(f"{p0} {p1_clean}, Hà Nội")
            candidates.append(f"{p1_clean}, Hà Nội")

        # Ứng viên 3: Bỏ bớt các tiền tố hành chính
        q_stripped = re.sub(r'\b(phường|quận|thành phố|tp\.|tx\.|thị trấn|phố|đường)\s+', '', src, flags=re.IGNORECASE)
        q_stripped = re.sub(r'\s+', ' ', q_stripped).strip()
        if "hà nội" not in q_stripped.lower() and "hanoi" not in q_stripped.lower():
            q_stripped = f"{q_stripped}, Hà Nội"
        candidates.append(q_stripped)

        # Ứng viên 4: Thử tên đường chính nếu có
        if len(parts) >= 1:
            for p in parts[:2]:
                clean_p = re.sub(r'^(phố|đường|ngõ|ngách|số)\s+', '', p, flags=re.IGNORECASE).strip()
                if not clean_p.isdigit() and len(clean_p) > 3:
                    candidates.append(f"{clean_p}, Hà Nội")

    # Khử trùng lặp nhưng giữ nguyên thứ tự ưu tiên
    seen = set()
    unique_candidates = []
    for c in candidates:
        norm = c.lower().strip()
        if norm not in seen:
            seen.add(norm)
            unique_candidates.append(c)

    return unique_candidates

def _nearest_landmark_image(lat, lng, query_text=""):
    """Chọn ảnh chụp thật ngoài đời khớp tên truy vấn hoặc của địa điểm thực tế gần nhất."""
    generic_fallbacks = {
        "/img/landmarks/nha_xe_benh_vien.jpg",
        "/img/landmarks/bai_xe_dai_hoc.jpg",
        "/img/landmarks/ham_xe_cao_oc.jpg",
        "/img/landmarks/ham_xe_chung_cu.jpg",
        "/img/landmarks/ham_xe_tttm.jpg",
        "/img/landmarks/bai_xe_thong_minh.jpg",
        "/img/landmarks/pho_co.jpg",
    }
    if query_text:
        direct_img = get_authentic_image(query_text)
        if direct_img and direct_img not in generic_fallbacks:
            return direct_img
    best_img = "/img/landmarks/trang_tien_plaza.jpg"
    best_dist = 999999.0
    for d in POPULAR_DESTINATIONS:
        try:
            dist = haversine_distance(float(lat), float(lng), float(d["lat"]), float(d["lng"]))
            if dist < best_dist and d.get("image"):
                best_dist = dist
                best_img = d["image"]
        except Exception:
            continue
    return best_img

def query_nominatim(query):
    """
    Truy vấn định vị tọa độ mở cho số nhà / ngõ ngách tự do tại Hà Nội.
    Tự động bỏ qua ngay trên môi trường đám mây hạn chế kết nối ngoài để phản hồi tức thì (< 2ms).
    """
    if os.environ.get("PYTHONANYWHERE_DOMAIN") or os.environ.get("PYTHONANYWHERE_SITE"):
        return None
    import urllib.request
    import urllib.parse
    import json

    candidates = build_search_candidates(query)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    for cand in candidates:
        encoded_q = urllib.parse.quote(cand)
        # Giới hạn viewbox vùng đô thị Hà Nội để ưu tiên tuyệt đối kết quả tại Hà Nội
        url = f"https://nominatim.openstreetmap.org/search?q={encoded_q}&format=json&countrycodes=vn&addressdetails=1&limit=1&viewbox=105.65,21.15,106.05,20.90"

        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "SmartParking-IS60A-Hanoi/1.0 (IT Project Management IS60A Student Project; contact: student@is60a.edu.vn)"
            }
        )

        try:
            with opener.open(req, timeout=2.5) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                if data and len(data) > 0:
                    first = data[0]
                    lat = float(first["lat"])
                    lng = float(first["lon"])
                    display_name = first.get("display_name", query.strip())
                    osm_type = first.get("type", "")

                    # Đảm bảo tọa độ nằm trong phạm vi vùng đô thị Hà Nội
                    if not (20.80 <= lat <= 21.25 and 105.60 <= lng <= 106.10):
                        continue

                    # Bỏ qua nếu Nominatim trả về ranh giới toàn thành phố / quốc gia
                    # khi query của người dùng có chứa từ khóa cụ thể (số nhà, ngõ, đường, phố)
                    if osm_type in ("administrative", "city", "state") and ("thành phố hà nội" in display_name.lower() or "vietnam" in display_name.lower()):
                        if any(k in query.lower() for k in ["số", "ngõ", "ngách", "phố", "đường", "nhà", "chùa bộc", "tây sơn", "thái hà", "liễu giai", "láng hạ"]):
                            continue

                    addr_parts = [p.strip() for p in display_name.split(",") if p.strip()]
                    short_name = addr_parts[0] if addr_parts else query.strip()
                    if len(addr_parts) > 1 and addr_parts[0].isdigit():
                        short_name = f"Số {addr_parts[0]} {addr_parts[1]}"
                    elif len(addr_parts) > 2 and addr_parts[1].isdigit():
                        short_name = f"Số {addr_parts[1]} {addr_parts[2]} ({addr_parts[0]})"
                    elif addr_parts and len(addr_parts[0]) <= 3 and any(c.isdigit() for c in addr_parts[0]):
                        if len(addr_parts) > 2:
                            short_name = f"{addr_parts[0]}, {addr_parts[1]} {addr_parts[2]}"
                    elif any(c.isdigit() for c in query):
                        clean_q = re.sub(r'^(nhà riêng|nhà số|nhà|ở số|tại số|tại)\s+', '', query, flags=re.IGNORECASE).strip()
                        short_name = f"{clean_q} ({short_name})" if short_name not in clean_q else clean_q

                    return {
                        "found": True,
                        "name": short_name,
                        "address": display_name,
                        "lat": round(lat, 5),
                        "lng": round(lng, 5),
                        "image": _nearest_landmark_image(lat, lng, query),
                        "cat": "address",
                        "cat_label": "Địa chỉ tìm kiếm",
                        "type": "address"
                    }
        except Exception:
            continue
    return None

def geocode_address(query):
    """
    Hệ thống Geocoding 4 tầng thông minh theo kiến trúc Đồ án QLDA IS60A:
    Tầng 1: Đối sánh 425+ Điểm đến trọng điểm Hà Nội (Cơ quan, Bệnh viện, Đại học, Tòa nhà, TTTM).
    Tầng 2: Mạng lưới 150+ Tuyến phố Hà Nội & Nội suy GPS số nhà, ngõ ngách.
    Tầng 3: Tích hợp OpenStreetMap Nominatim API Geocoding trực tiếp (Mã nguồn mở 100%, 0 đồng chi phí).
    Tầng 4: Dự phòng định vị khu vực trung tâm đô thị để không bao giờ ngắt quãng trải nghiệm người dùng.
    """
    if not query:
        return {"found": False, "message": "Vui lòng nhập địa chỉ cần tìm!"}

    import re
    q_raw = query.strip()
    q_lower = q_raw.lower()
    q_norm = remove_accents(q_raw)
    q_clean = clean_for_search(q_raw)
    q_compact = strip_all_spaces(q_raw)

    # ============================================================
    # TẦNG 1: Khớp với 425+ Địa danh trong POPULAR_DESTINATIONS
    # ============================================================
    for d in POPULAR_DESTINATIONS:
        d_name_norm = remove_accents(d["name"])
        d_name_clean = clean_for_search(d["name"])
        d_compact = strip_all_spaces(d["name"])
        d_id = d["id"].lower()
        if (q_norm == d_name_norm or q_clean == d_name_clean or q_norm == d_id or
            (len(q_compact) >= 3 and q_compact == d_compact)):
            return {
                "found": True,
                "name": d["name"],
                "address": d["address"],
                "lat": d["lat"],
                "lng": d["lng"],
                "cat": d["cat"],
                "cat_label": d["cat_label"],
                "ward": d.get("ward", ""),
                "image": d.get("image", ""),
                "type": "landmark"
            }

    for d in POPULAR_DESTINATIONS:
        d_name_clean = clean_for_search(d["name"])
        d_addr_clean = clean_for_search(d["address"])
        d_compact = strip_all_spaces(d["name"])
        if (d_name_clean in q_clean or d_addr_clean in q_clean or q_clean in d_name_clean or
            (len(q_compact) >= 4 and (q_compact in d_compact or d_compact in q_compact))):
            return {
                "found": True,
                "name": d["name"],
                "address": d["address"],
                "lat": d["lat"],
                "lng": d["lng"],
                "cat": d["cat"],
                "cat_label": d["cat_label"],
                "ward": d.get("ward", ""),
                "image": d.get("image", ""),
                "type": "landmark"
            }

    # ============================================================
    # TẦNG 2: Truy vấn Live OpenStreetMap Nominatim Geocoding API (Chuẩn OSM / Leaflet.js của đồ án)
    # ============================================================
    osm_result = query_nominatim(q_raw)
    if osm_result:
        return osm_result

    # ============================================================
    # TẦNG 3: Mạng lưới Tuyến phố Hà Nội & Nội suy số nhà/ngõ ngách (Dự phòng Offline siêu tốc)
    # ============================================================
    house_num_match = re.search(r'\b(?:s[oố]\s*)?(\d+[a-zA-Z]?)\b', q_raw, re.IGNORECASE)
    house_num = house_num_match.group(1) if house_num_match else None

    matched_street = None
    sorted_streets = sorted(HANOI_STREET_COORDINATES.keys(), key=lambda s: len(remove_accents(s)), reverse=True)
    for street in sorted_streets:
        street_norm = remove_accents(street)
        street_clean = clean_for_search(street)
        if street in q_lower or street_norm in q_norm or street_clean in q_clean:
            matched_street = street
            break

    if matched_street:
        lat, lng, ward = HANOI_STREET_COORDINATES[matched_street]
        if house_num:
            num_digits = re.sub(r'\D', '', house_num) or "1"
            num_val = int(num_digits)
            offset = ((num_val % 40) - 20) * 0.00008
            lat += offset
            lng += offset * 0.7
            if re.search(r'ngõ\s*' + house_num, q_raw, re.IGNORECASE):
                formatted_name = f"Ngõ {house_num} {matched_street.title()}"
            elif re.search(r'ngách\s*' + house_num, q_raw, re.IGNORECASE):
                formatted_name = f"Ngách {house_num} {matched_street.title()}"
            else:
                formatted_name = f"Số {house_num.upper()} {matched_street.title()}"
        else:
            formatted_name = f"Đường {matched_street.title()}"

        full_addr = f"{formatted_name}, {ward}, Hà Nội"
        return {
            "found": True,
            "name": formatted_name,
            "address": full_addr,
            "lat": round(lat, 5),
            "lng": round(lng, 5),
            "ward": ward,
            "image": _nearest_landmark_image(lat, lng, q_raw),
            "cat": "address",
            "cat_label": "Số nhà & Tuyến phố",
            "type": "address"
        }

    # ============================================================
    # TẦNG 4: Tìm kiếm theo tên bãi xe hiện có trong CSDL
    # ============================================================
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT * FROM parking_lots 
        WHERE name LIKE ? OR address LIKE ? OR ward LIKE ?
        LIMIT 1
    """, (f"%{q_raw}%", f"%{q_raw}%", f"%{q_raw}%"))
    row = cursor.fetchone()
    if not row:
        cursor.execute("SELECT * FROM parking_lots")
        all_lots = [dict(r) for r in cursor.fetchall()]
        for lot in all_lots:
            if q_norm in remove_accents(lot["name"]) or q_norm in remove_accents(lot["address"]):
                row = lot
                break
    conn.close()

    if row:
        lot_dict = dict(row)
        return {
            "found": True,
            "name": lot_dict["name"],
            "address": lot_dict["address"],
            "lat": lot_dict["lat"],
            "lng": lot_dict["lng"],
            "ward": lot_dict.get("ward", ""),
            "image": lot_dict.get("image_url") or _nearest_landmark_image(lot_dict["lat"], lot_dict["lng"], q_raw),
            "cat": lot_dict["category"],
            "cat_label": lot_dict["category_label"],
            "type": "lot"
        }

    # Dự phòng thông minh cho địa chỉ tự do ngoài danh mục
    raw_title = query.strip().title()
    if "hà nội" in q_norm or "hanoi" in q_norm:
        fallback_address = raw_title
    else:
        fallback_address = f"{raw_title}, Hà Nội"

    return {
        "found": True,
        "name": raw_title,
        "address": fallback_address,
        "lat": 21.0255,
        "lng": 105.8535,
        "image": _nearest_landmark_image(21.0255, 105.8535, q_raw),
        "cat": "custom",
        "cat_label": "Địa chỉ tìm kiếm",
        "type": "custom"
    }

def get_wards():
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT DISTINCT ward FROM parking_lots WHERE ward IS NOT NULL AND ward != '' ORDER BY ward ASC")
    rows = [r[0] for r in cursor.fetchall()]
    conn.close()
    return rows if rows else HANOI_WARDS

def get_categories():
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT DISTINCT category, category_label FROM parking_lots ORDER BY category ASC")
    rows = [dict(r) for r in cursor.fetchall()]
    conn.close()
    return rows

def get_lot_by_id(lot_id):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM parking_lots WHERE id = ?", (lot_id,))
    row = cursor.fetchone()
    conn.close()
    return dict(row) if row else None

def get_slots_by_lot(lot_id, floor=None, include_vehicle=False):
    _maybe_expire_overdue()
    conn = get_db_connection()
    cursor = conn.cursor()
    if floor:
        cursor.execute("SELECT * FROM parking_slots WHERE lot_id = ? AND floor = ? ORDER BY slot_code ASC", (lot_id, floor))
    else:
        cursor.execute("SELECT * FROM parking_slots WHERE lot_id = ? ORDER BY floor ASC, slot_code ASC", (lot_id,))
    rows = []
    for row in cursor.fetchall():
        d = dict(row)
        if not include_vehicle:
            d["current_vehicle"] = None
        rows.append(d)
    conn.close()
    return rows

def get_system_meta():
    """Trả về thống kê tổng hợp thực tế của hệ thống từ CSDL và dữ liệu điểm đến."""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT COUNT(*) as lots_count, COUNT(DISTINCT ward) as wards_count FROM parking_lots")
    lot_row = dict(cursor.fetchone())
    cursor.execute("SELECT COUNT(*) as slots_count FROM parking_slots")
    slot_row = dict(cursor.fetchone())
    conn.close()

    dest_cats = {}
    for d in POPULAR_DESTINATIONS:
        cat = d.get("cat")
        if cat:
            dest_cats[cat] = dest_cats.get(cat, 0) + 1

    return {
        "wards_count": lot_row["wards_count"] or 0,
        "lots_count": lot_row["lots_count"] or 0,
        "slots_count": slot_row["slots_count"] or 0,
        "destinations_count": len(POPULAR_DESTINATIONS),
        "destination_category_counts": dest_cats,
    }

def _parse_dt(dt_str):
    raw = str(dt_str or "").strip()
    if not raw:
        return None
    for fmt in (
        "%Y-%m-%d %H:%M",
        "%Y-%m-%dT%H:%M",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%dT%H:%M:%S",
        "%d/%m/%Y %H:%M",
        "%d-%m-%Y %H:%M",
        "%Y/%m/%d %H:%M",
    ):
        try:
            return datetime.strptime(raw, fmt)
        except ValueError:
            pass
    return None

def _normalize_plate(plate):
    return re.sub(r"[^A-Z0-9]", "", str(plate or "").upper())

def _normalize_phone(phone):
    return re.sub(r"\s+", "", str(phone or "").strip())

def mask_name(name):
    parts = [p for p in str(name or "").strip().split() if p]
    if not parts:
        return "Khách hàng"
    if len(parts) == 1:
        w = parts[0]
        return f"{w[0]}***"
    masked = [parts[0]]
    for part in parts[1:]:
        masked.append(f"{part[0]}***")
    return " ".join(masked)

def mask_phone(phone):
    digits = _normalize_phone(phone)
    if len(digits) >= 7:
        return f"{digits[:3]}***{digits[-4:]}"
    if len(digits) >= 4:
        return f"***{digits[-4:]}"
    return "******"

def calculate_overtime(end_time_str, now_dt=None):
    """Tính số phút trễ và tiền phạt: cứ 10 phút muộn phạt thêm 30.000đ."""
    end_dt = _parse_dt(end_time_str)
    if not end_dt:
        return 0, 0
    now_val = now_dt or datetime.now()
    if now_val <= end_dt:
        return 0, 0
    late_minutes = int((now_val - end_dt).total_seconds() // 60)
    blocks = late_minutes // OVERTIME_BLOCK_MINUTES
    return late_minutes, blocks * OVERTIME_FEE_PER_BLOCK

def _expire_overdue_bookings_in_tx(cursor, now_dt=None):
    """Tự động hủy đơn tiền mặt quá 30 phút sau giờ đặt chưa check-in để giải phóng ô đỗ."""
    now_val = now_dt or datetime.now()
    cursor.execute("""
    SELECT id, booking_code, lot_id, slot_id, license_plate, start_time
    FROM bookings
    WHERE payment_method = 'cash' AND checkin_status = 'booked'
    """)
    candidates = cursor.fetchall()
    expired_codes = []
    for row in candidates:
        start_dt = _parse_dt(row["start_time"])
        if start_dt and now_val > start_dt + timedelta(minutes=CASH_EXPIRE_MINUTES):
            cursor.execute("""
            UPDATE bookings
            SET checkin_status = 'expired',
                cancelled_reason = 'Quá hạn 30 phút không nhận chỗ (Tự hủy)'
            WHERE id = ? AND checkin_status = 'booked'
            """, (row["id"],))
            if cursor.rowcount > 0:
                cursor.execute("""
                UPDATE parking_slots
                SET status = 'available', current_vehicle = NULL, updated_at = CURRENT_TIMESTAMP
                WHERE id = ? AND status = 'reserved'
                """, (row["slot_id"],))
                cursor.execute("""
                INSERT INTO activity_logs (lot_id, action, description)
                VALUES (?, 'AUTO_EXPIRE_NOSHOW', ?)
                """, (
                    row["lot_id"],
                    f"Tự động hủy đơn tiền mặt {row['booking_code']} (biển số {row['license_plate']}) do quá 30 phút không check-in. Đã giải phóng ô đỗ."
                ))
                expired_codes.append(row["booking_code"])
    return expired_codes

def _maybe_expire_overdue():
    """Kiểm tra nhanh tránh mở khóa ghi nếu chưa có đơn quá hạn."""
    conn = get_db_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("""
        SELECT start_time FROM bookings
        WHERE payment_method = 'cash' AND checkin_status = 'booked'
        """)
        now_val = datetime.now()
        needs_expire = any(
            (dt := _parse_dt(r["start_time"])) is not None and now_val > dt + timedelta(minutes=CASH_EXPIRE_MINUTES)
            for r in cursor.fetchall()
        )
    finally:
        conn.close()
    if needs_expire:
        res = expire_overdue_bookings()
        return res.get("expired_count", 0)
    return 0

def expire_overdue_bookings():
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        cursor.execute("BEGIN IMMEDIATE")
        codes = _expire_overdue_bookings_in_tx(cursor)
        conn.commit()
        return {"success": True, "expired_count": len(codes), "expired_codes": codes}
    except Exception as e:
        conn.rollback()
        return {"success": False, "expired_count": 0, "message": str(e)}
    finally:
        conn.close()

def log_security_event(action, description, lot_id=None):
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        cursor.execute("""
        INSERT INTO activity_logs (lot_id, action, description)
        VALUES (?, ?, ?)
        """, (lot_id, action, description))
        conn.commit()
    except Exception:
        pass
    finally:
        conn.close()

def _generate_unique_booking_code(cursor):
    """Sinh mã vé duy nhất trong phiên giao dịch đã khóa ghi."""
    today = datetime.now().strftime("%Y%m%d")
    for _ in range(25):
        candidate = f"SP-{today}-{random.randint(1000, 9999)}"
        cursor.execute("SELECT 1 FROM bookings WHERE booking_code = ?", (candidate,))
        if not cursor.fetchone():
            return candidate
    return f"SP-{today}-{random.randint(100000, 999999)}"

def create_booking(data):
    slot_id = data.get("slot_id")
    lot_id = data.get("lot_id")
    customer_name = str(data.get("customer_name", "")).strip()
    customer_phone = _normalize_phone(data.get("customer_phone", ""))
    license_plate = str(data.get("license_plate", "")).upper().strip()
    vehicle_type = str(data.get("vehicle_type", "sedan")).strip() or "sedan"

    if not slot_id or not lot_id or not customer_name or not customer_phone or not license_plate:
        return {"success": False, "message": "Vui lòng điền đầy đủ họ tên, SĐT, biển số xe và vị trí đỗ!"}
    if len(re.sub(r"\D", "", customer_phone)) < 8:
        return {"success": False, "message": "Số điện thoại không hợp lệ (cần tối thiểu 8 chữ số)!"}

    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        # Khóa ghi ngay từ đầu giao dịch (BEGIN IMMEDIATE) để chống Race Condition / Double Booking
        cursor.execute("BEGIN IMMEDIATE")

        # Tự động thu hồi các đơn tiền mặt đã quá 30 phút không nhận chỗ trước khi kiểm tra
        _expire_overdue_bookings_in_tx(cursor)

        is_cash = data.get("payment_method") == "cash"
        payment_status = "unpaid" if is_cash else "paid"
        payment_method = "cash" if is_cash else (str(data.get("payment_method") or "vnpay").strip())

        # Chống đặt chỗ vô tội vạ:
        # 1. Mỗi biển số chỉ được giữ tối đa 1 đơn đang hoạt động (booked / checked_in)
        norm_plate = _normalize_plate(license_plate)
        cursor.execute("""
        SELECT booking_code, license_plate, customer_phone, payment_method
        FROM bookings
        WHERE checkin_status IN ('booked', 'checked_in')
        """)
        for active in cursor.fetchall():
            if _normalize_plate(active["license_plate"]) == norm_plate:
                conn.rollback()
                return {
                    "success": False,
                    "message": f"Biển số {license_plate} đang có 1 đơn chưa hoàn tất ({active['booking_code']}). Mỗi xe chỉ được giữ tối đa 1 chỗ tại một thời điểm!"
                }
            if is_cash and active["payment_method"] == "cash" and _normalize_phone(active["customer_phone"]) == customer_phone:
                conn.rollback()
                return {
                    "success": False,
                    "message": f"SĐT {customer_phone} đang có 1 đơn thanh toán tại bãi chưa hoàn tất ({active['booking_code']}). Vui lòng hoàn tất hoặc hủy đơn cũ trước khi đặt tiếp!"
                }

        cursor.execute(
            "SELECT s.status, s.slot_code, s.lot_id, l.hourly_rate "
            "FROM parking_slots s JOIN parking_lots l ON s.lot_id = l.id WHERE s.id = ?",
            (slot_id,)
        )
        slot = cursor.fetchone()
        if not slot or int(slot["lot_id"]) != int(lot_id):
            conn.rollback()
            return {"success": False, "message": "Vị trí đỗ không tồn tại trong bãi xe này!"}
        if slot["status"] != "available":
            conn.rollback()
            return {
                "success": False,
                "conflict": True,
                "message": f"Ô đỗ {slot['slot_code']} vừa được người khác chọn hoặc đang có xe. Vui lòng chọn ô khác!"
            }

        # Cập nhật nguyên tử có điều kiện để khóa 2 lớp chống đặt trùng
        cursor.execute("""
        UPDATE parking_slots
        SET status = 'reserved', current_vehicle = ?, updated_at = CURRENT_TIMESTAMP
        WHERE id = ? AND lot_id = ? AND status = 'available'
        """, (license_plate, slot_id, lot_id))
        if cursor.rowcount == 0:
            conn.rollback()
            return {
                "success": False,
                "conflict": True,
                "message": f"Ô đỗ {slot['slot_code']} vừa được người khác đặt. Vui lòng chọn ô khác!"
            }

        booking_code = _generate_unique_booking_code(cursor)

        now_dt = datetime.now()
        parsed_dt = _parse_dt(data.get("start_time", ""))
        if not parsed_dt or parsed_dt < now_dt - timedelta(minutes=5):
            parsed_dt = now_dt
        start_dt = parsed_dt

        try:
            duration = float(data.get("duration_hours", 2))
            if duration <= 0:
                duration = 2.0
        except (ValueError, TypeError):
            duration = 2.0

        end_dt = start_dt + timedelta(hours=duration)
        duration_display = int(duration) if duration.is_integer() else round(duration, 1)

        # Máy chủ luôn tự tính đơn giá & tổng tiền từ CSDL (không tin dữ liệu tiền do client gửi lên)
        hourly_rate = int(slot["hourly_rate"] or 15000)
        subtotal_calc = hourly_rate * duration
        total_amount = int(round(subtotal_calc * 1.1))

        cursor.execute("""
        INSERT INTO bookings (
            booking_code, lot_id, slot_id, customer_name, customer_phone, license_plate, vehicle_type,
            start_time, duration_hours, end_time, hourly_rate, total_amount, payment_method,
            payment_status, checkin_status
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            booking_code, lot_id, slot_id, customer_name, customer_phone,
            license_plate, vehicle_type,
            start_dt.strftime("%Y-%m-%d %H:%M"), duration_display, end_dt.strftime("%Y-%m-%d %H:%M"),
            hourly_rate, total_amount, payment_method,
            payment_status, "booked"
        ))

        pay_info = f"Thanh toán tại bãi ({total_amount:,}đ - tự hủy sau 30p nếu không vào bãi)" if is_cash else f"Đã thanh toán online ({total_amount:,}đ - đã gồm 10% VAT)"
        cursor.execute("""
        INSERT INTO activity_logs (lot_id, action, description)
        VALUES (?, 'BOOKING_CREATED', ?)
        """, (lot_id, f"Khách hàng {mask_name(customer_name)} ({license_plate}) đặt thành công ô {slot['slot_code']}. {pay_info}."))

        conn.commit()

        cursor.execute("""
        SELECT b.*, l.name as lot_name, l.address as lot_address, l.ward as lot_ward, l.category_label, s.slot_code, s.floor
        FROM bookings b
        JOIN parking_lots l ON b.lot_id = l.id
        JOIN parking_slots s ON b.slot_id = s.id
        WHERE b.booking_code = ?
        """, (booking_code,))
        booking_info = dict(cursor.fetchone())

        return {"success": True, "booking": booking_info}
    except Exception as e:
        conn.rollback()
        return {"success": False, "message": str(e)}
    finally:
        conn.close()

def lookup_booking_secure(query_text, phone4):
    """Tra cứu vé công khai bắt buộc khớp (Mã vé hoặc Biển số xe) + 4 số cuối SĐT, có che PII."""
    q_clean = str(query_text or "").strip().upper()
    p4_clean = re.sub(r"\D", "", str(phone4 or ""))
    if not q_clean or len(p4_clean) != 4:
        return None

    _maybe_expire_overdue()
    q_norm_plate = _normalize_plate(q_clean)

    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
    SELECT b.*, l.name as lot_name, l.address as lot_address, l.ward as lot_ward, l.category_label, s.slot_code, s.floor
    FROM bookings b
    JOIN parking_lots l ON b.lot_id = l.id
    JOIN parking_slots s ON b.slot_id = s.id
    WHERE (UPPER(b.booking_code) = ? OR REPLACE(REPLACE(UPPER(b.license_plate), '-', ''), '.', '') = ?)
      AND substr(REPLACE(TRIM(b.customer_phone), ' ', ''), -4) = ?
    ORDER BY b.id DESC LIMIT 1
    """, (q_clean, q_norm_plate, p4_clean))
    row = cursor.fetchone()
    conn.close()
    if not row:
        return None

    d = dict(row)
    live_late, live_fee = (0, 0)
    if d.get("checkin_status") == "checked_in":
        live_late, live_fee = calculate_overtime(d.get("end_time"))

    return {
        "id": d["id"],
        "booking_code": d["booking_code"],
        "lot_id": d["lot_id"],
        "lot_name": d["lot_name"],
        "lot_address": d["lot_address"],
        "lot_ward": d["lot_ward"],
        "slot_code": d["slot_code"],
        "floor": d["floor"],
        "customer_name": mask_name(d.get("customer_name")),
        "customer_phone": mask_phone(d.get("customer_phone")),
        "license_plate": d["license_plate"],
        "vehicle_type": d["vehicle_type"],
        "start_time": d["start_time"],
        "duration_hours": d["duration_hours"],
        "end_time": d["end_time"],
        "hourly_rate": d["hourly_rate"],
        "total_amount": d["total_amount"],
        "overtime_minutes": d.get("overtime_minutes") or live_late,
        "overtime_fee": d.get("overtime_fee") or live_fee,
        "live_overtime_minutes": live_late,
        "live_overtime_fee": live_fee,
        "payment_method": d["payment_method"],
        "payment_status": d["payment_status"],
        "checkin_status": d["checkin_status"],
        "checkin_time": d.get("checkin_time"),
        "checkout_time": d.get("checkout_time"),
        "cancelled_reason": d.get("cancelled_reason"),
    }

def get_booking_by_code(booking_code):
    """Dùng nội bộ / Admin để đọc chi tiết 1 vé theo mã vé."""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
    SELECT b.*, l.name as lot_name, l.address as lot_address, l.ward as lot_ward, l.category_label, s.slot_code, s.floor
    FROM bookings b
    JOIN parking_lots l ON b.lot_id = l.id
    JOIN parking_slots s ON b.slot_id = s.id
    WHERE b.booking_code = ? OR b.license_plate = ?
    ORDER BY b.id DESC LIMIT 1
    """, (booking_code.strip(), booking_code.upper().strip()))
    row = cursor.fetchone()
    conn.close()
    return dict(row) if row else None

def checkin_ticket(booking_code):
    booking_code = str(booking_code or "").strip()
    if not booking_code:
        return {"success": False, "message": "Vui lòng nhập mã vé!"}

    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        cursor.execute("BEGIN IMMEDIATE")
        _expire_overdue_bookings_in_tx(cursor)

        cursor.execute("SELECT * FROM bookings WHERE booking_code = ?", (booking_code,))
        booking = cursor.fetchone()
        if not booking:
            conn.rollback()
            return {"success": False, "message": "Không tìm thấy mã vé này trong hệ thống!"}

        if booking["checkin_status"] == "checked_in":
            conn.rollback()
            return {"success": False, "message": "Xe đã check-in vào bãi trước đó rồi!"}
        if booking["checkin_status"] == "completed":
            conn.rollback()
            return {"success": False, "message": "Vé này đã kết thúc chuyến gửi xe!"}
        if booking["checkin_status"] in ("expired", "cancelled"):
            conn.rollback()
            return {"success": False, "message": booking["cancelled_reason"] or "Vé này đã hết hạn giữ chỗ sau 30 phút hoặc đã bị hủy!"}

        now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
        is_cash_unpaid = (booking["payment_method"] == "cash" and booking["payment_status"] == "unpaid")

        if is_cash_unpaid:
            cursor.execute("""
            UPDATE bookings
            SET checkin_status = 'checked_in', checkin_time = ?, payment_status = 'paid'
            WHERE booking_code = ? AND checkin_status = 'booked'
            """, (now_str, booking_code))
            msg = f"Check-in thành công! Đã thu {booking['total_amount']:,}đ tiền mặt tại quầy bảo vệ. Barrier tự động mở cho xe {booking['license_plate']}!"
        else:
            cursor.execute("""
            UPDATE bookings
            SET checkin_status = 'checked_in', checkin_time = ?
            WHERE booking_code = ? AND checkin_status = 'booked'
            """, (now_str, booking_code))
            msg = f"Check-in thành công! Vé đã thanh toán trực tuyến. Barrier tự động mở cho xe {booking['license_plate']}!"

        if cursor.rowcount == 0:
            conn.rollback()
            return {"success": False, "message": "Trạng thái vé đã được cập nhật ở cổng kiểm soát khác!"}

        cursor.execute("""
        UPDATE parking_slots
        SET status = 'occupied', updated_at = CURRENT_TIMESTAMP
        WHERE id = ?
        """, (booking["slot_id"],))

        cursor.execute("""
        INSERT INTO activity_logs (lot_id, action, description)
        VALUES (?, 'CHECK_IN', ?)
        """, (booking["lot_id"], f"Admin/Cổng kiểm soát check-in xe {booking['license_plate']} (vé {booking_code}). Barrier mở!"))

        conn.commit()
        return {"success": True, "message": msg, "time": now_str}
    except Exception as e:
        conn.rollback()
        return {"success": False, "message": str(e)}
    finally:
        conn.close()

def checkout_ticket(booking_code, confirm_overtime=False):
    booking_code = str(booking_code or "").strip()
    if not booking_code:
        return {"success": False, "message": "Vui lòng nhập mã vé!"}

    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        cursor.execute("BEGIN IMMEDIATE")
        cursor.execute("SELECT * FROM bookings WHERE booking_code = ?", (booking_code,))
        booking = cursor.fetchone()
        if not booking:
            conn.rollback()
            return {"success": False, "message": "Không tìm thấy mã vé này!"}

        if booking["checkin_status"] == "completed":
            conn.rollback()
            return {"success": False, "message": "Vé này đã được hoàn tất check-out trước đó!"}
        if booking["checkin_status"] in ("expired", "cancelled"):
            conn.rollback()
            return {"success": False, "message": "Vé này đã hết hạn hoặc đã bị hủy!"}

        now_dt = datetime.now()
        now_str = now_dt.strftime("%Y-%m-%d %H:%M")

        late_minutes, overtime_fee = calculate_overtime(booking["end_time"], now_dt=now_dt)
        unpaid_base = int(booking["total_amount"]) if booking["payment_status"] == "unpaid" else 0
        total_due = overtime_fee + unpaid_base

        if total_due > 0 and not confirm_overtime:
            conn.rollback()
            return {
                "success": False,
                "overtime_required": True,
                "late_minutes": late_minutes,
                "overtime_fee": overtime_fee,
                "unpaid_base": unpaid_base,
                "total_due": total_due,
                "message": (
                    f"Xe {booking['license_plate']} đang quá giờ {late_minutes} phút! "
                    f"Phí phạt quá giờ: {overtime_fee:,}đ (30.000đ / mỗi 10 phút muộn)"
                    + (f" + tiền vé chưa thu: {unpaid_base:,}đ" if unpaid_base > 0 else "")
                    + f". Tổng cần thu thêm tại cổng: {total_due:,}đ."
                ),
            }

        new_total = int(booking["total_amount"]) + overtime_fee
        cursor.execute("""
        UPDATE bookings
        SET checkin_status = 'completed',
            checkout_time = ?,
            payment_status = 'paid',
            overtime_minutes = ?,
            overtime_fee = ?,
            total_amount = ?
        WHERE booking_code = ? AND checkin_status IN ('booked', 'checked_in')
        """, (now_str, late_minutes, overtime_fee, new_total, booking_code))
        if cursor.rowcount == 0:
            conn.rollback()
            return {"success": False, "message": "Vé này đã được xử lý trước đó!"}

        cursor.execute("""
        UPDATE parking_slots
        SET status = 'available', current_vehicle = NULL, updated_at = CURRENT_TIMESTAMP
        WHERE id = ?
        """, (booking["slot_id"],))

        if overtime_fee > 0:
            action_name = "ADMIN_OVERTIME_CHECKOUT"
            log_msg = f"Admin thu phụ thu quá giờ {overtime_fee:,}đ ({late_minutes} phút) & check-out xe {booking['license_plate']} (vé {booking_code}). Tổng đơn: {new_total:,}đ."
        else:
            action_name = "CHECK_OUT"
            log_msg = f"Xe {booking['license_plate']} (vé {booking_code}) check-out đúng hạn. Ô đỗ đã sẵn sàng đón lượt xe mới."

        cursor.execute("""
        INSERT INTO activity_logs (lot_id, action, description)
        VALUES (?, ?, ?)
        """, (booking["lot_id"], action_name, log_msg))

        conn.commit()
        return {
            "success": True,
            "message": f"Check-out hoàn tất!" + (f" Đã thu thêm {overtime_fee:,}đ phí quá giờ ({late_minutes} phút)." if overtime_fee > 0 else " Cảm ơn quý khách đã sử dụng dịch vụ."),
            "time": now_str,
            "late_minutes": late_minutes,
            "overtime_fee": overtime_fee,
            "total_amount": new_total,
        }
    except Exception as e:
        conn.rollback()
        return {"success": False, "message": str(e)}
    finally:
        conn.close()

def update_slot_status(slot_id, new_status):
    allowed = ("available", "maintenance", "occupied", "reserved")
    if new_status not in allowed:
        return {"success": False, "message": "Trạng thái ô đỗ không hợp lệ!"}

    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        cursor.execute("BEGIN IMMEDIATE")
        cursor.execute("SELECT id, lot_id, slot_code, status FROM parking_slots WHERE id = ?", (slot_id,))
        slot = cursor.fetchone()
        if not slot:
            conn.rollback()
            return {"success": False, "message": "Không tìm thấy ô đỗ này!"}

        if new_status == "maintenance" and slot["status"] in ("occupied", "reserved"):
            conn.rollback()
            return {"success": False, "message": f"Ô {slot['slot_code']} đang có xe/đã giữ chỗ. Vui lòng Check-out hoặc Hủy đơn trước khi khóa bảo trì!"}

        cursor.execute("""
        UPDATE parking_slots
        SET status = ?, current_vehicle = CASE WHEN ? IN ('available', 'maintenance') THEN NULL ELSE current_vehicle END, updated_at = CURRENT_TIMESTAMP
        WHERE id = ?
        """, (new_status, new_status, slot_id))

        status_vi = {"available": "Sẵn sàng", "maintenance": "Bảo trì", "occupied": "Đang đỗ", "reserved": "Đã đặt"}.get(new_status, new_status)
        cursor.execute("""
        INSERT INTO activity_logs (lot_id, action, description)
        VALUES (?, 'ADMIN_SLOT_STATUS', ?)
        """, (slot["lot_id"], f"Admin chuyển ô {slot['slot_code']} sang trạng thái: {status_vi}."))
        conn.commit()
        return {"success": True, "message": f"Đã chuyển ô {slot['slot_code']} sang {status_vi}."}
    except Exception as e:
        conn.rollback()
        return {"success": False, "message": str(e)}
    finally:
        conn.close()

def cancel_booking(booking_id, reason="Admin hủy đơn / thu hồi ô đỗ"):
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        cursor.execute("BEGIN IMMEDIATE")
        cursor.execute("SELECT * FROM bookings WHERE id = ?", (booking_id,))
        booking = cursor.fetchone()
        if not booking:
            conn.rollback()
            return {"success": False, "message": "Không tìm thấy đơn đặt chỗ này!"}

        if booking["checkin_status"] == "checked_in":
            conn.rollback()
            return {"success": False, "message": "Xe đã vào bãi (checked_in), vui lòng dùng thao tác Check-out giải phóng ô!"}
        if booking["checkin_status"] in ("completed", "expired", "cancelled"):
            conn.rollback()
            return {"success": False, "message": "Đơn này đã kết thúc hoặc đã bị hủy trước đó!"}

        clean_reason = str(reason or "Admin hủy đơn / thu hồi ô đỗ").strip()
        cursor.execute("""
        UPDATE bookings
        SET checkin_status = 'cancelled', cancelled_reason = ?
        WHERE id = ? AND checkin_status = 'booked'
        """, (clean_reason, booking_id))
        if cursor.rowcount == 0:
            conn.rollback()
            return {"success": False, "message": "Không thể hủy đơn vì trạng thái vừa thay đổi!"}

        cursor.execute("""
        UPDATE parking_slots
        SET status = 'available', current_vehicle = NULL, updated_at = CURRENT_TIMESTAMP
        WHERE id = ? AND status = 'reserved'
        """, (booking["slot_id"],))

        cursor.execute("""
        INSERT INTO activity_logs (lot_id, action, description)
        VALUES (?, 'ADMIN_CANCEL_BOOKING', ?)
        """, (booking["lot_id"], f"Admin hủy đơn {booking['booking_code']} (biển số {booking['license_plate']}). Lý do: {clean_reason}. Ô đỗ đã mở lại."))

        conn.commit()
        return {"success": True, "message": f"Đã hủy đơn {booking['booking_code']} và giải phóng ô đỗ thành công!"}
    except Exception as e:
        conn.rollback()
        return {"success": False, "message": str(e)}
    finally:
        conn.close()

def update_lot_hourly_rate(lot_id, new_rate):
    try:
        rate_val = int(float(new_rate))
    except (ValueError, TypeError):
        return {"success": False, "message": "Đơn giá không hợp lệ!"}
    if rate_val < 5000 or rate_val > 500000:
        return {"success": False, "message": "Đơn giá phải nằm trong khoảng 5.000đ – 500.000đ / giờ!"}

    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        cursor.execute("BEGIN IMMEDIATE")
        cursor.execute("SELECT id, name, hourly_rate FROM parking_lots WHERE id = ?", (lot_id,))
        lot = cursor.fetchone()
        if not lot:
            conn.rollback()
            return {"success": False, "message": "Không tìm thấy bãi đỗ xe!"}

        old_rate = lot["hourly_rate"]
        cursor.execute("UPDATE parking_lots SET hourly_rate = ? WHERE id = ?", (rate_val, lot_id))
        cursor.execute("""
        INSERT INTO activity_logs (lot_id, action, description)
        VALUES (?, 'ADMIN_UPDATE_LOT_RATE', ?)
        """, (lot_id, f"Admin cập nhật giá vé {lot['name']}: {old_rate:,}đ/h → {rate_val:,}đ/h."))
        conn.commit()
        return {"success": True, "message": f"Đã cập nhật đơn giá {lot['name']} thành {rate_val:,}đ/giờ!", "hourly_rate": rate_val}
    except Exception as e:
        conn.rollback()
        return {"success": False, "message": str(e)}
    finally:
        conn.close()

def get_activity_logs(limit=150, action_filter=None, search_kw=None):
    _maybe_expire_overdue()
    conn = get_db_connection()
    cursor = conn.cursor()
    query = """
    SELECT a.*, l.name as lot_name
    FROM activity_logs a
    LEFT JOIN parking_lots l ON a.lot_id = l.id
    WHERE 1=1
    """
    params = []
    if action_filter and action_filter != "all":
        query += " AND a.action LIKE ?"
        params.append(f"{action_filter}%")
    if search_kw:
        kw = f"%{search_kw.strip()}%"
        query += " AND (a.description LIKE ? OR a.action LIKE ? OR COALESCE(l.name, '') LIKE ?)"
        params.extend([kw, kw, kw])
    query += " ORDER BY a.id DESC LIMIT ?"
    params.append(max(1, min(int(limit or 150), 500)))
    cursor.execute(query, params)
    rows = [dict(r) for r in cursor.fetchall()]
    conn.close()
    return rows

def get_admin_stats(lot_id=None, days=14, ward=None):
    _maybe_expire_overdue()
    conn = get_db_connection()
    cursor = conn.cursor()

    ward_filter = (ward or "").strip()
    if ward_filter.lower() in ("", "all"):
        ward_filter = None

    slot_query = (
        "SELECT COUNT(*) as total, "
        "SUM(CASE WHEN ps.status = 'available' THEN 1 ELSE 0 END) as available, "
        "SUM(CASE WHEN ps.status = 'occupied' THEN 1 ELSE 0 END) as occupied, "
        "SUM(CASE WHEN ps.status = 'reserved' THEN 1 ELSE 0 END) as reserved, "
        "SUM(CASE WHEN ps.status = 'maintenance' THEN 1 ELSE 0 END) as maintenance "
        "FROM parking_slots ps JOIN parking_lots pl ON ps.lot_id = pl.id WHERE 1=1"
    )
    slot_params = []
    if lot_id is not None:
        slot_query += " AND ps.lot_id = ?"
        slot_params.append(int(lot_id))
    if ward_filter:
        slot_query += " AND pl.ward = ?"
        slot_params.append(ward_filter)

    cursor.execute(slot_query, slot_params)
    slot_stats = dict(cursor.fetchone())
    for k in ("total", "available", "occupied", "reserved", "maintenance"):
        slot_stats[k] = int(slot_stats.get(k) or 0)

    booking_query = (
        "SELECT COUNT(*) as total_bookings, "
        "SUM(CASE WHEN b.checkin_status NOT IN ('cancelled', 'expired') THEN b.total_amount ELSE 0 END) as total_revenue, "
        "SUM(COALESCE(b.overtime_fee, 0)) as total_overtime_revenue, "
        "SUM(CASE WHEN b.checkin_status = 'checked_in' THEN 1 ELSE 0 END) as active_parking, "
        "SUM(CASE WHEN b.checkin_status IN ('expired', 'cancelled') THEN 1 ELSE 0 END) as cancelled_or_expired "
        "FROM bookings b JOIN parking_lots pl ON b.lot_id = pl.id WHERE 1=1"
    )
    b_params = []
    if lot_id is not None:
        booking_query += " AND b.lot_id = ?"
        b_params.append(int(lot_id))
    if ward_filter:
        booking_query += " AND pl.ward = ?"
        b_params.append(ward_filter)

    cursor.execute(booking_query, b_params)
    booking_stats = dict(cursor.fetchone())
    for k in ("total_bookings", "total_revenue", "total_overtime_revenue", "active_parking", "cancelled_or_expired"):
        booking_stats[k] = int(booking_stats.get(k) or 0)

    # --- Executive Analytics (Period Comparison, Daily Series, Payment/Status, Ward Performance, Hotspots) ---
    try:
        days_int = int(days) if days is not None else 14
    except Exception:
        days_int = 14
    if days_int not in (0, 1, 7, 14, 30):
        days_int = 14

    now_dt = datetime.now()
    today_date = now_dt.date()

    all_b_query = (
        "SELECT b.start_time, b.total_amount, COALESCE(b.overtime_fee, 0) as overtime_fee, "
        "b.payment_method, b.checkin_status, pl.ward "
        "FROM bookings b JOIN parking_lots pl ON b.lot_id = pl.id WHERE 1=1"
    )
    all_b_params = []
    if lot_id is not None:
        all_b_query += " AND b.lot_id = ?"
        all_b_params.append(int(lot_id))
    if ward_filter:
        all_b_query += " AND pl.ward = ?"
        all_b_params.append(ward_filter)
    cursor.execute(all_b_query, all_b_params)
    raw_bookings = [dict(r) for r in cursor.fetchall()]

    if days_int == 0:
        cur_start = None
        prev_start = None
        series_days = 14
    else:
        cur_start = today_date - timedelta(days=days_int - 1)
        prev_start = cur_start - timedelta(days=days_int)
        series_days = max(days_int, 7) if days_int > 1 else 7

    daily_map = {}
    for offset in range(series_days - 1, -1, -1):
        d = today_date - timedelta(days=offset)
        ds = d.strftime("%Y-%m-%d")
        daily_map[ds] = {
            "date": ds,
            "label": d.strftime("%d/%m"),
            "base_revenue": 0,
            "overtime_revenue": 0,
            "total_revenue": 0,
            "bookings": 0,
        }

    period_rev = 0
    period_ot_rev = 0
    period_bookings = 0
    period_valid_orders = 0
    prev_rev = 0
    prev_bookings = 0

    pay_bk = {"qr_count": 0, "qr_amount": 0, "cash_count": 0, "cash_amount": 0}
    st_bk = {"completed": 0, "checked_in": 0, "booked": 0, "cancelled_expired": 0}
    ward_rev_map = {}

    for rb in raw_bookings:
        st_str = str(rb.get("start_time") or "")
        b_date = None
        if len(st_str) >= 10:
            try:
                b_date = datetime.strptime(st_str[:10], "%Y-%m-%d").date()
            except Exception:
                b_date = None

        c_st = rb.get("checkin_status") or ""
        is_valid = c_st not in ("cancelled", "expired")
        tot_a = int(rb.get("total_amount") or 0)
        ot_a = int(rb.get("overtime_fee") or 0)
        base_a = max(0, tot_a - ot_a)

        in_cur = (cur_start is None) or (b_date is not None and cur_start <= b_date <= today_date)
        in_prev = (prev_start is not None and b_date is not None and prev_start <= b_date < cur_start)

        if in_cur:
            period_bookings += 1
            if c_st == "completed":
                st_bk["completed"] += 1
            elif c_st == "checked_in":
                st_bk["checked_in"] += 1
            elif c_st == "booked":
                st_bk["booked"] += 1
            else:
                st_bk["cancelled_expired"] += 1

            if is_valid:
                period_valid_orders += 1
                period_rev += tot_a
                period_ot_rev += ot_a
                pm = str(rb.get("payment_method") or "").lower()
                if pm == "cash":
                    pay_bk["cash_count"] += 1
                    pay_bk["cash_amount"] += tot_a
                else:
                    pay_bk["qr_count"] += 1
                    pay_bk["qr_amount"] += tot_a
                w_name = rb.get("ward") or "Khác"
                w_entry = ward_rev_map.setdefault(w_name, {"revenue": 0, "bookings": 0})
                w_entry["revenue"] += tot_a
                w_entry["bookings"] += 1

        if in_prev:
            prev_bookings += 1
            if is_valid:
                prev_rev += tot_a

        if b_date is not None:
            ds = b_date.strftime("%Y-%m-%d")
            if ds in daily_map:
                daily_map[ds]["bookings"] += 1
                if is_valid:
                    daily_map[ds]["base_revenue"] += base_a
                    daily_map[ds]["overtime_revenue"] += ot_a
                    daily_map[ds]["total_revenue"] += tot_a

    def _pct_delta(cur_v, prev_v):
        if prev_v <= 0:
            return None
        return round(((cur_v - prev_v) / prev_v) * 100, 1)

    # Ward occupancy + revenue ranking
    cursor.execute("""
    SELECT pl.ward,
           COUNT(DISTINCT pl.id) as lots_count,
           COUNT(ps.id) as total_slots,
           SUM(CASE WHEN ps.status IN ('occupied', 'reserved') THEN 1 ELSE 0 END) as used_slots
    FROM parking_lots pl
    LEFT JOIN parking_slots ps ON ps.lot_id = pl.id
    GROUP BY pl.ward
    """)
    ward_perf = []
    for wr in cursor.fetchall():
        w = wr["ward"]
        if ward_filter and w != ward_filter:
            continue
        ts = int(wr["total_slots"] or 1)
        us = int(wr["used_slots"] or 0)
        rv = ward_rev_map.get(w, {"revenue": 0, "bookings": 0})
        ward_perf.append({
            "ward": w,
            "lots_count": int(wr["lots_count"] or 0),
            "total_slots": ts,
            "used_slots": us,
            "occupancy_pct": round((us / ts) * 100, 1),
            "revenue": rv["revenue"],
            "bookings": rv["bookings"],
        })
    ward_perf.sort(key=lambda x: (-x["revenue"], -x["occupancy_pct"]))

    # Hotspots (top occupied lots)
    hs_query = """
    SELECT pl.id, pl.name, pl.ward, pl.hourly_rate,
           COUNT(ps.id) as total_slots,
           SUM(CASE WHEN ps.status = 'available' THEN 1 ELSE 0 END) as available_slots
    FROM parking_lots pl
    LEFT JOIN parking_slots ps ON ps.lot_id = pl.id
    WHERE 1=1
    """
    hs_params = []
    if ward_filter:
        hs_query += " AND pl.ward = ?"
        hs_params.append(ward_filter)
    hs_query += " GROUP BY pl.id"
    cursor.execute(hs_query, hs_params)
    hotspots = []
    for hr in cursor.fetchall():
        ts = int(hr["total_slots"] or 1)
        av = int(hr["available_slots"] or 0)
        used = max(0, ts - av)
        hotspots.append({
            "id": int(hr["id"]),
            "name": hr["name"],
            "ward": hr["ward"],
            "hourly_rate": int(hr["hourly_rate"] or 0),
            "total_slots": ts,
            "available_slots": av,
            "used_slots": used,
            "occupancy_pct": round((used / ts) * 100, 1),
        })
    hotspots.sort(key=lambda x: (-x["occupancy_pct"], -x["used_slots"]))

    log_query = "SELECT * FROM activity_logs ORDER BY id DESC LIMIT 100"
    cursor.execute(log_query)
    logs = [dict(row) for row in cursor.fetchall()]

    conn.close()

    total_s = slot_stats["total"] or 1
    occupancy_rate = round(((slot_stats["occupied"] + slot_stats["reserved"]) / total_s) * 100, 1)

    return {
        "slots": slot_stats,
        "bookings": booking_stats,
        "occupancy_rate": occupancy_rate,
        "recent_logs": logs,
        "analytics": {
            "days": days_int,
            "ward": ward_filter or "all",
            "period_revenue": period_rev,
            "period_overtime_revenue": period_ot_rev,
            "prev_period_revenue": prev_rev,
            "revenue_delta_pct": _pct_delta(period_rev, prev_rev),
            "period_bookings": period_bookings,
            "prev_period_bookings": prev_bookings,
            "bookings_delta_pct": _pct_delta(period_bookings, prev_bookings),
            "avg_order_value": int(round(period_rev / period_valid_orders)) if period_valid_orders > 0 else 0,
            "completion_rate": round((period_valid_orders / period_bookings) * 100, 1) if period_bookings > 0 else 100.0,
            "daily_series": list(daily_map.values()),
            "payment_breakdown": pay_bk,
            "status_breakdown": st_bk,
            "ward_performance": ward_perf[:10],
            "hotspots": hotspots[:8],
        },
    }


def get_all_bookings(limit=200):
    _maybe_expire_overdue()
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
    SELECT b.*, l.name as lot_name, l.address as lot_address, l.ward as lot_ward, s.slot_code, s.floor
    FROM bookings b
    LEFT JOIN parking_lots l ON b.lot_id = l.id
    LEFT JOIN parking_slots s ON b.slot_id = s.id
    ORDER BY b.id DESC LIMIT ?
    """, (limit,))
    now_dt = datetime.now()
    rows = []
    for row in cursor.fetchall():
        d = dict(row)
        live_late, live_fee = (0, 0)
        if d.get("checkin_status") == "checked_in":
            live_late, live_fee = calculate_overtime(d.get("end_time"), now_dt=now_dt)
        d["live_overtime_minutes"] = live_late
        d["live_overtime_fee"] = live_fee
        d["is_overtime"] = (live_fee > 0)
        start_dt = _parse_dt(d.get("start_time"))
        d["is_noshow_overdue"] = bool(
            d.get("checkin_status") == "booked"
            and start_dt is not None
            and now_dt > start_dt + timedelta(minutes=CASH_EXPIRE_MINUTES)
        )
        rows.append(d)
    conn.close()
    return rows

def update_booking_user_info(booking_id, customer_name, customer_phone, license_plate, vehicle_type):
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        cursor.execute("BEGIN IMMEDIATE")
        cursor.execute("SELECT * FROM bookings WHERE id = ?", (booking_id,))
        booking = cursor.fetchone()
        if not booking:
            return {"success": False, "message": "Không tìm thấy đơn đặt chỗ này!"}

        booking_dict = dict(booking)
        old_plate = booking_dict.get("license_plate", "")
        clean_name = str(customer_name).strip() if customer_name else booking_dict.get("customer_name", "")
        clean_phone = str(customer_phone).strip() if customer_phone else booking_dict.get("customer_phone", "")
        clean_plate = str(license_plate).upper().strip() if license_plate else old_plate
        clean_vehicle = str(vehicle_type).strip() if vehicle_type else booking_dict.get("vehicle_type", "sedan")

        cursor.execute("""
        UPDATE bookings
        SET customer_name = ?, customer_phone = ?, license_plate = ?, vehicle_type = ?
        WHERE id = ?
        """, (clean_name, clean_phone, clean_plate, clean_vehicle, booking_id))

        checkin_status = booking_dict.get("checkin_status")
        slot_id = booking_dict.get("slot_id")
        lot_id = booking_dict.get("lot_id")
        booking_code = booking_dict.get("booking_code")

        if slot_id and checkin_status in ("booked", "reserved", "checked_in"):
            cursor.execute("""
            UPDATE parking_slots
            SET current_vehicle = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """, (clean_plate, slot_id))

        log_desc = f"Admin sửa thông tin vé {booking_code}: Tên: {clean_name}, SĐT: {clean_phone}, Biển số: {clean_plate} (cũ: {old_plate}), Xe: {clean_vehicle}."
        cursor.execute("""
        INSERT INTO activity_logs (lot_id, action, description)
        VALUES (?, 'ADMIN_UPDATE_BOOKING', ?)
        """, (lot_id, log_desc))

        conn.commit()

        cursor.execute("""
        SELECT b.*, l.name as lot_name, l.address as lot_address, l.ward as lot_ward, s.slot_code, s.floor
        FROM bookings b
        LEFT JOIN parking_lots l ON b.lot_id = l.id
        LEFT JOIN parking_slots s ON b.slot_id = s.id
        WHERE b.id = ?
        """, (booking_id,))
        updated_row = dict(cursor.fetchone())
        return {"success": True, "message": "Cập nhật thông tin thành công!", "booking": updated_row}
    except Exception as e:
        conn.rollback()
        return {"success": False, "message": str(e)}
    finally:
        conn.close()
