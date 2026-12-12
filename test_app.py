"""
Integration, Concurrency (Double-Booking Prevention) & Security Tests
for SmartParking.vn (IS60A - Group 6).

Runs safely against an isolated temporary SQLite copy so live demo data
in E:\\QLDA\\smart-parking-web\\smart_parking.db is never altered or reset.
"""

import http.server
import json
import os
import shutil
import sqlite3
import tempfile
import threading
import time
import urllib.error
import urllib.request

import app
import database


def _build_client(port):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    base_url = f"http://127.0.0.1:{port}"

    def request(method, path, body=None, headers=None):
        req_headers = dict(headers or {})
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            req_headers.setdefault("Content-Type", "application/json")
        req = urllib.request.Request(f"{base_url}{path}", data=data, headers=req_headers, method=method)
        try:
            with opener.open(req) as resp:
                raw = resp.read()
                return resp.status, raw
        except urllib.error.HTTPError as err:
            return err.code, err.read()

    return request


def run_tests():
    orig_db_path = database.DB_PATH
    temp_dir = tempfile.mkdtemp(prefix="smart_parking_test_")
    temp_db = os.path.join(temp_dir, "smart_parking_test.db")

    server = None
    try:
        if os.path.exists(orig_db_path):
            # Snapshot live DB into temp directory cleanly via sqlite3 backup API (safe even in WAL mode)
            src_conn = sqlite3.connect(orig_db_path)
            dst_conn = sqlite3.connect(temp_db)
            src_conn.backup(dst_conn)
            dst_conn.close()
            src_conn.close()

        database.DB_PATH = temp_db
        database.init_db(force_reset=not os.path.exists(temp_db))
        app.clear_api_cache()

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), app.SmartParkingHandler)
        port = server.server_address[1]
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        time.sleep(0.2)

        req = _build_client(port)

        # 1. Static files, 2-View architecture & synced hero/category numbers
        s, data = req("GET", "/")
        assert s == 200 and b"SmartParking.vn" in data, f"Unexpected GET / status={s}"
        assert b'id="booking-view-search"' in data and b'id="booking-view-detail"' in data
        assert b"6.312" in data, "Hero stat should display synced 6.312 slots"
        assert b"gov_party" not in data, "Official-duty (gov_party) category button must be removed"
        assert "(34)".encode("utf-8") in data, "Corporate/Bank category count should be synced to (34)"
        assert "(110)".encode("utf-8") in data, "All-destinations pill should reflect (110)"
        print("PASS: GET / -> index.html served with 2-View architecture, synced 110 stats & zero gov_party UI")

        s, data = req("GET", "/css/styles.css")
        assert s == 200 and b"--status-available" in data and b"lot-overview-card" in data
        print("PASS: GET /css/styles.css served")

        s, data = req("GET", "/js/app.js")
        assert s == 200 and b"openLotDetailView" in data and b"syncDestinationCategoryCounts" in data
        assert b"gov_party" not in data
        assert b"OpenStreetMap" not in data, "OpenStreetMap label must not appear in app.js UI"
        assert b"lot.features" not in data, "Raw feature tags (has_ev, etc.) must be removed from UI"
        assert b"dest-chip-thumb" in data, "Suggestion chips must display real landmark thumbnails"
        print("PASS: GET /js/app.js served (no raw feature tags, no OpenStreetMap UI text, real chip thumbnails enabled)")

        # 2. Lots, Destinations & Meta APIs
        s, data = req("GET", "/api/lots")
        lots_json = json.loads(data.decode("utf-8"))
        assert s == 200 and lots_json["success"] and len(lots_json["lots"]) == 110
        assert len({l["ward"] for l in lots_json["lots"]}) == 22, "All 22 central wards must be covered"
        assert all(l["category"] not in ("gov_lot", "gov_party") for l in lots_json["lots"])
        print(f"PASS: /api/lots returned {len(lots_json['lots'])} curated major lots across all 22 wards (0 gov lots)")

        generic_imgs = {
            "/img/landmarks/ham_xe_cao_oc.jpg", "/img/landmarks/ham_xe_chung_cu.jpg",
            "/img/landmarks/ham_xe_tttm.jpg", "/img/landmarks/bai_xe_dai_hoc.jpg",
            "/img/landmarks/nha_xe_benh_vien.jpg", "/img/landmarks/bai_xe_thong_minh.jpg",
            "/img/landmarks/pho_co.jpg",
        }
        lots_with_images = [
            l for l in lots_json["lots"]
            if l.get("image_url") and l["image_url"].startswith("/img/landmarks/") and l["image_url"] not in generic_imgs
        ]
        assert len(lots_with_images) == len(lots_json["lots"])
        print(f"PASS: All {len(lots_with_images)} lots have authentic landmark-specific photos (0 generic stock photos)")

        s, dest_data = req("GET", "/api/destinations")
        dest_json = json.loads(dest_data.decode("utf-8"))
        assert s == 200 and dest_json["success"] and len(dest_json["destinations"]) == 110
        assert all(d["cat"] != "gov_party" and d.get("image") not in generic_imgs for d in dest_json["destinations"])
        print(f"PASS: /api/destinations returned {len(dest_json['destinations'])} curated major destinations with 100% real photos")

        s, meta_data = req("GET", "/api/meta")
        meta_json = json.loads(meta_data.decode("utf-8"))
        assert s == 200 and meta_json["success"]
        assert meta_json["summary"]["wards_count"] == 22
        assert meta_json["summary"]["lots_count"] == 110
        assert meta_json["summary"]["slots_count"] == 6312
        assert meta_json["summary"]["destinations_count"] == 110
        print("PASS: /api/meta summary verified (22 wards, 110 lots, 6,312 slots, 110 destinations)")

        # 3. Smart Geocoding & Haversine Proximity (including Học viện Ngoại giao & Agribank!)
        for q_text, label in [
            ("12%20Ch%C3%B9a%20B%E1%BB%99c", "12 Chùa Bộc"),
            ("12%20chua%20boc", "12 chua boc"),
            ("54%20lieu%20giai", "54 lieu giai"),
            ("H%E1%BB%8Dc%20vi%E1%BB%87n%20Ngo%E1%BA%A1i%20giao", "Học viện Ngoại giao"),
            ("agribank", "Agribank"),
            ("%C4%90%E1%BA%A1i%20h%E1%BB%8Dc%20B%C3%A1ch%20Khoa", "Đại học Bách Khoa"),
            ("Royal%20City", "Royal City"),
            ("Viettel", "Viettel"),
        ]:
            s, geo_raw = req("GET", f"/api/geocode?query={q_text}")
            geo_json = json.loads(geo_raw.decode("utf-8"))
            assert s == 200 and geo_json["success"] and geo_json["result"]["found"], f"Geocode failed for {label}"
            assert "OpenStreetMap" not in geo_json["result"].get("cat_label", ""), "No OpenStreetMap label in geocode response"
            assert geo_json["result"].get("image") and geo_json["result"]["image"] not in generic_imgs, f"Missing real photo for {label}"
        print("PASS: Geocoding matched all 8 queries (incl. Học viện Ngoại giao & Agribank) with real photos & clean labels")

        s, near_data = req("GET", "/api/lots?lat=21.0333&lng=105.8122")
        near_json = json.loads(near_data.decode("utf-8"))
        assert s == 200 and near_json["success"]
        first_lot = near_json["lots"][0]
        assert first_lot.get("is_best_choice") and first_lot["distance_m"] <= 500
        print(f"PASS: Proximity near Lotte Center Liễu Giai recommended {first_lot['name']} ({first_lot['distance_m']}m)")

        from datetime import datetime, timedelta
        import urllib.parse

        # Pick 3 available slots in the first lot (public GET /api/lots/<id>/slots must strip current_vehicle!)
        s, slots_raw = req("GET", f"/api/lots/{first_lot['id']}/slots")
        slots_json = json.loads(slots_raw.decode("utf-8"))
        assert all(sl.get("current_vehicle") is None for sl in slots_json["slots"]), "Public slot map leaked current_vehicle!"
        print("PASS: Public slot map stripped all current_vehicle license plates")

        available_slots = [sl for sl in slots_json["slots"] if sl["status"] == "available"]
        assert len(available_slots) >= 3, "Expected at least 3 available slots for booking, concurrency & overtime tests"
        slot_flow = available_slots[0]
        slot_race = available_slots[1]
        slot_extra = available_slots[2]
        initial_avail_count = first_lot["available_count"]
        now_iso = datetime.now().strftime("%Y-%m-%dT%H:%M")

        # 4. Booking Lifecycle + Server-side Pricing + Anti-hoarding
        # Attempt tampered hourly_rate/total_amount -> server MUST ignore client prices and compute from DB
        s, book_raw = req("POST", "/api/bookings", {
            "lot_id": first_lot["id"],
            "slot_id": slot_flow["id"],
            "customer_name": "Nguyễn Văn Kiểm Thử",
            "customer_phone": "0912345678",
            "license_plate": "30A-999.88",
            "vehicle_type": "sedan",
            "start_time": now_iso,
            "duration_hours": 2,
            "hourly_rate": 100,
            "total_amount": 100,
            "payment_method": "cash",
        })
        book_json = json.loads(book_raw.decode("utf-8"))
        assert s == 200 and book_json["success"]
        b_code = book_json["booking"]["booking_code"]
        b_id = book_json["booking"]["id"]
        expected_total = int(round(first_lot["hourly_rate"] * 2 * 1.1))
        assert book_json["booking"]["total_amount"] == expected_total, (
            f"Server pricing mismatch: expected {expected_total}, got {book_json['booking']['total_amount']}"
        )
        assert book_json["booking"]["payment_status"] == "unpaid"
        print(f"PASS: Cash booking created ({b_code}) with server-enforced total {expected_total:,}đ")

        # Anti-hoarding: duplicate active booking for same plate OR same cash phone must fail (HTTP 400)
        s, dup_plate_raw = req("POST", "/api/bookings", {
            "lot_id": first_lot["id"],
            "slot_id": slot_extra["id"],
            "customer_name": "Kẻ Đặt Trùng",
            "customer_phone": "0988887777",
            "license_plate": "30a99988",
            "start_time": now_iso,
            "duration_hours": 1,
            "payment_method": "vnpay",
        })
        assert s == 400 and not json.loads(dup_plate_raw.decode("utf-8"))["success"]
        s, dup_cash_raw = req("POST", "/api/bookings", {
            "lot_id": first_lot["id"],
            "slot_id": slot_extra["id"],
            "customer_name": "Cùng SĐT Cash",
            "customer_phone": "0912345678",
            "license_plate": "30Z-777.66",
            "start_time": now_iso,
            "duration_hours": 1,
            "payment_method": "cash",
        })
        assert s == 400 and not json.loads(dup_cash_raw.decode("utf-8"))["success"]
        print("PASS: Anti-hoarding blocked duplicate active plate & duplicate active cash phone")

        # Verify RAM cache invalidated right after booking
        s, post_lots_raw = req("GET", "/api/lots")
        post_lots = json.loads(post_lots_raw.decode("utf-8"))["lots"]
        updated_lot = next(l for l in post_lots if l["id"] == first_lot["id"])
        assert updated_lot["available_count"] == initial_avail_count - 1, "Cache invalidation failed after booking"
        print("PASS: API cache invalidated cleanly after booking")

        # 5. Secure Public Lookup (requires plate/code + 4 last phone digits, masks PII, rate-limited)
        s, _ = req("GET", f"/api/bookings/lookup?query={urllib.parse.quote(b_code)}")
        assert s == 400, f"Lookup without phone4 should return 400, got {s}"

        s, lookup_raw = req("GET", f"/api/bookings/lookup?query={urllib.parse.quote(b_code)}&phone4=5678")
        lookup_json = json.loads(lookup_raw.decode("utf-8"))
        assert s == 200 and lookup_json["booking"]["id"] == b_id
        assert lookup_json["booking"]["customer_name"] != "Nguyễn Văn Kiểm Thử" and "***" in lookup_json["booking"]["customer_name"]
        assert lookup_json["booking"]["customer_phone"].endswith("5678") and "*" in lookup_json["booking"]["customer_phone"]

        s, plate_raw = req("GET", "/api/bookings/30A-999.88?phone4=5678")
        assert s == 200 and json.loads(plate_raw.decode("utf-8"))["booking"]["booking_code"] == b_code
        print("PASS: Secure Ticket Lookup verified (phone4 required, PII masked)")

        # 5 failed lookups -> 6th triggers HTTP 429 + security log
        for _ in range(5):
            s_fail, _ = req("GET", f"/api/bookings/lookup?query={urllib.parse.quote(b_code)}&phone4=0000")
            assert s_fail == 404
        s_rl, rl_raw = req("GET", f"/api/bookings/lookup?query={urllib.parse.quote(b_code)}&phone4=0000")
        assert s_rl == 429 and json.loads(rl_raw.decode("utf-8")).get("rate_limited")
        app.RATE_LIMIT_BUCKETS.clear()
        print("PASS: Lookup enumeration rate-limiting blocked brute-force after 5 misses (HTTP 429)")

        # 6. Admin 2-Layer Auth (localhost + Session Token; Check-in/out protected from unauth/remote)
        # Unauthenticated barrier control MUST be blocked (HTTP 401)
        s, unauth_ci = req("POST", "/api/checkin", {"booking_code": b_code})
        assert s == 401 and json.loads(unauth_ci.decode("utf-8")).get("unauthorized")
        s, unauth_co = req("POST", "/api/checkout", {"booking_code": b_code})
        assert s == 401 and json.loads(unauth_co.decode("utf-8")).get("unauthorized")
        s, unauth_v = req("GET", "/api/admin/verify")
        assert s == 401

        # Simulated remote traffic without Admin Session Token must be rejected with 401
        for hdr in (
            {"Cf-Connecting-Ip": "203.0.113.10"},
            {"X-Forwarded-For": "203.0.113.10"},
            {"Host": "demo.trycloudflare.com"},
        ):
            s, _ = req("GET", "/api/admin/stats", headers=hdr)
            assert s == 401, f"Expected 401 for unauth remote header {hdr}, got {s}"

        # Wrong login -> 401; Valid login -> random session token; Admin headers can see current_vehicle
        s, _ = req("POST", "/api/admin/login", {"username": "admin", "password": "wrong"})
        assert s == 401
        s, login_raw = req("POST", "/api/admin/login", {"username": app.ADMIN_USERNAME, "password": app.ADMIN_PASSWORD})
        login_json = json.loads(login_raw.decode("utf-8"))
        assert s == 200 and login_json.get("token")
        admin_hdrs = {"X-Admin-Token": login_json["token"]}
        s, verify_raw = req("GET", "/api/admin/verify", headers=admin_hdrs)
        assert s == 200 and json.loads(verify_raw.decode("utf-8"))["authorized"]
        s, admin_slots_raw = req("GET", f"/api/lots/{first_lot['id']}/slots", headers=admin_hdrs)
        reserved_sl = next(sl for sl in json.loads(admin_slots_raw.decode("utf-8"))["slots"] if sl["id"] == slot_flow["id"])
        assert reserved_sl.get("current_vehicle") == "30A-999.88", "Admin view should display reserved vehicle plate"
        print("PASS: 2-Layer Admin Security (localhost + Session Token) verified")

        # 7. Admin Concurrent Barrier Check-in & Overtime Fee Check-out (30.000đ / 10 phút muộn)
        checkin_barrier = threading.Barrier(3)
        checkin_results = []
        checkin_lock = threading.Lock()

        def try_checkin():
            checkin_barrier.wait()
            st, raw = req("POST", "/api/checkin", {"booking_code": b_code}, headers=admin_hdrs)
            with checkin_lock:
                checkin_results.append((st, json.loads(raw.decode("utf-8"))))

        threads = [threading.Thread(target=try_checkin) for _ in range(3)]
        for th in threads:
            th.start()
        for th in threads:
            th.join()

        ci_ok = [r for _, r in checkin_results if r.get("success")]
        ci_fail = [r for _, r in checkin_results if not r.get("success")]
        assert len(ci_ok) == 1 and len(ci_fail) == 2, f"Concurrent check-in expected 1 ok / 2 fail, got {checkin_results}"
        print("PASS: Admin Concurrent Barrier Check-in prevented duplicate scans (1 ok, 2 rejected)")

        # Simulate vehicle being 25 minutes late (2 full 10-min blocks -> 60.000đ penalty)
        past_end = (datetime.now() - timedelta(minutes=25)).strftime("%Y-%m-%d %H:%M")
        conn = sqlite3.connect(temp_db)
        conn.execute("UPDATE bookings SET end_time = ? WHERE id = ?", (past_end, b_id))
        conn.commit()
        conn.close()

        # Unconfirmed check-out MUST pause with HTTP 409 and overtime_required=True
        s, co_warn_raw = req("POST", "/api/checkout", {"booking_code": b_code, "confirm_overtime": False}, headers=admin_hdrs)
        co_warn = json.loads(co_warn_raw.decode("utf-8"))
        assert s == 409 and co_warn.get("overtime_required") is True
        assert co_warn["overtime_fee"] == 60000 and co_warn["late_minutes"] >= 25
        # Confirmed check-out adds overtime_fee to total_amount & releases slot
        s, co_raw = req("POST", "/api/checkout", {"booking_code": b_code, "confirm_overtime": True}, headers=admin_hdrs)
        co_json = json.loads(co_raw.decode("utf-8"))
        assert s == 200 and co_json["success"] and co_json["overtime_fee"] == 60000
        assert co_json["total_amount"] == expected_total + 60000
        s, slots_after_co = req("GET", f"/api/lots/{first_lot['id']}/slots")
        co_slot = next(sl for sl in json.loads(slots_after_co.decode("utf-8"))["slots"] if sl["id"] == slot_flow["id"])
        assert co_slot["status"] == "available"
        print("PASS: Overtime check-out fee (30k/10p -> 25p=60k) blocked without confirm & settled cleanly")

        # 8. 30-Minute No-Show Auto-Expire for Unpaid Cash Booking
        s, noshow_raw = req("POST", "/api/bookings", {
            "lot_id": first_lot["id"],
            "slot_id": slot_extra["id"],
            "customer_name": "Khách Đặt Xong Bỏ",
            "customer_phone": "0933445566",
            "license_plate": "29C-555.44",
            "start_time": now_iso,
            "duration_hours": 2,
            "payment_method": "cash",
        })
        noshow_json = json.loads(noshow_raw.decode("utf-8"))
        assert s == 200 and noshow_json["success"]
        ns_id = noshow_json["booking"]["id"]
        # Backdate start_time by 35 minutes
        stale_start = (datetime.now() - timedelta(minutes=35)).strftime("%Y-%m-%d %H:%M")
        conn = sqlite3.connect(temp_db)
        conn.execute("UPDATE bookings SET start_time = ? WHERE id = ?", (stale_start, ns_id))
        conn.commit()
        conn.close()

        s, exp_raw = req("POST", "/api/admin/bookings/expire-overdue", {}, headers=admin_hdrs)
        exp_json = json.loads(exp_raw.decode("utf-8"))
        assert s == 200 and exp_json["expired_count"] >= 1
        s, sl_exp_raw = req("GET", f"/api/lots/{first_lot['id']}/slots")
        freed_sl = next(sl for sl in json.loads(sl_exp_raw.decode("utf-8"))["slots"] if sl["id"] == slot_extra["id"])
        assert freed_sl["status"] == "available"
        print("PASS: Unpaid cash booking overdue >30m auto-expired and released slot")

        # 9. Concurrent Double-Booking Prevention Test (5 threads race for 1 slot)
        race_barrier = threading.Barrier(5)
        race_results = []
        race_lock = threading.Lock()

        def try_concurrent_booking(idx):
            race_barrier.wait()
            st, raw = req("POST", "/api/bookings", {
                "lot_id": first_lot["id"],
                "slot_id": slot_race["id"],
                "customer_name": f"Tài xế Tranh Chấp {idx}",
                "customer_phone": f"090000000{idx}",
                "license_plate": f"30H-111.0{idx}",
                "vehicle_type": "sedan",
                "start_time": now_iso,
                "duration_hours": 1,
                "payment_method": "vnpay",
            })
            with race_lock:
                race_results.append((st, json.loads(raw.decode("utf-8"))))

        race_threads = [threading.Thread(target=try_concurrent_booking, args=(i,)) for i in range(5)]
        for th in race_threads:
            th.start()
        for th in race_threads:
            th.join()

        winners = [(st, res) for st, res in race_results if res.get("success")]
        losers = [(st, res) for st, res in race_results if not res.get("success")]
        assert len(winners) == 1 and winners[0][0] == 200, f"Expected strictly 1 winner, got {winners}"
        assert len(losers) == 4 and all(st == 409 for st, _ in losers), f"Expected 4 HTTP 409 conflicts, got {losers}"
        race_winner_id = winners[0][1]["booking"]["id"]

        conn = sqlite3.connect(temp_db)
        db_count = conn.execute("SELECT COUNT(*) FROM bookings WHERE slot_id = ? AND checkin_status IN ('booked', 'checked_in')", (slot_race["id"],)).fetchone()[0]
        conn.close()
        assert db_count == 1, f"Expected 1 active booking row for slot {slot_race['id']}, found {db_count}"
        print("PASS: Concurrent Double-Booking Test passed (5 threads -> strictly 1 HTTP 200 winner, 4 HTTP 409 rejected)")

        # 10. Expanded Admin Governance APIs (stats, logs, edit, cancel, rate update, slot maintenance, logout)
        s, stats_raw = req("GET", "/api/admin/stats", headers=admin_hdrs)
        stats_json = json.loads(stats_raw.decode("utf-8"))
        assert s == 200 and stats_json["success"] and stats_json["stats"]["bookings"]["total_overtime_revenue"] >= 60000
        s, logs_raw = req("GET", "/api/admin/logs?limit=50", headers=admin_hdrs)
        logs_json = json.loads(logs_raw.decode("utf-8"))
        assert s == 200 and len(logs_json["logs"]) >= 1
        s, ab_raw = req("GET", "/api/admin/bookings", headers=admin_hdrs)
        assert s == 200 and len(json.loads(ab_raw.decode("utf-8"))["bookings"]) >= 1
        s, upd_raw = req("PUT", f"/api/admin/bookings/{b_id}", {
            "customer_name": "Nguyễn Văn Đã Sửa",
            "customer_phone": "0987654321",
            "license_plate": "30K-123.45",
            "vehicle_type": "suv",
        }, headers=admin_hdrs)
        upd_json = json.loads(upd_raw.decode("utf-8"))
        assert s == 200 and upd_json["success"] and upd_json["booking"]["license_plate"] == "30K-123.45"
        s, cancel_raw = req("POST", f"/api/admin/bookings/{race_winner_id}/cancel", {"reason": "Test Admin hủy đơn"}, headers=admin_hdrs)
        assert s == 200 and json.loads(cancel_raw.decode("utf-8"))["success"]
        s, rate_raw = req("POST", f"/api/admin/lots/{first_lot['id']}/rate", {"hourly_rate": 25000}, headers=admin_hdrs)
        assert s == 200 and json.loads(rate_raw.decode("utf-8"))["hourly_rate"] == 25000
        s, tog_raw = req("POST", f"/api/admin/slots/{slot_flow['id']}/status", {"status": "maintenance"}, headers=admin_hdrs)
        assert s == 200 and json.loads(tog_raw.decode("utf-8"))["success"]
        # Logout invalidates token
        s, lo_raw = req("POST", "/api/admin/logout", {}, headers=admin_hdrs)
        assert s == 200
        s, post_lo = req("GET", "/api/admin/verify", headers=admin_hdrs)
        assert s == 401
        print(f"PASS: Expanded Admin Governance & Session Logout verified (occupancy: {stats_json['stats']['occupancy_rate']}%)")

        # 11. Dedicated /admin Portal & Remote Session-Token Auth (Unauth -> 401, Login -> 200 + X-Admin-Token)
        remote_base_hdrs = {"X-Forwarded-For": "198.51.100.25", "Host": "smartparking06.pythonanywhere.com"}
        s, admin_page = req("GET", "/admin", headers=remote_base_hdrs)
        assert s == 200 and b"Admin Operations v2.4" in admin_page and b"booking-form" not in admin_page
        # Wrong password -> 401 Unauthorized
        s, _ = req("POST", "/api/admin/login", {"username": app.ADMIN_USERNAME, "password": "wrong_password"}, headers=remote_base_hdrs)
        assert s == 401
        # Valid credentials -> issues session token, allows remote Admin actions
        s, r_login_raw = req("POST", "/api/admin/login", {"username": app.ADMIN_USERNAME, "password": app.ADMIN_PASSWORD}, headers=remote_base_hdrs)
        r_login = json.loads(r_login_raw.decode("utf-8"))
        assert s == 200 and r_login.get("token")
        remote_auth_hdrs = dict(remote_base_hdrs, **{"X-Admin-Token": r_login["token"]})
        s, r_stats_raw = req("GET", "/api/admin/stats", headers=remote_auth_hdrs)
        assert s == 200 and json.loads(r_stats_raw.decode("utf-8"))["success"]
        # Invalid/missing token -> 401 Unauthorized
        s, _ = req("GET", "/api/admin/stats", headers=dict(remote_base_hdrs, **{"X-Admin-Token": "invalid_token"}))
        assert s == 401
        print("PASS: Dedicated /admin Portal & Remote Session-Token Auth verified (401 unauth, 200 with login token)")

        # 12. WSGI Bridge (wsgi_app.application) end-to-end verification for PythonAnywhere
        import io as _io
        import wsgi_app

        def call_wsgi(method, path, query="", body=None, extra_headers=None):
            raw_body = json.dumps(body).encode("utf-8") if body is not None else b""
            env = {
                "REQUEST_METHOD": method,
                "PATH_INFO": path,
                "QUERY_STRING": query,
                "SERVER_PROTOCOL": "HTTP/1.1",
                "REMOTE_ADDR": "198.51.100.77",
                "HTTP_HOST": "smartparking06.pythonanywhere.com",
                "wsgi.input": _io.BytesIO(raw_body),
            }
            if body is not None:
                env["CONTENT_TYPE"] = "application/json"
                env["CONTENT_LENGTH"] = str(len(raw_body))
            for hk, hv in (extra_headers or {}).items():
                env["HTTP_" + hk.upper().replace("-", "_")] = hv
            captured = {}

            def start_resp(status_str, resp_hdrs):
                captured["status"] = int(status_str.split(" ", 1)[0])
                captured["headers"] = dict(resp_hdrs)

            chunks = wsgi_app.application(env, start_resp)
            return captured["status"], b"".join(chunks)

        ws_s, ws_html = call_wsgi("GET", "/")
        assert ws_s == 200 and b"SmartParking.vn" in ws_html and b"tab-admin" not in ws_html
        ws_s, ws_admin_html = call_wsgi("GET", "/admin")
        assert ws_s == 200 and b"Admin Operations v2.4" in ws_admin_html
        ws_s, ws_lots = call_wsgi("GET", "/api/lots")
        assert ws_s == 200 and len(json.loads(ws_lots.decode("utf-8"))["lots"]) == 110
        ws_s, _ = call_wsgi("GET", "/api/admin/stats")
        assert ws_s == 401
        ws_s, ws_stats = call_wsgi("GET", "/api/admin/stats", extra_headers={
            "X-Admin-Token": r_login["token"],
        })
        assert ws_s == 200 and json.loads(ws_stats.decode("utf-8"))["success"]
        print("PASS: PythonAnywhere WSGI Bridge (wsgi_app.application) verified end-to-end")

        print("\n===> ALL INTEGRATION, CONCURRENCY & SECURITY TESTS PASSED 100%! <===")
    finally:
        app.RATE_LIMIT_BUCKETS.clear()
        with app.ADMIN_SESSION_LOCK:
            app.ADMIN_SESSIONS.clear()
        if server is not None:
            server.shutdown()
            server.server_close()
        database.DB_PATH = orig_db_path
        app.clear_api_cache()
        shutil.rmtree(temp_dir, ignore_errors=True)


if __name__ == "__main__":
    run_tests()
