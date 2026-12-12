"""
Smart Parking Web Application Server (IT Project Management - IS60A)
Pure Python 3 - Zero external dependencies!
"""

import http.server
import hashlib
import hmac
import json
import os
import re
import secrets
import sys
import time
import gzip
import threading
import urllib.parse
from http import HTTPStatus
import database

# In-Memory RAM Cache for ultra-fast < 1ms API responses (thread-safe)
RESPONSE_CACHE = {}
CACHE_LOCK = threading.Lock()

# Phiên đăng nhập Admin an toàn trong bộ nhớ (Random Token + TTL)
ADMIN_SESSION_TTL = 8 * 3600
ADMIN_SESSIONS = {}
ADMIN_SESSION_LOCK = threading.Lock()

# Giới hạn tần suất cho API tra cứu & đăng nhập Admin (chống dò vét hàng loạt)
RATE_LIMIT_BUCKETS = {}
RATE_LIMIT_LOCK = threading.Lock()

def _persist_sessions_enabled():
    return os.environ.get("SP_PERSIST_SESSIONS") == "1"

def _save_session_db(token, username, expires_at):
    try:
        conn = database.get_db_connection()
        conn.execute("DELETE FROM admin_sessions WHERE expires_at <= ?", (time.time(),))
        conn.execute(
            "INSERT OR REPLACE INTO admin_sessions (token, username, expires_at) VALUES (?, ?, ?)",
            (token, username, float(expires_at)),
        )
        conn.commit()
        conn.close()
    except Exception:
        pass

def _check_session_db(token, now):
    try:
        conn = database.get_db_connection()
        row = conn.execute(
            "SELECT username, expires_at FROM admin_sessions WHERE token = ?", (token,)
        ).fetchone()
        if not row:
            conn.close()
            return None
        if float(row["expires_at"]) <= now:
            conn.execute("DELETE FROM admin_sessions WHERE token = ?", (token,))
            conn.commit()
            conn.close()
            return None
        conn.close()
        return {"username": row["username"], "expires_at": float(row["expires_at"])}
    except Exception:
        return None

def _delete_session_db(token):
    try:
        conn = database.get_db_connection()
        conn.execute("DELETE FROM admin_sessions WHERE token = ?", (token,))
        conn.commit()
        conn.close()
    except Exception:
        pass

def _create_admin_session(username):
    token = secrets.token_urlsafe(32)
    now = time.time()
    expires_at = now + ADMIN_SESSION_TTL
    with ADMIN_SESSION_LOCK:
        expired = [k for k, v in ADMIN_SESSIONS.items() if v["expires_at"] <= now]
        for k in expired:
            ADMIN_SESSIONS.pop(k, None)
        ADMIN_SESSIONS[token] = {"username": username, "expires_at": expires_at}
    if _persist_sessions_enabled():
        _save_session_db(token, username, expires_at)
    return token

def _validate_admin_session(token):
    if not token:
        return False
    now = time.time()
    with ADMIN_SESSION_LOCK:
        sess = ADMIN_SESSIONS.get(token)
        if sess:
            if sess["expires_at"] <= now:
                ADMIN_SESSIONS.pop(token, None)
                if _persist_sessions_enabled():
                    _delete_session_db(token)
                return False
            return True
    if _persist_sessions_enabled():
        db_sess = _check_session_db(token, now)
        if db_sess:
            with ADMIN_SESSION_LOCK:
                ADMIN_SESSIONS[token] = db_sess
            return True
    return False

def _revoke_admin_session(token):
    if not token:
        return
    with ADMIN_SESSION_LOCK:
        ADMIN_SESSIONS.pop(token, None)
    if _persist_sessions_enabled():
        _delete_session_db(token)

def _check_rate_limit(bucket_key):
    now = time.time()
    with RATE_LIMIT_LOCK:
        entry = RATE_LIMIT_BUCKETS.get(bucket_key)
        if not entry:
            return True, 0
        if entry.get("blocked_until", 0) > now:
            return False, int(entry["blocked_until"] - now) + 1
        return True, 0

def _record_failure(bucket_key, max_failures=5, window_sec=60, block_sec=60):
    now = time.time()
    with RATE_LIMIT_LOCK:
        entry = RATE_LIMIT_BUCKETS.setdefault(bucket_key, {"fails": [], "blocked_until": 0})
        entry["fails"] = [ts for ts in entry["fails"] if now - ts <= window_sec]
        entry["fails"].append(now)
        if len(entry["fails"]) >= max_failures:
            entry["blocked_until"] = now + block_sec
            entry["fails"] = []
            return True
    return False

def _clear_failures(bucket_key):
    with RATE_LIMIT_LOCK:
        RATE_LIMIT_BUCKETS.pop(bucket_key, None)

def get_cached_api(key):
    with CACHE_LOCK:
        return RESPONSE_CACHE.get(key)

def set_cached_api(key, data):
    with CACHE_LOCK:
        RESPONSE_CACHE[key] = data

def clear_api_cache():
    with CACHE_LOCK:
        RESPONSE_CACHE.clear()

# Đảm bảo in tiếng Việt & emoji trên Windows không bị lỗi cp1252
if sys.platform.startswith("win"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

PORT = int(os.environ.get("PORT", 8000))
STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")

# Cấu hình Tài khoản Quản trị viên (Admin Authentication)
ADMIN_USERNAME = os.environ.get("ADMIN_USERNAME", "admin")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "admin123")
OWNER_KEY_FILE = os.path.join(os.path.dirname(__file__), ".admin_owner_key")

def _get_configured_owner_key():
    """Đọc khóa chủ sở hữu bí mật dành cho môi trường Cloud (tối thiểu 16 ký tự).
    Ưu tiên biến môi trường ADMIN_OWNER_KEY, sau đó tới tệp riêng .admin_owner_key (ngoài static/)."""
    env_key = (os.environ.get("ADMIN_OWNER_KEY") or "").strip()
    if len(env_key) >= 16:
        return env_key
    if os.path.exists(OWNER_KEY_FILE):
        try:
            with open(OWNER_KEY_FILE, "r", encoding="utf-8") as f:
                file_key = f.read().strip()
                if len(file_key) >= 16:
                    return file_key
        except Exception:
            pass
    return ""

class SmartParkingHandler(http.server.SimpleHTTPRequestHandler):
    # Kích hoạt HTTP/1.1 để giữ kết nối Persistent Keep-Alive cho Cloudflare Tunnel
    protocol_version = "HTTP/1.1"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=STATIC_DIR, **kwargs)

    def end_headers(self):
        path = self.path.split("?")[0].lower()
        # Cho phép Cloudflare CDN và trình duyệt cache ảnh tĩnh để tải mượt mà, không bị nghẽn đường hầm
        if path.startswith("/img/") or path.endswith((".jpg", ".jpeg", ".png", ".webp", ".svg", ".ico", ".gif")):
            self.send_header("Cache-Control", "public, max-age=86400")
        elif path.startswith(("/css/", "/js/")):
            self.send_header("Cache-Control", "no-cache, must-revalidate")
        else:
            self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
            self.send_header("Pragma", "no-cache")
            self.send_header("Expires", "0")
        self.send_header("Access-Control-Allow-Origin", "*")
        super().end_headers()

    def _send_json(self, data, status=HTTPStatus.OK):
        response_body = json.dumps(data, ensure_ascii=False, default=str).encode("utf-8")
        
        # Tối ưu hóa hiệu năng: Tự động nén Gzip cho phản hồi JSON để giảm 85% dung lượng truyền tải
        accept_encoding = self.headers.get("Accept-Encoding", "")
        if "gzip" in accept_encoding and len(response_body) > 500:
            compressed = gzip.compress(response_body, compresslevel=6)
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Content-Length", str(len(compressed)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, OPTIONS, PATCH")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Admin-Token, X-Admin-Owner-Key, Authorization")
            self.end_headers()
            self.wfile.write(compressed)
            return

        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(response_body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, OPTIONS, PATCH")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Admin-Token, X-Admin-Owner-Key, Authorization")
        self.end_headers()
        self.wfile.write(response_body)

    def _get_client_ip(self):
        cf_ip = (self.headers.get("Cf-Connecting-Ip") or "").strip()
        if cf_ip:
            return cf_ip
        xff = (self.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
        if xff:
            return xff
        return (self.client_address[0] if self.client_address else "") or "unknown"

    def _get_admin_token(self):
        token = (self.headers.get("X-Admin-Token") or "").strip()
        if token:
            return token
        auth_h = (self.headers.get("Authorization") or "").strip()
        if auth_h.lower().startswith("bearer "):
            return auth_h[7:].strip()
        return ""

    def _is_local_request(self):
        """Chỉ chấp nhận request mở trực tiếp trên máy chủ (http://localhost:8000).
        Request đi qua Cloudflare Tunnel cũng tới từ 127.0.0.1 nhưng luôn mang header
        Cf-Connecting-Ip / X-Forwarded-For và Host = *.trycloudflare.com -> bị loại."""
        client_ip = (self.client_address[0] if self.client_address else "") or ""
        if client_ip not in ("127.0.0.1", "::1", "::ffff:127.0.0.1"):
            return False
        for h in ("Cf-Connecting-Ip", "Cf-Ray", "Cf-Visitor", "X-Forwarded-For", "X-Real-Ip", "Forwarded"):
            if self.headers.get(h):
                return False
        host = (self.headers.get("Host", "") or "").strip().lower()
        if host.startswith("["):
            hostname = host.split("]")[0] + "]"
        else:
            hostname = host.split(":")[0]
        return hostname in ("localhost", "127.0.0.1", "[::1]")

    def _has_valid_owner_key(self):
        """Cho phép máy của chủ sở hữu mở cổng Quản trị trên Cloud khi gửi đúng X-Admin-Owner-Key.
        Mọi truy cập không có khóa hoặc sai khóa đều bị chặn 403 và giới hạn tần suất chống dò quét."""
        configured = _get_configured_owner_key()
        if not configured:
            return False
        provided = (self.headers.get("X-Admin-Owner-Key") or "").strip()
        if not provided:
            return False
        client_ip = self._get_client_ip()
        gate_rate_key = f"owner_key:{client_ip}"
        allowed, _ = _check_rate_limit(gate_rate_key)
        if not allowed:
            return False
        if hmac.compare_digest(provided, configured):
            _clear_failures(gate_rate_key)
            return True
        tripped = _record_failure(gate_rate_key)
        if tripped:
            database.log_security_event(
                "SECURITY_OWNER_KEY_LIMIT",
                f"Cảnh báo bảo mật: IP {client_ip} gửi sai khóa chủ sở hữu Admin 5 lần liên tiếp (tạm khóa 60 giây).",
            )
        return False

    def _is_admin_gate_open(self):
        # Cổng /admin mở công khai để Giảng viên & Quản trị viên truy cập trực tiếp từ mọi thiết bị;
        # toàn bộ thao tác quản trị được bảo vệ bằng Đăng nhập tài khoản + Session Token (X-Admin-Token, TTL 8h) + Rate Limit (HTTP 429).
        return True

    def _is_admin_authorized(self):
        return _validate_admin_session(self._get_admin_token())

    def _require_admin(self):
        if not _validate_admin_session(self._get_admin_token()):
            self._send_json({
                "success": False,
                "unauthorized": True,
                "requires_login": True,
                "message": "Vui lòng đăng nhập tài khoản Quản trị viên để thực hiện thao tác này!"
            }, status=HTTPStatus.UNAUTHORIZED)
            return False
        return True

    def do_OPTIONS(self):
        self.send_response(HTTPStatus.NO_CONTENT)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, OPTIONS, PATCH")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Admin-Token, X-Admin-Owner-Key, Authorization")
        self.end_headers()

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        query = urllib.parse.parse_qs(parsed.query)

        # 1. API: Danh sách bãi đỗ xe (hỗ trợ lọc theo Điểm Đến GPS, Phường, Nhóm nhu cầu & Tìm kiếm)
        if path == "/api/lots":
            if database._maybe_expire_overdue() > 0:
                clear_api_cache()
            ward = query.get("ward", [None])[0]
            category = query.get("category", [None])[0]
            search = query.get("search", [None])[0]
            dest_lat = query.get("lat", [None])[0]
            dest_lng = query.get("lng", [None])[0]

            # In-Memory Cache cho request mặc định: phản hồi tức thì < 1ms
            is_default = not any([ward, category, search, dest_lat, dest_lng])
            if is_default:
                cached = get_cached_api("default_lots")
                if cached:
                    self._send_json(cached)
                    return

            lots = database.get_all_parking_lots(ward, category, search, dest_lat, dest_lng)
            wards = database.get_wards()
            categories = database.get_categories()
            destinations = database.get_popular_destinations()
            res_data = {
                "success": True, 
                "lots": lots, 
                "wards": wards, 
                "categories": categories,
                "destinations": destinations
            }
            if is_default:
                set_cached_api("default_lots", res_data)
            self._send_json(res_data)
            return

        # 1.1 API: Danh sách Điểm đến nổi tiếng (In-Memory Cache)
        if path == "/api/destinations":
            cat = query.get("cat", [None])[0]
            search_dest = query.get("search", [None])[0]
            is_default = not cat and not search_dest
            if is_default:
                cached = get_cached_api("destinations")
                if cached:
                    self._send_json(cached)
                    return

            destinations = database.get_popular_destinations(cat, search_dest)
            res_data = {"success": True, "destinations": destinations}
            if is_default:
                set_cached_api("destinations", res_data)
            self._send_json(res_data)
            return

        # 1.2 API: Danh sách các Phường, Danh mục và Thống kê tổng quan
        if path == "/api/meta":
            wards = database.get_wards()
            categories = database.get_categories()
            summary = database.get_system_meta()
            self._send_json({"success": True, "wards": wards, "categories": categories, "summary": summary})
            return

        # 1.3 API: Geocode địa chỉ cụ thể / số nhà / tên đường phố
        if path == "/api/geocode":
            address_query = query.get("query", [""])[0]
            result = database.geocode_address(address_query)
            self._send_json({"success": True, "result": result})
            return

        # 2. API: Chi tiết bãi đỗ xe (Chỉ Admin mới xem được biển số xe đang đỗ)
        if path.startswith("/api/lots/") and path.endswith("/slots"):
            parts = path.strip("/").split("/")
            lot_id = int(parts[2])
            floor = query.get("floor", [None])[0]
            slots = database.get_slots_by_lot(lot_id, floor, include_vehicle=self._is_admin_authorized())
            lot = database.get_lot_by_id(lot_id)
            self._send_json({"success": True, "lot": lot, "slots": slots})
            return

        # 3. API: Tra cứu vé đỗ xe bảo mật (Bắt buộc Mã vé/Biển số + 4 số cuối SĐT, có Rate Limit)
        if path == "/api/bookings/lookup" or path.startswith("/api/bookings/"):
            client_ip = self._get_client_ip()
            rate_key = f"lookup:{client_ip}"
            allowed, retry_after = _check_rate_limit(rate_key)
            if not allowed:
                self._send_json({
                    "success": False,
                    "rate_limited": True,
                    "message": f"Bạn đã tra cứu sai quá nhiều lần. Vui lòng thử lại sau {retry_after} giây!"
                }, status=HTTPStatus.TOO_MANY_REQUESTS)
                return

            if path == "/api/bookings/lookup":
                lookup_query = urllib.parse.unquote(query.get("query", [""])[0]).strip()
            else:
                parts = path.strip("/").split("/")
                lookup_query = urllib.parse.unquote(parts[2] if len(parts) >= 3 else "").strip()

            phone4 = re.sub(r"\D", "", str(query.get("phone4", [""])[0]))
            if not lookup_query or len(phone4) != 4:
                self._send_json({
                    "success": False,
                    "requires_phone4": True,
                    "message": "Vui lòng nhập đầy đủ Biển số xe (hoặc Mã vé) và đúng 4 số cuối SĐT chủ xe!"
                }, status=HTTPStatus.BAD_REQUEST)
                return

            booking = database.lookup_booking_secure(lookup_query, phone4)
            if booking:
                _clear_failures(rate_key)
                self._send_json({"success": True, "booking": booking})
            else:
                tripped = _record_failure(rate_key)
                if tripped:
                    database.log_security_event(
                        "SECURITY_LOOKUP_LIMIT",
                        f"Cảnh báo bảo mật: IP {client_ip} tra cứu vé thất bại 5 lần liên tiếp (tạm khóa 60 giây)."
                    )
                self._send_json({
                    "success": False,
                    "message": "Không tìm thấy vé khớp với thông tin và 4 số cuối SĐT đã nhập!"
                }, status=HTTPStatus.NOT_FOUND)
            return

        # 3.9 API: Kiểm tra trạng thái xác thực Admin
        if path == "/api/admin/verify":
            if self._is_admin_authorized():
                self._send_json({"success": True, "authorized": True, "username": ADMIN_USERNAME})
            else:
                self._send_json({"success": False, "authorized": False, "requires_login": True}, status=HTTPStatus.UNAUTHORIZED)
            return

        # 4. API: Thống kê quản trị (Admin Dashboard - Bắt buộc xác thực Admin)
        if path == "/api/admin/stats":
            if not self._require_admin():
                return
            lot_id = query.get("lot_id", [None])[0]
            if lot_id:
                lot_id = int(lot_id)
            days_q = query.get("days", ["14"])[0]
            ward_q = query.get("ward", [None])[0]
            stats = database.get_admin_stats(lot_id=lot_id, days=days_q, ward=ward_q)
            self._send_json({"success": True, "stats": stats})
            return

        # 4.1 API: Danh sách đặt chỗ (Admin Management - Bắt buộc xác thực Admin)
        if path == "/api/admin/bookings":
            if not self._require_admin():
                return
            limit = query.get("limit", [200])[0]
            try:
                limit = int(limit)
            except Exception:
                limit = 200
            bookings = database.get_all_bookings(limit=limit)
            self._send_json({"success": True, "bookings": bookings})
            return

        # 4.2 API: Nhật ký hoạt động đầy đủ (Admin Management - Bắt buộc xác thực Admin)
        if path == "/api/admin/logs":
            if not self._require_admin():
                return
            limit = query.get("limit", [150])[0]
            action_filter = query.get("action", [None])[0]
            search_kw = query.get("q", [None])[0]
            try:
                limit = int(limit)
            except Exception:
                limit = 150
            logs = database.get_activity_logs(limit=limit, action_filter=action_filter, search_kw=search_kw)
            self._send_json({"success": True, "logs": logs})
            return

        # Phục vụ file tĩnh mặc định
        if path == "/":
            self.path = "/index.html"
        elif path in ("/admin", "/admin/"):
            self.path = "/admin.html"
        return super().do_GET()

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        # Đọc body JSON
        content_length = int(self.headers.get("Content-Length", 0))
        post_data = self.rfile.read(content_length)
        data = {}
        if post_data:
            try:
                data = json.loads(post_data.decode("utf-8"))
            except Exception:
                pass

        # 0. API: Đăng nhập Quản trị viên (Tài khoản + Mật khẩu + Session Token + Rate Limit 429)
        if path == "/api/admin/login":
            client_ip = self._get_client_ip()
            login_rate_key = f"admin_login:{client_ip}"
            allowed, retry_after = _check_rate_limit(login_rate_key)
            if not allowed:
                self._send_json({
                    "success": False,
                    "rate_limited": True,
                    "message": f"Đăng nhập sai quá nhiều lần. Vui lòng thử lại sau {retry_after} giây!"
                }, status=HTTPStatus.TOO_MANY_REQUESTS)
                return

            username = str(data.get("username", "")).strip()
            password = str(data.get("password", "")).strip()
            valid_user = hmac.compare_digest(username.lower(), ADMIN_USERNAME.lower())
            valid_pw = hmac.compare_digest(password, ADMIN_PASSWORD)
            if valid_user and valid_pw:
                _clear_failures(login_rate_key)
                token = _create_admin_session(ADMIN_USERNAME)
                database.log_security_event("ADMIN_LOGIN", f"Quản trị viên {ADMIN_USERNAME} đăng nhập phiên làm việc từ localhost.")
                self._send_json({
                    "success": True,
                    "token": token,
                    "username": ADMIN_USERNAME,
                    "message": "Đăng nhập Quản trị viên thành công!"
                })
            else:
                _record_failure(login_rate_key)
                database.log_security_event("ADMIN_LOGIN_FAILED", f"Cảnh báo: Thử đăng nhập Admin thất bại từ {client_ip} (user: {username or '--'}).")
                self._send_json({
                    "success": False,
                    "message": "Sai tài khoản hoặc mật khẩu Quản trị viên!"
                }, status=HTTPStatus.UNAUTHORIZED)
            return

        # 0.1 API: Đăng xuất Quản trị viên (hủy Session Token)
        if path == "/api/admin/logout":
            _revoke_admin_session(self._get_admin_token())
            self._send_json({"success": True, "message": "Đã đăng xuất phiên Quản trị!"})
            return

        # 1. API: Đặt chỗ mới
        if path == "/api/bookings":
            result = database.create_booking(data)
            if result.get("success"):
                clear_api_cache()
                status = HTTPStatus.OK
            elif result.get("conflict"):
                status = HTTPStatus.CONFLICT
            else:
                status = HTTPStatus.BAD_REQUEST
            self._send_json(result, status=status)
            return

        # 2. API: Check-in tại barrier (Chỉ Admin / Nhân viên cổng đã đăng nhập)
        if path == "/api/checkin":
            if not self._require_admin():
                return
            code = data.get("booking_code", "")
            result = database.checkin_ticket(code)
            if result.get("success"):
                clear_api_cache()
            self._send_json(result)
            return

        # 3. API: Check-out rời bãi (Chỉ Admin / Nhân viên cổng đã đăng nhập, có kiểm soát phạt quá giờ)
        if path == "/api/checkout":
            if not self._require_admin():
                return
            code = data.get("booking_code", "")
            confirm_overtime = bool(data.get("confirm_overtime", False))
            result = database.checkout_ticket(code, confirm_overtime=confirm_overtime)
            if result.get("success"):
                clear_api_cache()
                status = HTTPStatus.OK
            elif result.get("overtime_required"):
                status = HTTPStatus.CONFLICT
            else:
                status = HTTPStatus.BAD_REQUEST
            self._send_json(result, status=status)
            return

        # 4. API: Cập nhật trạng thái slot thủ công (Admin - Bắt buộc xác thực Admin)
        if path.startswith("/api/admin/slots/") and path.endswith("/status"):
            if not self._require_admin():
                return
            parts = path.strip("/").split("/")
            slot_id = int(parts[3])
            new_status = data.get("status", "available")
            result = database.update_slot_status(slot_id, new_status)
            if result.get("success"):
                clear_api_cache()
            status = HTTPStatus.OK if result.get("success") else HTTPStatus.BAD_REQUEST
            self._send_json(result, status=status)
            return

        # 4.2 API: Admin cập nhật đơn giá theo giờ của bãi đỗ
        if path.startswith("/api/admin/lots/") and path.endswith("/rate"):
            if not self._require_admin():
                return
            parts = path.strip("/").split("/")
            lot_id = int(parts[3])
            result = database.update_lot_hourly_rate(lot_id, data.get("hourly_rate"))
            if result.get("success"):
                clear_api_cache()
            status = HTTPStatus.OK if result.get("success") else HTTPStatus.BAD_REQUEST
            self._send_json(result, status=status)
            return

        # 4.3 API: Admin quét & thu hồi các đơn tiền mặt quá 30p không vào bãi
        if path == "/api/admin/bookings/expire-overdue":
            if not self._require_admin():
                return
            result = database.expire_overdue_bookings()
            if result.get("expired_count", 0) > 0:
                clear_api_cache()
            self._send_json(result)
            return

        # 4.4 API: Admin hủy đơn đặt chỗ / thu hồi ô giữ chỗ
        if path.startswith("/api/admin/bookings/") and path.endswith("/cancel"):
            if not self._require_admin():
                return
            parts = path.strip("/").split("/")
            if len(parts) == 5 and parts[3].isdigit():
                booking_id = int(parts[3])
                result = database.cancel_booking(booking_id, reason=data.get("reason"))
                if result.get("success"):
                    clear_api_cache()
                status = HTTPStatus.OK if result.get("success") else HTTPStatus.BAD_REQUEST
                self._send_json(result, status=status)
                return

        # 5. API: Reset demo data (Admin - Bắt buộc xác thực Admin)
        if path == "/api/admin/reset":
            if not self._require_admin():
                return
            cur_tok = self._get_admin_token()
            database.init_db(force_reset=True)
            if _persist_sessions_enabled() and cur_tok:
                with ADMIN_SESSION_LOCK:
                    sess = ADMIN_SESSIONS.get(cur_tok)
                if sess:
                    _save_session_db(cur_tok, sess["username"], sess["expires_at"])
            clear_api_cache()
            self._send_json({"success": True, "message": "Đã khôi phục dữ liệu demo ban đầu thành công!"})
            return

        # 6. API: Admin cập nhật thông tin khách hàng đặt chỗ (POST fallback - Bắt buộc xác thực Admin)
        if self._handle_admin_update_booking(path, data):
            return

        self._send_json({"error": "Endpoint not found"}, status=HTTPStatus.NOT_FOUND)

    def _handle_admin_update_booking(self, path, data):
        if not path.startswith("/api/admin/bookings/"):
            return False
        parts = path.strip("/").split("/")
        if len(parts) == 4 and parts[3].isdigit():
            if not self._require_admin():
                return True
            booking_id = int(parts[3])
            result = database.update_booking_user_info(
                booking_id=booking_id,
                customer_name=data.get("customer_name"),
                customer_phone=data.get("customer_phone"),
                license_plate=data.get("license_plate"),
                vehicle_type=data.get("vehicle_type")
            )
            if result.get("success"):
                clear_api_cache()
            status = HTTPStatus.OK if result.get("success") else HTTPStatus.BAD_REQUEST
            self._send_json(result, status=status)
            return True
        return False

    def do_PUT(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        content_length = int(self.headers.get("Content-Length", 0))
        post_data = self.rfile.read(content_length)
        data = {}
        if post_data:
            try:
                data = json.loads(post_data.decode("utf-8"))
            except Exception:
                pass

        # API: Admin cập nhật thông tin khách hàng / đặt chỗ (PUT - Bắt buộc xác thực Admin)
        if self._handle_admin_update_booking(path, data):
            return

        self._send_json({"error": "Endpoint not found"}, status=HTTPStatus.NOT_FOUND)

def run():
    database.init_db()
    server_address = ("", PORT)
    httpd = http.server.ThreadingHTTPServer(server_address, SmartParkingHandler)
    print("================================================================")
    print("SMART PARKING WEB APP - IS60A QLDA CNTT")
    print(f"Server dang chay tai: http://localhost:{PORT}")
    print("Nhan Ctrl + C de dung may chu")
    print("================================================================")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nDang tat may chu...")
        httpd.server_close()

if __name__ == "__main__":
    run()
