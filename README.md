# SmartParking.vn — Hệ thống Đặt chỗ & Điều phối Đỗ xe Thông minh Hà Nội (Nhóm 06)

> **Học phần:** Quản lý Dự án Công nghệ Thông tin (`261IS60A06`) — Học viện Ngân hàng  
> **Giảng viên hướng dẫn:** TS. Đinh Trọng Hiếu  
> **Nhóm thực hiện (Nhóm 06):** Nguyễn Thị Tiểu Yến (PM) · Nguyễn Anh Bảo (BA) · Lê Hương Giang (QA/QC) · Đỗ Minh Hoàn (UI/UX & Frontend) · Nguyễn Quang Minh (Backend & CSDL)

---

## 1. Đường dẫn Triển khai Trực tuyến 24/7 (PythonAnywhere WSGI)
* **Cổng Người dùng công khai (`/`):** https://smartparking06.pythonanywhere.com/
* **Cổng Quản trị Điều hành độc lập (`/admin`):** https://smartparking06.pythonanywhere.com/admin
  * *Tài khoản demo chấm bài:* `admin` / `admin123`

---

## 2. Quy mô Dữ liệu & Kiến trúc Kỹ thuật
* **Quy mô thực tế (sau CR-01):** **110** tổ hợp bãi đỗ xe thương mại – công cộng trọng điểm, **6.312** vị trí đỗ chuẩn hóa, **110** địa điểm lớn tham chiếu phủ đều **22** phường nội thành Hà Nội (0 bãi công vụ).
* **Kiến trúc Zero-Dependency:**
  * **Backend:** `Python 3.12` chuẩn (không phụ thuộc framework ngoài), cung cấp **21 điểm cuối RESTful JSON** (`10 GET`, `10 POST`, `1 PUT`), nén Gzip tự động, cầu nối WSGI (`wsgi_app.py`).
  * **Cơ sở dữ liệu:** `SQLite 3.49.1` chế độ **WAL** kết hợp khóa giao dịch ghi nguyên tử **`BEGIN IMMEDIATE`** chống đặt trùng tuyệt đối (`HTTP 409`).
  * **Frontend:** `HTML5 / CSS3 / Vanilla JavaScript` thuần (không thư viện ngoài), tách biệt hoàn toàn **02 phân hệ**:
    1. **Phân hệ Người dùng (`/`):** Tìm kiếm điểm đến đa tầng (có/không dấu), gợi ý bãi đỗ theo công thức Haversine bán kính đi bộ `≤ 500m`, sơ đồ ô đỗ 2D ẩn 100% biển số xe, đặt chỗ nhận Vé điện tử QR, tra cứu vé bảo mật bằng **04 số cuối SĐT** + che ẩn PII + Rate Limit (`HTTP 429`).
    2. **Phân hệ Quản trị (`/admin`):** Loại bỏ hoàn toàn tính năng đặt chỗ; gồm **05 mô-đun vận hành** (*Tổng quan Executive với 04 biểu đồ SVG lọc tức thì `<5ms` theo kỳ/khoảng ngày/22 phường*, *Điều hành Barrier Check-in/Check-out & thu phụ phí quá giờ 30.000đ/10p + xuất CSV*, *Sơ đồ 2D hiện biển số & khóa bảo trì*, *Quản lý 110 bãi & điều chỉnh đơn giá*, *Nhật ký kiểm toán an ninh*). Bảo vệ bằng phiên **`X-Admin-Token`** (TTL 8 giờ), chặn API chưa xác thực (`HTTP 401`) và giới hạn tần suất (`HTTP 429`).

---

## 3. Cấu trúc Mã nguồn
```text
├── app.py                   # Máy chủ HTTP đa luồng & 21 điểm cuối RESTful JSON
├── database.py              # Lược đồ SQLite WAL, khóa BEGIN IMMEDIATE, nghiệp vụ & thống kê
├── wsgi_app.py              # Bộ điều hợp WSGI triển khai 24/7 trên PythonAnywhere
├── test_app.py              # Bộ kiểm thử tự động (12 nhóm kịch bản / 23 chốt kiểm tra)
├── smart_parking.db         # Cơ sở dữ liệu SQLite chuẩn hóa (110 bãi / 6.312 ô)
├── curated_facilities.json  # Danh mục 110 bãi đỗ trọng điểm tại 22 phường Hà Nội
├── all_destinations.json    # Danh mục 110 địa điểm lớn tham chiếu
└── static/
    ├── index.html           # Cổng Người dùng công khai (/)
    ├── admin.html           # Cổng Quản trị Điều hành độc lập (/admin)
    ├── css/                 # styles.css (User) & admin.css (Admin)
    ├── js/                  # app.js (User) & admin.js (Admin + Instant SVG Analytics)
    └── img/landmarks/       # Bộ ảnh địa danh thực tế cho 110 bãi đỗ
```

---

## 4. Hướng dẫn Chạy cục bộ & Kiểm thử tự động
Yêu cầu: **Python 3.10+** (không cần cài đặt thêm thư viện bên ngoài).

```bash
# 1. Chạy máy chủ ứng dụng cục bộ tại http://localhost:8000
python app.py

# 2. Chạy toàn bộ bộ kiểm thử tự động (tích hợp, đa luồng 409, bảo mật 401/429 & WSGI)
python test_app.py
```
