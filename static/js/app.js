function extractLandmarkLabel(lotName) {
  if (!lotName) return "";
  let name = lotName
    .replace(/^(Tầng hầm đỗ xe|Tầng hầm để xe|Bãi đỗ xe Nội khu|Nhà xe & Bãi đỗ xe|Bãi đỗ xe Điểm tham quan|Bãi đỗ xe TTTM|Bãi đỗ xe|Tầng hầm|Nhà xe)\s+/i, "")
    .replace(/\s*\(Hầm.*?\)/i, "")
    .replace(/\s*\(Cổng.*?\)/i, "")
    .replace(/\s*\(Khuôn viên.*?\)/i, "")
    .trim();
  return name;
}

/**
 * SMART PARKING WEB APPLICATION - CLIENT LOGIC
 * Nền tảng Đặt chỗ Đỗ xe Thông minh & Điều phối Giao thông Đô thị Hà Nội
 */

const API_BASE = "";

// Trình bao bọc an toàn cho SessionStorage (ngăn chặn crash SecurityError trên Safari iOS Private Browsing)
function safeGetStorage(key) {
  try {
    return (typeof window !== "undefined" && window.sessionStorage) ? window.sessionStorage.getItem(key) : null;
  } catch (e) {
    return null;
  }
}

function safeSetStorage(key, val) {
  try {
    if (typeof window !== "undefined" && window.sessionStorage) window.sessionStorage.setItem(key, val);
  } catch (e) {}
}

function safeRemoveStorage(key) {
  try {
    if (typeof window !== "undefined" && window.sessionStorage) window.sessionStorage.removeItem(key);
  } catch (e) {}
}

function safeGetLocal(key) {
  try {
    return (typeof window !== "undefined" && window.localStorage) ? window.localStorage.getItem(key) : null;
  } catch (e) {
    return null;
  }
}

function safeSetLocal(key, val) {
  try {
    if (typeof window !== "undefined" && window.localStorage) window.localStorage.setItem(key, val);
  } catch (e) {}
}

function safeRemoveLocal(key) {
  try {
    if (typeof window !== "undefined" && window.localStorage) window.localStorage.removeItem(key);
  } catch (e) {}
}

// Nếu truy cập trang chủ kèm #admin_key=..., lưu khóa và chuyển hướng sang Cổng Quản trị chuyên biệt /admin
(function bootstrapOwnerGateKey() {
  try {
    if (typeof window === "undefined" || !window.location.hash) return;
    const rawHash = window.location.hash.slice(1);
    const params = new URLSearchParams(rawHash);
    if (!params.has("admin_key")) return;
    const val = (params.get("admin_key") || "").trim();
    if (!val || val.toLowerCase() === "off" || val.toLowerCase() === "clear") {
      safeRemoveLocal("sp_owner_key");
      safeRemoveStorage("sp_admin_token");
      if (window.history && window.history.replaceState) {
        window.history.replaceState(null, "", window.location.pathname + window.location.search);
      }
    } else {
      safeSetLocal("sp_owner_key", val);
      window.location.replace("/admin");
    }
  } catch (e) {}
})();

// State
let appState = {
  activeTab: "booking",
  lots: [],
  allDestinations: [],        // Toàn bộ danh sách điểm đến
  filteredDestinations: [],   // Danh sách điểm đến sau khi lọc theo danh mục / từ khóa
  selectedDestination: null,
  destSelectedCat: null,      // Mặc định KHÔNG chọn danh mục nào -> Ẩn danh sách đề xuất để web gọn gàng
  destSearchKeyword: "",
  selectedCategory: "all",
  selectedWard: "all",
  searchKeyword: "",
  currentLot: null,
  currentFloor: "Tầng G",
  slots: [],
  selectedSlot: null,
  adminStats: null,
  adminBookings: [],
  revealedPhones: {},
  adminSelectedLotId: null,
  adminToken: safeGetStorage("sp_admin_token"),
  adminVerified: false,
  activeBooking: null
};

// Khởi chạy an toàn toàn bộ ứng dụng
function initApp() {
  try {
    initAdminAuthUI();
  } catch (err) {
    console.error("Lỗi initAdminAuthUI:", err);
  }
  try {
    initNavigation();
  } catch (err) {
    console.error("Lỗi initNavigation:", err);
  }
  try {
    initEventListeners();
  } catch (err) {
    console.error("Lỗi initEventListeners:", err);
  }
  try {
    loadDestinations();
  } catch (err) {
    console.error("Lỗi loadDestinations:", err);
  }
  try {
    loadParkingLots();
  } catch (err) {
    console.error("Lỗi loadParkingLots:", err);
  }
}

// Chạy tức thì nếu DOM đã sẵn sàng (ngăn chặn Safari iOS bỏ lỡ sự kiện DOMContentLoaded khi tải nhanh qua Tunnel)
if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", initApp);
} else {
  initApp();
}

// Hỗ trợ Safari iOS phục hồi từ Back-Forward Cache (bfcache)
window.addEventListener("pageshow", (event) => {
  if (event.persisted || !appState.lots || appState.lots.length === 0) {
    initApp();
  }
});

// Quản trị hệ thống hiển thị khi mở trực tiếp trên máy Admin (localhost) hoặc trình duyệt đã gắn khóa chủ sở hữu riêng.
// Người dùng thường truy cập qua link online chỉ thấy chức năng User (gỡ hoàn toàn thành phần Admin khỏi DOM).
const IS_LOCAL_HOST = ["localhost", "127.0.0.1", "::1", "[::1]"].includes(window.location.hostname);
let OWNER_GATE_KEY = safeGetLocal("sp_owner_key") || "";
let IS_LOCAL_ADMIN = IS_LOCAL_HOST || Boolean(OWNER_GATE_KEY);

function initAdminAuthUI() {
  const adminBtn = document.getElementById("nav-btn-admin");
  if (IS_LOCAL_ADMIN) {
    if (adminBtn) adminBtn.style.display = "";
    return;
  }
  // Truy cập từ bên ngoài không có khóa: gỡ hẳn toàn bộ giao diện quản trị khỏi trang
  ["nav-btn-admin", "tab-admin", "admin-edit-booking-modal", "admin-login-modal"].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.remove();
  });
}

function getAdminHeaders() {
  const hdrs = {
    "Content-Type": "application/json",
    "X-Admin-Token": appState.adminToken || ""
  };
  if (OWNER_GATE_KEY) {
    hdrs["X-Admin-Owner-Key"] = OWNER_GATE_KEY;
  }
  return hdrs;
}

function handleAdminUnauthorized(msg) {
  appState.adminToken = null;
  appState.adminVerified = false;
  safeRemoveStorage("sp_admin_token");
  initAdminAuthUI();
  if (appState.activeTab === "admin") {
    switchTab("booking");
  }
  if (IS_LOCAL_ADMIN) {
    openAdminLoginModal();
  }
  showToast(msg || "Phiên Quản trị hết hạn hoặc chưa đăng nhập!", "error");
}

// 1. Quản lý Điều hướng Tab
function initNavigation() {
  const navBtns = document.querySelectorAll(".nav-tabs .nav-btn");
  navBtns.forEach(btn => {
    btn.addEventListener("click", () => {
      const tabTarget = btn.getAttribute("data-tab");
      if (tabTarget) switchTab(tabTarget);
    });
  });
}

async function verifyAdminSession() {
  if (!IS_LOCAL_ADMIN || !appState.adminToken) {
    appState.adminVerified = false;
    return false;
  }
  try {
    const res = await fetch(`${API_BASE}/api/admin/verify`, {
      headers: getAdminHeaders()
    });
    const data = await res.json();
    appState.adminVerified = Boolean(res.ok && data.authorized);
    return appState.adminVerified;
  } catch (err) {
    appState.adminVerified = false;
    return false;
  }
}

async function switchTab(tabId) {
  // Bảo mật: Chặn người dùng thường truy cập tab Quản trị Hệ thống
  if (tabId === "admin") {
    if (!IS_LOCAL_ADMIN) {
      return;
    }
    const ok = await verifyAdminSession();
    if (!ok) {
      openAdminLoginModal();
      return;
    }
  }

  appState.activeTab = tabId;

  // Cập nhật nút active
  document.querySelectorAll(".nav-btn").forEach(btn => {
    btn.classList.toggle("active", btn.getAttribute("data-tab") === tabId);
  });

  // Ẩn hiện tab pane
  document.querySelectorAll(".tab-pane").forEach(pane => {
    pane.classList.remove("active");
  });
  const targetPane = document.getElementById(`tab-${tabId}`);
  if (targetPane) targetPane.classList.add("active");

  // Tải dữ liệu tương ứng theo tab
  if (tabId === "booking") {
    loadParkingLots();
  } else if (tabId === "admin") {
    refreshAllAdminData();
  }
}

// 1.1 Tải toàn bộ danh sách Điểm đến từ máy chủ một lần duy nhất
async function loadDestinations() {
  try {
    const res = await fetch(`${API_BASE}/api/destinations`);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    if (data.success && Array.isArray(data.destinations)) {
      appState.allDestinations = data.destinations;
      syncDestinationCategoryCounts(data.destinations);
      applyDestinationFilters();
    }
  } catch (err) {
    console.error("Lỗi khi tải danh sách điểm đến:", err);
    const container = document.getElementById("dest-chips-container");
    if (container && (!appState.allDestinations || appState.allDestinations.length === 0)) {
      container.innerHTML = `
        <div style="font-size: 0.85rem; color: #94a3b8; padding: 0.5rem 0; display: flex; align-items: center; gap: 0.5rem;">
          <span>⚠️</span> Chưa tải được điểm đến gợi ý.
          <button type="button" onclick="loadDestinations()" style="background: none; border: none; color: #38bdf8; text-decoration: underline; cursor: pointer; font-size: 0.85rem; font-weight: 600;">
            Chạm để thử lại
          </button>
        </div>
      `;
    }
  }
}

// Chuẩn hóa tiếng Việt không dấu & loại bỏ dấu câu cho tìm kiếm siêu mượt
function stripAccents(str) {
  if (!str) return "";
  return str
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/đ/g, "d")
    .replace(/Đ/g, "D")
    .toLowerCase()
    .trim();
}

function cleanSearchText(str) {
  if (!str) return "";
  return stripAccents(str)
    .replace(/['"\.,\-_/():;&+#]/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

function compactSearchText(str) {
  if (!str) return "";
  return stripAccents(str).replace(/[\s'"\.,\-_/():;&+#]/g, "");
}

// Hàm lọc điểm đến tức thì ngay tại Client-side (Chỉ hiện khi bấm chọn danh mục hoặc gõ tìm kiếm)
function syncDestinationCategoryCounts(destinations) {
  const counts = {};
  destinations.forEach(d => {
    if (d.cat) counts[d.cat] = (counts[d.cat] || 0) + 1;
  });
  document.querySelectorAll(".dest-cat-btn[data-cat]").forEach(btn => {
    const cat = btn.getAttribute("data-cat");
    const baseLabel = btn.innerText.replace(/\s*\(\d+\)$/, "").trim();
    const num = cat === "all" ? destinations.length : (counts[cat] || 0);
    btn.innerText = `${baseLabel} (${num})`;
  });
}

function applyDestinationFilters() {
  const container = document.getElementById("dest-chips-container");

  // NẾU người dùng chưa chọn danh mục nào VÀ ô tìm kiếm đang trống -> Ẩn toàn bộ để web tối giản, thoáng đãng
  if (!appState.destSelectedCat && !appState.destSearchKeyword) {
    if (container) {
      container.style.display = "none";
      container.innerHTML = "";
    }
    return;
  }

  // Khi có danh mục hoặc có từ khóa tìm kiếm -> Mở rộng khung gợi ý
  if (container) {
    container.style.display = "flex";
  }

  let list = [...appState.allDestinations];

  // 1. Lọc theo danh mục đã chọn
  if (appState.destSelectedCat && appState.destSelectedCat !== "all") {
    list = list.filter(d => d.cat === appState.destSelectedCat);
  }

  // 2. Lọc theo từ khóa tìm kiếm (nếu đang chọn nhầm danh mục mà từ khóa khớp ở danh mục khác -> tự động mở rộng toàn bộ 110 địa điểm)
  if (appState.destSearchKeyword) {
    const rawKw = appState.destSearchKeyword.toLowerCase().trim();
    const cleanKw = cleanSearchText(rawKw);
    const compactKw = compactSearchText(rawKw);

    const matchFn = d => {
      const name = d.name.toLowerCase();
      const addr = d.address.toLowerCase();
      if (name.includes(rawKw) || addr.includes(rawKw)) return true;

      const cleanName = cleanSearchText(d.name);
      const cleanAddr = cleanSearchText(d.address);
      if (cleanName.includes(cleanKw) || cleanAddr.includes(cleanKw)) return true;

      if (compactKw.length >= 3 && compactSearchText(d.name).includes(compactKw)) return true;

      return false;
    };

    let matched = list.filter(matchFn);
    if (matched.length === 0 && appState.destSelectedCat && appState.destSelectedCat !== "all") {
      const globalMatched = appState.allDestinations.filter(matchFn);
      if (globalMatched.length > 0) {
        matched = globalMatched;
        appState.destSelectedCat = "all";
        document.querySelectorAll(".dest-cat-btn").forEach(btn => {
          btn.classList.toggle("active", btn.getAttribute("data-cat") === "all");
        });
      }
    }
    list = matched;
  }

  appState.filteredDestinations = list;
  renderDestinationChips(list);

  // Nếu điểm đến đang chọn không còn nằm trong danh sách hiển thị, hủy chọn mà KHÔNG spam thông báo
  if (appState.selectedDestination && !String(appState.selectedDestination.id).startsWith('geo_') && !list.some(d => d.id == appState.selectedDestination.id)) {
    clearSelectedDestination(false);
  }
}

// Bấm nút chuyển đổi Danh mục điểm đến (Hỗ trợ bấm lại để thu gọn Toggle)
function filterDestinationCategory(cat) {
  // Nếu bấm lại vào chính danh mục đang mở -> Thu gọn danh sách lại (Toggle off)
  if (appState.destSelectedCat === cat) {
    appState.destSelectedCat = null;
    document.querySelectorAll(".dest-cat-btn").forEach(btn => btn.classList.remove("active"));
    const container = document.getElementById("dest-chips-container");
    if (container) {
      container.style.display = "none";
      container.innerHTML = "";
    }
    if (!appState.selectedDestination) {
      appState.selectedCategory = "all";
      loadParkingLots();
    }
    return;
  }

  appState.destSelectedCat = cat;

  // Cập nhật giao diện nút tab danh mục đang chọn
  document.querySelectorAll(".dest-cat-btn").forEach(btn => {
    const fn = btn.getAttribute("onclick") || "";
    btn.classList.toggle("active", fn.includes(`'${cat}'`));
  });

  // Lọc và hiển thị danh sách chips gợi ý theo danh mục
  applyDestinationFilters();

  // ĐỒNG BỘ BÃI XE PHÍA DƯỚI
  if (!appState.selectedDestination) {
    const catMap = {
      all: "all",
      residential: "residential_lot",
      highrise_corp: "office_building",
      school: "campus_lot",
      hospital: "hospital_lot",
      food_mall: "mall_basement",
      tourism_sight: "tourism_lot"
    };
    appState.selectedCategory = catMap[cat] || "all";
    loadParkingLots();
  }
}

// Tìm kiếm điểm đến tức thời (khi gõ hoặc xóa chữ)
let destSearchTimer = null;
function handleSearchDestinations() {
  const input = document.getElementById("dest-search-input");
  appState.destSearchKeyword = input ? input.value.trim() : "";
  // Lọc ngay chips gợi ý
  applyDestinationFilters();

  // Tìm kiếm song song danh sách bãi xe sau khi người dùng dừng gõ 350ms (nếu chưa định vị cụ thể)
  clearTimeout(destSearchTimer);
  destSearchTimer = setTimeout(() => {
    const val = input ? input.value.trim() : "";
    if (val.length >= 2 && !appState.selectedDestination) {
      appState.searchKeyword = val;
      loadParkingLots();
    } else if (val.length === 0 && !appState.selectedDestination) {
      appState.searchKeyword = "";
      loadParkingLots();
    }
  }, 350);
}

// Tìm kiếm nhanh qua gợi ý chip 1-click
function quickSearchAddress(addressText) {
  const input = document.getElementById("dest-search-input");
  if (input) {
    input.value = addressText;
  }
  handleGeocodeSearch();
}

// Định vị địa chỉ cụ thể / số nhà / tên đường phố tại Hà Nội
async function handleGeocodeSearch() {
  const input = document.getElementById("dest-search-input");
  const query = input ? input.value.trim() : "";
  if (!query) {
    showToast("Vui lòng nhập số nhà, tên đường hoặc địa chỉ cần tìm!", "info");
    return;
  }

  const searchBtn = document.getElementById("btn-geocode-search");
  const origBtnContent = searchBtn ? searchBtn.innerHTML : "";
  if (searchBtn) {
    searchBtn.innerHTML = `<span>⏳</span> Đang tìm kiếm...`;
    searchBtn.disabled = true;
  }

  try {
    const res = await fetch(`${API_BASE}/api/geocode?query=${encodeURIComponent(query)}`);
    const data = await res.json();
    if (data.success && data.result && data.result.found) {
      const geo = data.result;
      const customDest = {
        id: `geo_${Date.now()}`,
        name: geo.name,
        address: geo.address,
        lat: Number(geo.lat),
        lng: Number(geo.lng),
        cat: geo.cat || "address",
        cat_label: geo.cat_label || "Địa chỉ tìm kiếm"
      };

      appState.selectedDestination = customDest;
      appState.searchKeyword = "";
      appState.selectedWard = "all";
      const wardSelect = document.getElementById("ward-filter-select");
      if (wardSelect) wardSelect.value = "all";

      // Bỏ active tất cả chip cũ
      document.querySelectorAll(".dest-chip").forEach(chip => chip.classList.remove("active"));

      // Tên hiển thị thân thiện (không dùng mã OSM nội bộ như D3)
      const displayName = (geo.name && !["D3", "Hà Nội", "Thành phố Hà Nội", "Hanoi"].includes(geo.name)) 
        ? geo.name 
        : (query.trim() || customDest.name);

      // Cập nhật banner thông báo điểm đến (Hero Destination Card)
      const banner = document.getElementById("active-dest-banner");
      if (banner) {
        banner.style.display = "flex";

        const destImg = document.getElementById("active-dest-thumb");
        if (destImg) {
          destImg.src = geo.image || "/img/landmarks/trang_tien_plaza.jpg";
          destImg.onerror = () => { destImg.src = "/img/landmarks/trang_tien_plaza.jpg"; };
        }

        const destTitle = document.getElementById("active-dest-title");
        if (destTitle) {
          destTitle.innerText = displayName;
        }

        const destAddr = document.getElementById("active-dest-addr");
        if (destAddr) {
          destAddr.innerText = customDest.address;
        }

        const wardTag = document.getElementById("active-dest-ward-tag");
        if (wardTag) {
          const wardText = geo.ward || (customDest.address.includes("Hà Nội") ? "TP. Hà Nội" : "Điểm tìm kiếm");
          wardTag.innerText = `📍 ${wardText}`;
        }

        // Tương thích ngược với các phần tử cũ (nếu có)
        const legacyName = document.getElementById("active-dest-name");
        if (legacyName) {
          legacyName.innerText = `${displayName} (${customDest.address})`;
        }
        const legacyDesc = document.getElementById("active-dest-desc");
        if (legacyDesc) {
          legacyDesc.innerText = "Đã tự động tính cự ly GPS! Chỉ gợi ý các bãi đỗ xe và tầng hầm trong bán kính đi bộ tối đa 500m.";
        }
      }

      await loadParkingLots();

      const nearestLot = appState.lots && appState.lots.length > 0 ? appState.lots[0] : null;
      if (nearestLot && nearestLot.distance_m !== undefined) {
        const distStr = nearestLot.distance_m < 1000 ? `${nearestLot.distance_m}m` : `${nearestLot.distance_km}km`;
        showToast(`Đã định vị "${displayName}"! Bãi gần nhất cách ${distStr} (${nearestLot.walk_minutes} phút đi bộ).`, "success");
      } else {
        showToast(`Đã định vị thành công: ${displayName}!`, "success");
      }

      // Tự động cuộn mượt xuống danh sách bãi xe
      const lotsSection = document.getElementById("lots-list-section");
      if (lotsSection) {
        lotsSection.scrollIntoView({ behavior: "smooth", block: "start" });
      }
    } else {
      showToast("Không tìm thấy tọa độ cho địa chỉ này! Vui lòng thử số nhà hoặc tên đường khác.", "error");
    }
  } catch (err) {
    console.error("Lỗi khi kết nối dịch vụ định vị địa chỉ:", err);
    showToast("Lỗi khi kết nối dịch vụ định vị địa chỉ!", "error");
  } finally {
    if (searchBtn) {
      searchBtn.innerHTML = origBtnContent;
      searchBtn.disabled = false;
    }
  }
}

function renderDestinationChips(destinations) {
  const container = document.getElementById("dest-chips-container");
  if (!container) return;

  if (destinations.length === 0) {
    container.innerHTML = `
      <div style="font-size: 0.85rem; color: #94a3b8; padding: 0.6rem 0; width: 100%;">
        Không tìm thấy địa điểm nào phù hợp.
      </div>
    `;
    return;
  }

  // Hiển thị ảnh minh họa thật ngoài đời của từng địa điểm đề xuất
  container.innerHTML = destinations.map(dest => {
    const isSelected = appState.selectedDestination && appState.selectedDestination.id == dest.id;
    const thumbUrl = dest.image || "/img/landmarks/trang_tien_plaza.jpg";
    return `
      <div class="dest-chip ${isSelected ? 'active' : ''}" onclick="selectDestination('${dest.id}', true)" title="${dest.name} - ${dest.address}" style="gap: 0.45rem; padding: 0.28rem 0.85rem 0.28rem 0.32rem;">
        <img class="dest-chip-thumb" src="${thumbUrl}" alt="${dest.name}" loading="lazy" decoding="async">
        <span class="dest-chip-label">${dest.name}</span>
      </div>
    `;
  }).join("");
}

function selectDestination(destId, showNotification = true) {
  const dest = appState.allDestinations.find(d => d.id == destId);
  if (!dest) return;

  appState.selectedDestination = { ...dest, lat: Number(dest.lat), lng: Number(dest.lng) };
  appState.searchKeyword = "";
  appState.destSearchKeyword = "";
  clearTimeout(destSearchTimer);

  // Đóng danh sách đề xuất lại sau khi đã chọn xong để màn hình thoáng đãng, tối giản
  appState.destSelectedCat = null;
  document.querySelectorAll(".dest-cat-btn").forEach(btn => btn.classList.remove("active"));
  const chipsContainer = document.getElementById("dest-chips-container");
  if (chipsContainer) {
    chipsContainer.style.display = "none";
    chipsContainer.innerHTML = "";
  }

  // Reset bộ lọc bãi xe về 'all' để quét toàn bộ bãi trong bán kính 500m
  appState.selectedWard = "all";
  appState.selectedCategory = "all";

  // Hiển thị banner điểm đến đang chọn (Hero Destination Card)
  const banner = document.getElementById("active-dest-banner");
  if (banner) {
    banner.style.display = "flex";
    const destImg = document.getElementById("active-dest-thumb");
    if (destImg) {
      destImg.src = dest.image || "/img/landmarks/bai_xe_thong_minh.jpg";
      destImg.onerror = () => { destImg.src = "/img/landmarks/bai_xe_thong_minh.jpg"; };
    }
    const destTitle = document.getElementById("active-dest-title");
    if (destTitle) destTitle.innerText = dest.name;
    const destAddr = document.getElementById("active-dest-addr");
    if (destAddr) destAddr.innerText = `${dest.address} • ${dest.ward || "TP. Hà Nội"}`;
    const wardTag = document.getElementById("active-dest-ward-tag");
    if (wardTag) wardTag.innerText = `📍 ${dest.ward || "TP. Hà Nội"}`;
    
    // Đồng bộ phần tử legacy nếu có
    const legacyName = document.getElementById("active-dest-name");
    if (legacyName) legacyName.innerText = `${dest.name} (${dest.address})`;
  }

  if (showNotification) {
    showToast(`Đã định vị: ${dest.name}. Gợi ý bãi xe gần nhất (≤ 500m)!`, "info");
  }

  loadParkingLots();

  // Tự động cuộn xuống danh sách bãi xe
  const lotsSection = document.getElementById("lots-list-section");
  if (lotsSection) {
    lotsSection.scrollIntoView({ behavior: "smooth", block: "start" });
  }
}

function clearSelectedDestination(showNotification = false) {
  appState.selectedDestination = null;
  appState.destSelectedCat = null;

  document.querySelectorAll(".dest-cat-btn").forEach(btn => btn.classList.remove("active"));

  const chipsContainer = document.getElementById("dest-chips-container");
  if (chipsContainer) {
    chipsContainer.style.display = "none";
    chipsContainer.innerHTML = "";
  }

  const banner = document.getElementById("active-dest-banner");
  if (banner) banner.style.display = "none";

  const input = document.getElementById("dest-search-input");
  if (input) input.value = "";
  appState.destSearchKeyword = "";
  appState.searchKeyword = "";
  applyDestinationFilters();

  if (showNotification) {
    showToast("Đã hủy chọn điểm đến. Hiển thị lại toàn bộ bãi xe.", "info");
  }
  loadParkingLots();
}

// 2. Tải danh sách các Bãi đỗ xe (lọc theo Điểm Đến GPS, Nhóm Nhu cầu, Cấp Phường và Từ khóa)
let currentLotsRequestId = 0;

async function loadParkingLots() {
  const reqId = ++currentLotsRequestId;
  try {
    let url = `${API_BASE}/api/lots?`;
    if (appState.selectedDestination && appState.selectedDestination.lat != null && appState.selectedDestination.lng != null) {
      url += `lat=${encodeURIComponent(appState.selectedDestination.lat)}&lng=${encodeURIComponent(appState.selectedDestination.lng)}&`;
    }
    if (appState.searchKeyword) {
      url += `search=${encodeURIComponent(appState.searchKeyword)}&`;
    }
    if (appState.selectedCategory && appState.selectedCategory !== "all") {
      url += `category=${encodeURIComponent(appState.selectedCategory)}&`;
    }
    if (appState.selectedWard && appState.selectedWard !== "all") {
      url += `ward=${encodeURIComponent(appState.selectedWard)}&`;
    }

    const res = await fetch(url);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    if (reqId !== currentLotsRequestId) {
      // Bỏ qua kết quả cũ nếu người dùng thao tác chuyển điểm đến nhanh liên tiếp
      return;
    }
    if (data.success && Array.isArray(data.lots)) {
      appState.lots = data.lots;
      renderLotCards(data.lots);
      if (data.wards && data.wards.length > 0) {
        populateWardDropdown(data.wards);
      }

      // Đồng bộ số liệu tổng quan trên Hero Banner khi đang xem toàn mạng lưới
      const isUnfiltered = !appState.selectedDestination && !appState.searchKeyword && (!appState.selectedCategory || appState.selectedCategory === "all") && (!appState.selectedWard || appState.selectedWard === "all");
      if (isUnfiltered) {
        const wardsEl = document.getElementById("hero-stat-wards");
        const lotsEl = document.getElementById("hero-stat-lots");
        const slotsEl = document.getElementById("hero-stat-slots");
        if (wardsEl && Array.isArray(data.wards)) wardsEl.innerText = String(data.wards.length);
        if (lotsEl) lotsEl.innerText = data.lots.length.toLocaleString("vi-VN");
        if (slotsEl) {
          const totalSlots = data.lots.reduce((sum, lot) => sum + Number(lot.total_count ?? lot.total_slots ?? 0), 0);
          slotsEl.innerText = totalSlots.toLocaleString("vi-VN");
        }
      }

      // Cập nhật số lượng bãi (không dùng dấu ngoặc đơn trực tiếp để tránh vỡ giao diện trên điện thoại)
      const badge = document.getElementById("lots-count-badge");
      if (badge) {
        if (appState.selectedDestination) {
          const isFallback = data.lots.some(l => l.fallback_nearest || (l.distance_m !== undefined && l.distance_m > 500));
          badge.innerText = isFallback ? `${data.lots.length} bãi gần nhất` : `${data.lots.length} bãi (≤ 500m)`;
        } else {
          badge.innerText = `${data.lots.length} bãi`;
        }
      }

      // Nếu bãi đang chọn không còn nằm trong danh sách lọc, chọn bãi đầu tiên trong state
      if (data.lots.length > 0) {
        const stillExists = appState.currentLot && data.lots.some(l => l.id === appState.currentLot.id);
        if (!stillExists) {
          appState.currentLot = data.lots[0];
        }
      }
    } else {
      throw new Error(data.message || "Dữ liệu trả về không hợp lệ");
    }
  } catch (err) {
    console.error("Lỗi khi tải danh sách bãi xe:", err);
    if (reqId === currentLotsRequestId) {
      const container = document.getElementById("lots-container");
      if (container && (!appState.lots || appState.lots.length === 0)) {
        container.innerHTML = `
          <div style="grid-column: 1 / -1; text-align: center; padding: 2.5rem 1rem; background: var(--bg-card); border-radius: var(--radius-md); border: 1.5px dashed var(--border);">
            <div style="font-size: 2.2rem; margin-bottom: 0.5rem;">📡</div>
            <p style="font-size: 1.05rem; font-weight: 700; color: var(--text-main); margin-bottom: 0.35rem;">
              Kết nối mạng đang chậm hoặc máy chủ đang chuẩn bị dữ liệu
            </p>
            <p style="font-size: 0.85rem; color: var(--text-muted); margin-bottom: 1.25rem;">
              Vui lòng chạm nút bên dưới để tải lại danh sách 110 bãi đỗ xe trọng điểm Hà Nội
            </p>
            <button class="nav-btn active" onclick="loadParkingLots()" style="display: inline-flex; align-items: center; gap: 0.5rem; padding: 0.65rem 1.5rem; font-weight: 700; cursor: pointer;">
              🔄 Thử tải lại danh sách bãi xe
            </button>
          </div>
        `;
      }
      showToast("Mạng chậm, chạm Thử lại để tải bãi xe!", "error");
    }
  }
}

// Bộ lọc theo Nhóm nhu cầu / Điểm đến
function filterByCategory(cat) {
  appState.selectedCategory = cat;

  // Cập nhật nút active
  document.querySelectorAll(".cat-pill").forEach(pill => {
    const fnCall = pill.getAttribute("onclick") || "";
    pill.classList.toggle("active", fnCall.includes(`'${cat}'`));
  });

  loadParkingLots();
}

// Bộ lọc theo Phường
let wardsDropdownPopulated = false;
function populateWardDropdown(wards) {
  if (wardsDropdownPopulated) return;
  const wardSelect = document.getElementById("ward-filter-select");
  if (!wardSelect) return;
  const currentVal = wardSelect.value || "all";
  
  wardSelect.innerHTML = `<option value="all">-- Toàn bộ ${wards.length} Phường / Xã / Thị Trấn Hà Nội --</option>` +
    wards.map(w => `<option value="${w}">${w}</option>`).join("");
    
  wardSelect.value = currentVal;
  wardsDropdownPopulated = true;
}

function handleWardSelect(wardName) {
  appState.selectedWard = wardName;
  loadParkingLots();
}

// Tìm kiếm theo từ khóa có debounce
let searchDebounceTimer = null;
function handleSearchLots() {
  clearTimeout(searchDebounceTimer);
  searchDebounceTimer = setTimeout(() => {
    const input = document.getElementById("lot-search-input");
    appState.searchKeyword = input ? input.value.trim() : "";
    loadParkingLots();
  }, 250);
}

function renderLotCards(lots) {
  const container = document.getElementById("lots-container");
  if (!container) return;

  if (!lots || lots.length === 0) {
    container.innerHTML = `
      <div style="grid-column: 1 / -1; text-align: center; padding: 2.5rem; background: var(--bg-card); border-radius: var(--radius-md); border: 1px dashed var(--border);">
        <p style="font-size: 1.1rem; color: #94a3b8;">🔍 Không tìm thấy bãi đỗ xe nào phù hợp với bộ lọc hiện tại.</p>
        <button class="nav-btn" onclick="resetFilters()" style="margin-top: 1rem; display: inline-flex;">
          🔄 Xem lại tất cả bãi đỗ xe Hà Nội
        </button>
      </div>
    `;
    return;
  }

  try {
    container.innerHTML = lots.map(lot => {
      if (!lot) return "";
      const isSelected = appState.currentLot && appState.currentLot.id === lot.id;
      
      // Khoảng cách & Đề xuất bãi gần nhất
      let distanceHtml = "";
      if (lot.distance_m !== undefined && lot.distance_m !== null) {
        if (lot.distance_m <= 50) {
          distanceHtml = `
            <span class="distance-badge" style="background: rgba(16, 185, 129, 0.2); color: #34d399; border: 1px solid rgba(16, 185, 129, 0.4);">
              🎯 0m • Tại chính điểm đến
            </span>
          `;
        } else {
          const distStr = lot.distance_m < 1000 ? `${lot.distance_m}m` : `${lot.distance_km}km`;
          distanceHtml = `
            <span class="distance-badge">
              🚶 Cách ${distStr} • ${lot.walk_minutes} phút đi bộ
            </span>
          `;
        }
      }

      let bestChoiceBadge = "";
      if (lot.is_best_choice && appState.selectedDestination) {
        const isRightAtDest = lot.distance_m !== undefined && lot.distance_m <= 50;
        bestChoiceBadge = `
          <span class="badge-best-choice" style="${isRightAtDest ? 'background: linear-gradient(135deg, #059669, #10b981); color: white;' : ''}">
            ${isRightAtDest ? '🌟 Tầng hầm tại chỗ (0m)' : '🏆 Gợi ý tối ưu nhất'}
          </span>
        `;
      }

      const landmarkLabel = extractLandmarkLabel(lot.name || "");
      let imgTopLeftBadge = "";
      if (lot.distance_m !== undefined && lot.distance_m !== null) {
        if (lot.distance_m <= 50) {
          imgTopLeftBadge = `<span class="lot-badge-onsite">🎯 BÃI TẠI CHỖ (0m)</span>`;
        } else {
          const distStr = lot.distance_m < 1000 ? `${lot.distance_m}m` : `${lot.distance_km}km`;
          imgTopLeftBadge = `<span class="lot-badge-distance-overlay">🚶 ${distStr} • ${lot.walk_minutes}p</span>`;
        }
      }

      const hourlyRate = Number(lot.hourly_rate || 0).toLocaleString();
      const imageUrl = lot.image_url || "/img/landmarks/bai_xe_thong_minh.jpg";

      return `
        <div class="lot-card ${isSelected ? 'selected' : ''}" onclick="openLotDetailView(${lot.id})">
          <div class="lot-img-container">
            <img src="${imageUrl}" alt="${lot.name || 'Bãi đỗ xe'}" class="lot-img" loading="lazy" decoding="async" onerror="this.onerror=null; this.src='/img/landmarks/bai_xe_thong_minh.jpg'">
            ${imgTopLeftBadge}
            <span class="lot-rate-badge">${hourlyRate}đ / giờ</span>
            <div class="lot-img-overlay-bottom">
              <span class="lot-landmark-pill">📍 ${landmarkLabel}</span>
            </div>
          </div>
          <div class="lot-body">
            <div class="lot-badges-top">
              <span class="badge-category cat-${lot.category || 'other'}">${lot.category_label || 'Bãi xe'}</span>
              <span class="lot-ward-tag">📍 ${lot.ward || 'Hà Nội'}</span>
              ${bestChoiceBadge}
              ${distanceHtml}
            </div>
            <h4 class="lot-name">${lot.name || 'Bãi đỗ xe'}</h4>
            <p class="lot-addr">${lot.address || 'Hà Nội'}</p>
            <div class="lot-slots-bar">
              <span class="avail-count">Chỗ trống: <span>${lot.available_count ?? 0}</span> / ${lot.total_slots ?? 0}</span>
              <button class="btn-select-lot" onclick="openLotDetailView(${lot.id}); event.stopPropagation();">
                Xem Sơ Đồ & Đặt Chỗ ➔
              </button>
            </div>
          </div>
        </div>
      `;
    }).join("");
  } catch (err) {
    console.error("Lỗi khi render thẻ bãi xe:", err);
  }
}

function resetFilters() {
  appState.selectedCategory = "all";
  appState.selectedWard = "all";
  appState.searchKeyword = "";
  appState.destSearchKeyword = "";
  appState.selectedDestination = null;

  const sInput = document.getElementById("dest-search-input");
  if (sInput) sInput.value = "";
  const banner = document.getElementById("active-dest-banner");
  if (banner) banner.style.display = "none";
  const wSelect = document.getElementById("ward-filter-select");
  if (wSelect) wSelect.value = "all";

  document.querySelectorAll(".dest-chip").forEach(chip => {
    chip.classList.remove("active");
  });

  applyDestinationFilters();
  loadParkingLots();
}

// Chuyển màn hình sang View 2: Xem chi tiết bãi xe, sơ đồ 2D & Đặt chỗ
function openLotDetailView(lotId) {
  const lot = appState.lots.find(l => l.id === lotId) || (appState.currentLot && appState.currentLot.id === lotId ? appState.currentLot : null);
  if (!lot) return;
  appState.currentLot = lot;

  // Ẩn trang tìm kiếm View 1, Hiện trang sơ đồ View 2
  const searchView = document.getElementById("booking-view-search");
  const detailView = document.getElementById("booking-view-detail");
  if (searchView && detailView) {
    searchView.style.display = "none";
    detailView.style.display = "block";
  }

  // Cập nhật Breadcrumb
  const breadcrumbEl = document.getElementById("detail-breadcrumb-lot-name");
  if (breadcrumbEl) breadcrumbEl.innerText = `${lot.name}`;

  // Render thẻ tổng quan bãi xe
  renderLotOverviewCard(lot);

  // Cập nhật tiêu đề sơ đồ
  const lotTitleEl = document.getElementById("active-lot-name");
  if (lotTitleEl) lotTitleEl.innerText = `${lot.name} (${lot.ward})`;

  // Tải danh sách ô đỗ
  loadSlots(lotId);

  // Tự động cuộn mượt mà lên đầu trang của View 2
  window.scrollTo({ top: 0, behavior: "smooth" });
}

// Quay lại View 1: Danh sách tìm kiếm bãi xe
function backToSearchView() {
  const searchView = document.getElementById("booking-view-search");
  const detailView = document.getElementById("booking-view-detail");
  if (searchView && detailView) {
    detailView.style.display = "none";
    searchView.style.display = "block";
  }

  // Giữ nguyên điểm đến và kết quả lọc, cuộn về danh sách bãi xe
  const lotsContainer = document.getElementById("lots-container");
  if (lotsContainer) {
    lotsContainer.scrollIntoView({ behavior: "smooth", block: "start" });
  }
}

// Render thẻ thông tin tổng quan bãi xe trong View 2
function renderLotOverviewCard(lot) {
  const container = document.getElementById("lot-overview-card");
  if (!container) return;

  let distanceInfo = "";
  if (lot.distance_m !== undefined && appState.selectedDestination) {
    const distStr = lot.distance_m < 1000 ? `${lot.distance_m}m` : `${lot.distance_km}km`;
    distanceInfo = `
      <div class="lot-overview-stat-pill" style="color: #38bdf8; font-weight: 600;">
        <span>🚶</span>
        <span>Cách <b>${appState.selectedDestination.name}</b>: <b>${distStr}</b> (${lot.walk_minutes} phút đi bộ)</span>
      </div>
    `;
  }

  container.innerHTML = `
    <div>
      <img src="${lot.image_url}" alt="${lot.name}" class="lot-overview-img" loading="lazy" decoding="async" onerror="this.onerror=null; this.src='/img/landmarks/bai_xe_thong_minh.jpg'">
    </div>
    <div class="lot-overview-info">
      <div>
        <div class="lot-overview-header">
          <div>
            <div style="display: flex; gap: 0.5rem; align-items: center; margin-bottom: 0.35rem;">
              <span class="badge-category cat-${lot.category}">${lot.category_label}</span>
              <span class="lot-ward-tag">📍 ${lot.ward}</span>
            </div>
            <h3 class="lot-overview-title">${lot.name}</h3>
            <p class="lot-overview-addr"><span>🏢</span> ${lot.address}</p>
          </div>
          <div style="text-align: right;">
            <div style="font-size: 1.35rem; font-weight: 800; color: #38bdf8;">${lot.hourly_rate.toLocaleString()}đ</div>
            <div style="font-size: 0.8rem; color: var(--text-muted);">/ giờ gửi xe</div>
          </div>
        </div>

        <div class="lot-overview-stats-row">
          <div class="lot-overview-stat-pill">
            <span>🅿️</span>
            <span>Chỗ trống: <b style="color: #34d399;">${lot.available_count}</b> / ${lot.total_slots} ô đỗ</span>
          </div>
          <div class="lot-overview-stat-pill">
            <span>⏰</span>
            <span>Giờ hoạt động: <b>${lot.open_hours || "24/7 Cả ngày đêm"}</b></span>
          </div>
          <div class="lot-overview-stat-pill">
            <span>📞</span>
            <span>Hotline bãi: <b>${lot.contact_phone || "024 3825 8888"}</b></span>
          </div>
          ${distanceInfo}
        </div>
      </div>
    </div>
  `;
}

function selectLot(lotId, shouldOpenDetail = false) {
  const lot = appState.lots.find(l => l.id === lotId);
  if (!lot) return;
  appState.currentLot = lot;

  if (shouldOpenDetail) {
    openLotDetailView(lotId);
  }
}

// 3. Tải sơ đồ vị trí đỗ xe 2D (Interactive Floor Plan)
async function loadSlots(lotId, floor = null) {
  try {
    let url = `${API_BASE}/api/lots/${lotId}/slots`;
    if (floor) url += `?floor=${encodeURIComponent(floor)}`;

    const fetchOpts = (IS_LOCAL_ADMIN && appState.adminToken)
      ? { headers: getAdminHeaders() }
      : {};
    const res = await fetch(url, fetchOpts);
    const data = await res.json();
    if (data.success) {
      appState.slots = data.slots;
      renderFloorSelectors(data.slots);
      renderSlotsMatrix(data.slots);
    }
  } catch (err) {
    showToast("Lỗi khi tải sơ đồ vị trí đỗ xe!", "error");
  }
}

function renderFloorSelectors(slots) {
  const container = document.getElementById("floor-selectors");
  if (!container) return;

  // Lấy danh sách các tầng duy nhất
  const floors = [...new Set(slots.map(s => s.floor))];
  if (!floors.includes(appState.currentFloor) && floors.length > 0) {
    appState.currentFloor = floors[0];
  }

  container.innerHTML = floors.map(fl => `
    <button class="floor-btn ${appState.currentFloor === fl ? 'active' : ''}" onclick="selectFloor('${fl}')">
      ${fl}
    </button>
  `).join("");
}

function selectFloor(floorName) {
  appState.currentFloor = floorName;
  document.querySelectorAll(".floor-btn").forEach(btn => {
    btn.classList.toggle("active", btn.innerText.trim() === floorName);
  });
  renderSlotsMatrix(appState.slots);
}

function renderSlotsMatrix(allSlots) {
  const matrixContainer = document.getElementById("parking-matrix");
  if (!matrixContainer) return;

  // Lọc các slot thuộc tầng đang chọn
  const filteredSlots = allSlots.filter(s => s.floor === appState.currentFloor);

  // Chia làm 2 dãy: Dãy trên và Dãy dưới để ở giữa là làn xe chạy
  const half = Math.ceil(filteredSlots.length / 2);
  const rowTop = filteredSlots.slice(0, half);
  const rowBottom = filteredSlots.slice(half);

  const renderSlotBox = (slot) => {
    let badgeHtml = "";
    if (slot.slot_type === "vip") {
      badgeHtml = `<span class="slot-badge badge-vip">👑 VIP</span>`;
    } else if (slot.slot_type === "electric") {
      badgeHtml = `<span class="slot-badge badge-ev">⚡ EV</span>`;
    }

    let icon = "🚗";
    let statusText = "TRỐNG";
    let plateText = "";

    if (slot.status === "available") {
      icon = "🟢";
      statusText = "SẴN SÀNG";
    } else if (slot.status === "occupied") {
      icon = "🚘";
      statusText = "ĐANG ĐỖ";
      plateText = slot.current_vehicle
        ? `<div class="slot-plate">${slot.current_vehicle}</div>`
        : `<div class="slot-plate" style="opacity:0.75;">Đã có xe</div>`;
    } else if (slot.status === "reserved") {
      icon = "⏳";
      statusText = "ĐÃ ĐẶT";
      plateText = slot.current_vehicle
        ? `<div class="slot-plate">${slot.current_vehicle}</div>`
        : `<div class="slot-plate" style="opacity:0.75;">Đang giữ chỗ</div>`;
    } else if (slot.status === "maintenance") {
      icon = "⚠️";
      statusText = "BẢO TRÌ";
    }

    return `
      <div class="slot-box status-${slot.status}" onclick="handleSlotClick(${slot.id})">
        <div class="slot-top">
          <span class="slot-code">${slot.slot_code}</span>
          ${badgeHtml}
        </div>
        <div class="slot-center">
          <span class="slot-icon">${icon}</span>
          ${plateText}
        </div>
        <div class="slot-bottom">${statusText}</div>
      </div>
    `;
  };

  matrixContainer.innerHTML = `
    <div class="slots-row">
      ${rowTop.map(renderSlotBox).join("")}
    </div>
    <div class="driving-lane">
      ▲ LÀN XE CHẠY CHÍNH (ONE WAY DRIVING LANE) ▲
    </div>
    <div class="slots-row">
      ${rowBottom.map(renderSlotBox).join("")}
    </div>
  `;
}

// 4. Xử lý khi nhấn vào 1 ô đỗ xe
function handleSlotClick(slotId) {
  const slot = appState.slots.find(s => s.id === slotId);
  if (!slot) return;

  if (slot.status === "available") {
    openBookingModal(slot);
  } else if (slot.status === "occupied") {
    const plateInfo = slot.current_vehicle ? ` (${slot.current_vehicle})` : "";
    showToast(`Vị trí ${slot.slot_code} đang có xe${plateInfo} đỗ.`, "info");
  } else if (slot.status === "reserved") {
    showToast(`Vị trí ${slot.slot_code} đã được đặt trước bởi khách hàng khác.`, "info");
  } else if (slot.status === "maintenance") {
    showToast(`Vị trí ${slot.slot_code} đang trong quá trình bảo trì cảm biến.`, "error");
  }
}

// 5. Modal Đặt chỗ (Booking Modal)
function formatLocalDate(d) {
  const year = d.getFullYear();
  const month = String(d.getMonth() + 1).padStart(2, '0');
  const day = String(d.getDate()).padStart(2, '0');
  return `${year}-${month}-${day}`;
}

function formatLocalTime(d) {
  const hours = String(d.getHours()).padStart(2, '0');
  const minutes = String(d.getMinutes()).padStart(2, '0');
  return `${hours}:${minutes}`;
}

function formatFriendlyDay(targetDate) {
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  const targetZero = new Date(targetDate);
  targetZero.setHours(0, 0, 0, 0);
  const diffDays = Math.round((targetZero - today) / (1000 * 60 * 60 * 24));
  const dayStr = `${String(targetDate.getDate()).padStart(2, '0')}/${String(targetDate.getMonth() + 1).padStart(2, '0')}`;
  if (diffDays === 0) return `Hôm nay (${dayStr})`;
  if (diffDays === 1) return `Ngày mai (${dayStr})`;
  if (diffDays === 2) return `Ngày kia (${dayStr})`;
  return dayStr;
}

function syncBookingDateTime() {
  const dateInput = document.getElementById("book-date");
  const timeInput = document.getElementById("book-time");
  const durationInput = document.getElementById("book-duration");
  const hiddenInput = document.getElementById("book-start-time");

  if (!dateInput || !timeInput || !durationInput || !hiddenInput) return;

  // Nếu trống thì tự khởi tạo mặc định thời gian hiện tại
  if (!dateInput.value) {
    dateInput.value = formatLocalDate(new Date());
  }
  if (!timeInput.value) {
    const now = new Date();
    const min = Math.ceil(now.getMinutes() / 5) * 5;
    now.setMinutes(min, 0, 0);
    timeInput.value = formatLocalTime(now);
  }

  const dateVal = dateInput.value;
  const timeVal = timeInput.value;
  hiddenInput.value = `${dateVal}T${timeVal}`;

  const duration = Math.max(0.5, parseFloat(durationInput.value) || 2);

  // Tạo đối tượng Date cho giờ vào
  const [year, month, day] = dateVal.split("-").map(Number);
  const [hours, minutes] = timeVal.split(":").map(Number);
  const startDt = new Date(year, month - 1, day, hours, minutes);
  const endDt = new Date(startDt.getTime() + duration * 3600 * 1000);

  // Cập nhật giao diện lịch trình trực quan
  const startTextEl = document.getElementById("timeline-start-text");
  const endTextEl = document.getElementById("timeline-end-text");
  const durationBadgeEl = document.getElementById("timeline-duration-badge");

  if (startTextEl) {
    const dayDesc = formatFriendlyDay(startDt);
    const dateNum = `${String(startDt.getDate()).padStart(2, '0')}/${String(startDt.getMonth() + 1).padStart(2, '0')}`;
    startTextEl.innerText = `${formatLocalTime(startDt)} • ${dayDesc === "Hôm nay" ? "Hôm nay" : dateNum}`;
  }
  if (endTextEl) {
    const dayDesc = formatFriendlyDay(endDt);
    const dateNum = `${String(endDt.getDate()).padStart(2, '0')}/${String(endDt.getMonth() + 1).padStart(2, '0')}`;
    endTextEl.innerText = `${formatLocalTime(endDt)} • ${dayDesc === "Hôm nay" ? "Hôm nay" : (dayDesc === "Ngày mai" ? "Ngày mai" : dateNum)}`;
  }
  if (durationBadgeEl) {
    durationBadgeEl.innerText = `⏱️ ${duration} giờ`;
  }

  // Cập nhật trạng thái active của các nút quick-pill
  // 1. Quick Date
  const todayZero = new Date();
  todayZero.setHours(0, 0, 0, 0);
  const currentZero = new Date(year, month - 1, day);
  const diffDays = Math.round((currentZero - todayZero) / (1000 * 60 * 60 * 24));

  document.querySelectorAll("#quick-date-pills .quick-pill-btn").forEach(btn => {
    const offset = parseInt(btn.getAttribute("data-date-offset"));
    btn.classList.toggle("active", offset === diffDays);
  });

  // 2. Quick Duration
  document.querySelectorAll("#quick-duration-pills .quick-pill-btn").forEach(btn => {
    const durVal = parseFloat(btn.getAttribute("data-duration"));
    btn.classList.toggle("active", durVal === duration);
  });

  // Tính lại chi phí
  updateBookingCalculation();
}

function setQuickDate(offsetDays) {
  const d = new Date();
  d.setDate(d.getDate() + offsetDays);
  const dateInput = document.getElementById("book-date");
  if (dateInput) {
    dateInput.value = formatLocalDate(d);
    syncBookingDateTime();
  }
}

function setQuickTime(action) {
  const dateInput = document.getElementById("book-date");
  const timeInput = document.getElementById("book-time");
  if (!dateInput || !timeInput) return;

  if (action === "now") {
    const now = new Date();
    const min = Math.ceil(now.getMinutes() / 5) * 5;
    now.setMinutes(min, 0, 0);
    dateInput.value = formatLocalDate(now);
    timeInput.value = formatLocalTime(now);
  } else if (action.startsWith("+")) {
    const addMinutes = parseInt(action.replace("+", "")) || 15;
    let baseDate = new Date();
    if (dateInput.value && timeInput.value) {
      const [y, m, d] = dateInput.value.split("-").map(Number);
      const [h, min] = timeInput.value.split(":").map(Number);
      baseDate = new Date(y, m - 1, d, h, min);
    }
    const targetDate = new Date(baseDate.getTime() + addMinutes * 60000);
    dateInput.value = formatLocalDate(targetDate);
    timeInput.value = formatLocalTime(targetDate);
  }
  syncBookingDateTime();
}

function setQuickDuration(hours) {
  const durationInput = document.getElementById("book-duration");
  if (durationInput) {
    durationInput.value = hours;
    syncBookingDateTime();
  }
}

function adjustDuration(delta) {
  const durationInput = document.getElementById("book-duration");
  if (!durationInput) return;
  const current = parseFloat(durationInput.value) || 2;
  let updated = Math.round((current + delta) * 10) / 10;
  if (updated < 0.5) updated = 0.5;
  if (updated > 72) updated = 72;
  durationInput.value = updated;
  syncBookingDateTime();
}

function openBookingModal(slot) {
  if (slot.status !== "available") {
    showToast(`Ô đỗ ${slot.slot_code} hiện không thể đặt chỗ (${slot.status})!`, "error");
    return;
  }

  appState.selectedSlot = slot;

  document.getElementById("modal-slot-title").innerText = `Đặt chỗ ô ${slot.slot_code} (${slot.floor})`;
  document.getElementById("modal-lot-name").innerText = appState.currentLot.name;
  document.getElementById("modal-rate").innerText = `${appState.currentLot.hourly_rate.toLocaleString()} đ / giờ`;

  // Thiết lập giờ bắt đầu mặc định: thời điểm hiện tại (làm tròn lên 5 phút)
  const now = new Date();
  const min = Math.ceil(now.getMinutes() / 5) * 5;
  now.setMinutes(min, 0, 0);

  const dateInput = document.getElementById("book-date");
  const timeInput = document.getElementById("book-time");
  const durationInput = document.getElementById("book-duration");

  if (dateInput) dateInput.value = formatLocalDate(now);
  if (timeInput) timeInput.value = formatLocalTime(now);
  if (durationInput) durationInput.value = "2";

  syncBookingDateTime();
  updateBookingCalculation(); // Đảm bảo luôn tính toán số tiền ngay lập tức khi mở modal
  document.getElementById("booking-modal").classList.add("active");
}

function closeBookingModal() {
  document.getElementById("booking-modal").classList.remove("active");
  appState.selectedSlot = null;
}

function updateBookingCalculation() {
  if (!appState.selectedSlot || !appState.currentLot) return;

  const duration = Math.max(0.5, parseFloat(document.getElementById("book-duration").value) || 2);
  const baseRate = appState.currentLot.hourly_rate;
  let surcharge = 0;

  if (appState.selectedSlot.slot_type === "vip") {
    surcharge = Math.round(10000 * duration); // Phụ phí VIP 10k/giờ
  } else if (appState.selectedSlot.slot_type === "electric") {
    surcharge = Math.round(15000 * duration); // Phụ phí sạc xe điện 15k/giờ
  }

  // Tạm tính = Tiền thuê chỗ = Đơn giá * Số giờ
  const subtotal = Math.round(baseRate * duration);
  // Thuế VAT = 10% của Tạm tính
  const vat = Math.round(subtotal * 0.10);
  // Tổng thanh toán = Tạm tính + VAT (+ Phụ phí nếu có)
  const total = subtotal + vat + surcharge;

  const durDisplay = (duration % 1 === 0) ? `${duration} giờ` : `${duration} giờ (${duration * 60} phút)`;
  const durEl = document.getElementById("calc-duration");
  if (durEl) durEl.innerText = durDisplay;

  const subtotalEl = document.getElementById("calc-subtotal");
  if (subtotalEl) subtotalEl.innerText = `${subtotal.toLocaleString()} đ`;

  const vatEl = document.getElementById("calc-vat");
  if (vatEl) vatEl.innerText = `${vat.toLocaleString()} đ`;

  const surchargeRow = document.getElementById("calc-surcharge-row");
  const surchargeEl = document.getElementById("calc-surcharge");
  if (surchargeEl) surchargeEl.innerText = surcharge > 0 ? `+${surcharge.toLocaleString()} đ` : `0 đ`;
  if (surchargeRow) surchargeRow.style.display = surcharge > 0 ? "flex" : "none";

  const totalEl = document.getElementById("calc-total");
  if (totalEl) totalEl.innerText = `${total.toLocaleString()} đ`;

  // Lưu trữ số tiền tính toán
  appState.selectedSlot.calculatedSubtotal = subtotal;
  appState.selectedSlot.calculatedVat = vat;
  appState.selectedSlot.calculatedTotal = total;
}

// 6. Gửi Yêu cầu Đặt chỗ
// Biến lưu thông tin đơn đặt chỗ đang chờ thanh toán
let pendingBookingData = null;
let payCountdownInterval = null;

// Bước 1: Người dùng điền thông tin và bấm "Xác Nhận Đặt Chỗ & Xuất Vé"
async function submitBooking(event) {
  event.preventDefault();
  if (!appState.selectedSlot || !appState.currentLot) {
    showToast("Vui lòng chọn ô đỗ hợp lệ trước khi đặt vé!", "error");
    return;
  }

  syncBookingDateTime();
  updateBookingCalculation();

  const name = document.getElementById("book-name").value.trim();
  const phone = document.getElementById("book-phone").value.trim();
  const plate = document.getElementById("book-plate").value.trim().toUpperCase();
  const vehicleType = document.getElementById("book-vehicle-type").value;
  const startTime = document.getElementById("book-start-time").value;
  const duration = Math.max(0.5, parseFloat(document.getElementById("book-duration").value) || 2);
  const paymentMethod = document.querySelector('input[name="payment_method"]:checked')?.value || "vnpay";

  if (!name || !phone || !plate) {
    showToast("Vui lòng điền đầy đủ Họ tên, Số điện thoại và Biển số xe!", "error");
    return;
  }

  const totalAmount = appState.selectedSlot.calculatedTotal || Math.round(appState.currentLot.hourly_rate * duration);

  // Chuẩn bị payload đơn đặt chỗ
  const bookingPayload = {
    lot_id: appState.currentLot.id,
    lot_name: appState.currentLot.name,
    slot_id: appState.selectedSlot.id,
    slot_code: appState.selectedSlot.slot_code,
    floor: appState.selectedSlot.floor,
    customer_name: name,
    customer_phone: phone,
    license_plate: plate,
    vehicle_type: vehicleType,
    start_time: startTime,
    duration_hours: duration,
    hourly_rate: appState.currentLot.hourly_rate,
    total_amount: totalAmount,
    payment_method: paymentMethod
  };

  const submitBtn = event.target.querySelector('button[type="submit"]');
  const origBtnContent = submitBtn ? submitBtn.innerHTML : "";

  // TRƯỜNG HỢP 1: NẾU USER CHỌN THANH TOÁN TẠI BÃI (CASH)
  // Tạo vé ngay lập tức, không mở cổng QR online, hiển thị vé và tự động mở hộp thoại in vé!
  if (paymentMethod === "cash") {
    if (submitBtn) {
      submitBtn.innerHTML = `<span>⏳</span> Đang tạo vé...`;
      submitBtn.disabled = true;
    }

    try {
      const res = await fetch(`${API_BASE}/api/bookings`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(bookingPayload)
      });
      const result = await res.json();

      if (result.success) {
        closeBookingModal();
        showToast("✅ Đặt vé thành công! Phiếu gửi xe đã được xuất để thanh toán tại bãi.", "success");

        // Cập nhật lại sơ đồ ô đỗ
        loadSlots(appState.currentLot.id);
        loadParkingLots();

        // Hiển thị vé điện tử (KHÔNG tự động in, người dùng chủ động bấm In Vé nếu muốn)
        showETicket(result.booking, false);
      } else {
        showToast(result.message || "Lỗi khi đặt vé!", "error");
      }
    } catch (err) {
      console.error("Booking error:", err);
      showToast("Không thể kết nối máy chủ để hoàn tất đặt vé!", "error");
    } finally {
      if (submitBtn) {
        submitBtn.innerHTML = origBtnContent;
        submitBtn.disabled = false;
      }
    }
    return;
  }

  // TRƯỜNG HỢP 2: NẾU USER CHỌN THANH TOÁN TRỰC TUYẾN (VNPAY / MOMO)
  // Ẩn modal đặt chỗ và mở Cổng thanh toán trực tuyến QR mô phỏng
  pendingBookingData = bookingPayload;
  closeBookingModal();
  openPaymentModal(pendingBookingData);
}

// Bước 2: Mở Cổng thanh toán trực tuyến
function openPaymentModal(data) {
  const payModal = document.getElementById("payment-modal");
  if (!payModal) return;

  // Cập nhật số tiền & thông tin đơn hàng
  const amountEl = document.getElementById("pay-modal-amount");
  if (amountEl) amountEl.innerText = `${data.total_amount.toLocaleString()} đ`;

  const descEl = document.getElementById("pay-modal-order-desc");
  if (descEl) descEl.innerText = `${data.lot_name} • Ô ${data.slot_code} (${data.floor}) • ${data.duration_hours} giờ`;

  const randomTxCode = `SP-PAY-${Date.now().toString().slice(-6)}`;
  const transferEl = document.getElementById("pay-transfer-content");
  if (transferEl) transferEl.innerText = randomTxCode;

  // Vẽ mã QR VietQR & MoMo
  renderMockQRCode("pay-vnpay-qr", "#005baa", randomTxCode);
  renderMockQRCode("pay-momo-qr", "#a50064", randomTxCode);

  // Đặt lại trạng thái nút và spinner
  const procState = document.getElementById("pay-processing-state");
  const actBtns = document.getElementById("pay-action-buttons");
  if (procState) procState.style.display = "none";
  if (actBtns) actBtns.style.display = "flex";

  // Khởi động đồng hồ đếm ngược 5 phút (05:00)
  startPaymentCountdown(300);

  // Mở tab phương thức theo form đã chọn
  switchPayTab(data.payment_method === "momo" ? "momo" : (data.payment_method === "card" ? "card" : "vnpay"));

  payModal.classList.add("active");
}

function closePaymentModal() {
  const payModal = document.getElementById("payment-modal");
  if (payModal) payModal.classList.remove("active");
  clearInterval(payCountdownInterval);
}

// Nút quay lại sửa thông tin đặt chỗ
function backToBookingModal() {
  closePaymentModal();
  const bookingModal = document.getElementById("booking-modal");
  if (bookingModal) bookingModal.classList.add("active");
}

// Chuyển đổi tab phương thức thanh toán
function switchPayTab(tabId) {
  document.querySelectorAll(".pay-tab-btn").forEach(btn => btn.classList.remove("active"));
  document.querySelectorAll(".pay-pane").forEach(pane => pane.style.display = "none");

  const activeBtn = document.getElementById(`tab-btn-${tabId}`);
  const activePane = document.getElementById(`pay-pane-${tabId}`);
  if (activeBtn) activeBtn.classList.add("active");
  if (activePane) activePane.style.display = "block";

  if (pendingBookingData) {
    pendingBookingData.payment_method = tabId;
  }
}

// Đồng hồ đếm ngược giao dịch
function startPaymentCountdown(durationSeconds) {
  clearInterval(payCountdownInterval);
  let timeLeft = durationSeconds;
  const countdownEl = document.getElementById("pay-countdown");

  function update() {
    const mins = Math.floor(timeLeft / 60);
    const secs = timeLeft % 60;
    if (countdownEl) {
      countdownEl.innerText = `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
    }
    if (timeLeft <= 0) {
      clearInterval(payCountdownInterval);
      showToast("Giao dịch thanh toán đã hết hạn. Vui lòng thử lại!", "error");
      closePaymentModal();
    }
    timeLeft--;
  }

  update();
  payCountdownInterval = setInterval(update, 1000);
}

// Vẽ mã QR Vector SVG sinh động
function renderMockQRCode(svgId, mainColor, textData) {
  const svg = document.getElementById(svgId);
  if (!svg) return;

  const size = 180;
  const matrixSize = 25;
  const cellSize = size / matrixSize;

  let rects = "";

  // Vẽ 3 góc định vị chuẩn QR Code (Position Markers)
  function drawCornerMarker(startX, startY) {
    rects += `<rect x="${startX * cellSize}" y="${startY * cellSize}" width="${7 * cellSize}" height="${7 * cellSize}" fill="${mainColor}" rx="3"/>`;
    rects += `<rect x="${(startX + 1) * cellSize}" y="${(startY + 1) * cellSize}" width="${5 * cellSize}" height="${5 * cellSize}" fill="#ffffff"/>`;
    rects += `<rect x="${(startX + 2) * cellSize}" y="${(startY + 2) * cellSize}" width="${3 * cellSize}" height="${3 * cellSize}" fill="${mainColor}" rx="1"/>`;
  }

  drawCornerMarker(0, 0); // Góc trên trái
  drawCornerMarker(matrixSize - 7, 0); // Góc trên phải
  drawCornerMarker(0, matrixSize - 7); // Góc dưới trái

  // Sinh ma trận điểm ngẫu nhiên ổn định theo textData
  let seed = 0;
  for (let i = 0; i < textData.length; i++) seed += textData.charCodeAt(i);

  for (let r = 0; r < matrixSize; r++) {
    for (let c = 0; c < matrixSize; c++) {
      if ((r < 8 && c < 8) || (r < 8 && c >= matrixSize - 8) || (r >= matrixSize - 8 && c < 8)) {
        continue;
      }
      seed = (seed * 9301 + 49297) % 233280;
      if (seed / 233280 > 0.48) {
        rects += `<rect x="${c * cellSize}" y="${r * cellSize}" width="${cellSize - 0.5}" height="${cellSize - 0.5}" fill="${mainColor}" rx="0.5"/>`;
      }
    }
  }

  // Icon nhỏ ở giữa
  const centerSize = 5 * cellSize;
  const centerPos = (matrixSize - 5) / 2 * cellSize;
  rects += `<rect x="${centerPos - 2}" y="${centerPos - 2}" width="${centerSize + 4}" height="${centerSize + 4}" fill="#ffffff" rx="4"/>`;
  rects += `<text x="50%" y="54%" text-anchor="middle" font-size="14" font-weight="bold" fill="${mainColor}" font-family="sans-serif">🅿️</text>`;

  svg.innerHTML = rects;
}

// Bước 3: Người dùng bấm "Xác nhận đã thanh toán" -> Gọi API lưu đơn & Xuất Vé điện tử (E-Ticket)
async function executePaymentSimulation() {
  if (!pendingBookingData) return;

  const procState = document.getElementById("pay-processing-state");
  const actBtns = document.getElementById("pay-action-buttons");
  if (procState) procState.style.display = "block";
  if (actBtns) actBtns.style.display = "none";

  // Mô phỏng độ trễ xác thực thanh toán qua cổng ngân hàng (1.2 giây)
  await new Promise(r => setTimeout(r, 1200));

  try {
    const res = await fetch(`${API_BASE}/api/bookings`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(pendingBookingData)
    });
    const result = await res.json();

    if (result.success) {
      clearInterval(payCountdownInterval);
      closePaymentModal();
      showToast("✅ Thanh toán thành công! Vé gửi xe điện tử đã được kích hoạt.", "success");

      // Tải lại sơ đồ để cập nhật trạng thái ô đỗ sang 'reserved'
      loadSlots(appState.currentLot.id);
      loadParkingLots();

      // Hiển thị Vé điện tử (E-Ticket) chính thức
      showETicket(result.booking);
    } else {
      if (procState) procState.style.display = "none";
      if (actBtns) actBtns.style.display = "flex";
      showToast(result.message || "Lỗi khi xử lý đặt chỗ!", "error");
    }
  } catch (err) {
    if (procState) procState.style.display = "none";
    if (actBtns) actBtns.style.display = "flex";
    showToast("Không thể kết nối máy chủ để hoàn tất thanh toán!", "error");
  }
}

// 7. Hiển thị Vé điện tử (E-Ticket) & Sinh mã QR trực tiếp trên Canvas
function showETicket(booking, autoPrint = false) {
  appState.activeBooking = booking;

  document.getElementById("ticket-code").innerText = booking.booking_code;
  document.getElementById("ticket-lot").innerText = booking.lot_name;
  document.getElementById("ticket-slot").innerText = `${booking.slot_code} (${booking.floor})`;
  document.getElementById("ticket-plate").innerText = booking.license_plate;
  document.getElementById("ticket-time").innerText = `${booking.start_time} (trong ${booking.duration_hours} giờ)`;

  const statusPill = document.getElementById("ticket-status-pill");
  const cashNotice = document.getElementById("ticket-payment-notice");
  const cashAmountEl = document.getElementById("ticket-cash-amount");
  const amountLabel = document.getElementById("ticket-amount-label");
  const amountVal = document.getElementById("ticket-amount");

  // Hiển thị chi tiết thuế VAT 10% trên Vé điện tử
  const vatEl = document.getElementById("ticket-vat");
  const totalAmount = Number(booking.total_amount) || 0;
  let subtotal = 0;
  if (booking.hourly_rate && booking.duration_hours) {
    subtotal = Math.round(Number(booking.hourly_rate) * Number(booking.duration_hours));
  } else {
    subtotal = Math.round(totalAmount / 1.1);
  }
  const vatAmount = Math.round(subtotal * 0.10);
  if (vatEl) {
    vatEl.innerText = `${vatAmount.toLocaleString()} VNĐ`;
  }

  const isCash = booking.payment_method === "cash" || booking.payment_status === "unpaid";

  if (isCash) {
    if (statusPill) {
      statusPill.innerText = "💵 THANH TOÁN TẠI BÃI";
      statusPill.style.background = "#f59e0b";
      statusPill.style.color = "#ffffff";
    }
    if (cashNotice) {
      cashNotice.style.display = "block";
      if (cashAmountEl) cashAmountEl.innerText = `${Number(booking.total_amount).toLocaleString()} VNĐ`;
    }
    if (amountLabel) amountLabel.innerText = "SỐ TIỀN THU TẠI BÃI";
    if (amountVal) {
      amountVal.innerText = `${Number(booking.total_amount).toLocaleString()} VNĐ (Thu tiền mặt)`;
      amountVal.style.color = "#d97706";
    }
  } else {
    if (statusPill) {
      statusPill.innerText = "✅ ĐÃ THANH TOÁN ONLINE";
      statusPill.style.background = "#10b981";
      statusPill.style.color = "#ffffff";
    }
    if (cashNotice) cashNotice.style.display = "none";
    if (amountLabel) amountLabel.innerText = "SỐ TIỀN ĐÃ TRẢ";
    if (amountVal) {
      amountVal.innerText = `${Number(booking.total_amount).toLocaleString()} VNĐ`;
      amountVal.style.color = "#2563eb";
    }
  }

  // Vẽ mã QR trực quan lên canvas
  drawRealisticQR("ticket-canvas", booking.booking_code);

  const ticketModal = document.getElementById("ticket-modal");
  if (ticketModal) ticketModal.classList.add("active");

  // Người dùng chủ động xem vé và bấm nút "In Vé / Hóa Đơn" trên modal nếu có nhu cầu
}

function closeTicketModal() {
  document.getElementById("ticket-modal").classList.remove("active");
}

// Hàm vẽ mã QR dạng ma trận pixel chuẩn xác lên Canvas
function drawRealisticQR(canvasId, text) {
  const canvas = document.getElementById(canvasId);
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  const size = 180;
  canvas.width = size;
  canvas.height = size;

  // Nền trắng
  ctx.fillStyle = "#ffffff";
  ctx.fillRect(0, 0, size, size);

  // Kích thước ô ma trận (25x25)
  const modules = 25;
  const cellSize = size / modules;

  // Hàm băm đơn giản để sinh pattern ma trận từ chuỗi text
  let hash = 0;
  for (let i = 0; i < text.length; i++) {
    hash = (hash << 5) - hash + text.charCodeAt(i);
    hash |= 0;
  }

  // Vẽ 3 ô vuông định vị (Position markers ở 3 góc)
  function drawFinderPattern(startX, startY) {
    ctx.fillStyle = "#0f172a";
    // Viền ngoài 7x7
    ctx.fillRect(startX * cellSize, startY * cellSize, 7 * cellSize, 7 * cellSize);
    // Viền trắng 5x5
    ctx.fillStyle = "#ffffff";
    ctx.fillRect((startX + 1) * cellSize, (startY + 1) * cellSize, 5 * cellSize, 5 * cellSize);
    // Tâm đen 3x3
    ctx.fillStyle = "#0f172a";
    ctx.fillRect((startX + 2) * cellSize, (startY + 2) * cellSize, 3 * cellSize, 3 * cellSize);
  }

  drawFinderPattern(1, 1);                  // Góc trên trái
  drawFinderPattern(modules - 8, 1);        // Góc trên phải
  drawFinderPattern(1, modules - 8);        // Góc dưới trái

  // Vẽ các module dữ liệu ngẫu nhiên dựa trên mã băm chuỗi
  ctx.fillStyle = "#0f172a";
  for (let r = 0; r < modules; r++) {
    for (let c = 0; c < modules; c++) {
      // Bỏ qua 3 vùng finder pattern
      if ((r < 9 && c < 9) || (r < 9 && c >= modules - 9) || (r >= modules - 9 && c < 9)) {
        continue;
      }
      // Đường căn chỉnh timing line
      if (r === 6 || c === 6) {
        if ((r + c) % 2 === 0) {
          ctx.fillRect(c * cellSize, r * cellSize, cellSize, cellSize);
        }
        continue;
      }

      const bit = Math.abs(Math.sin((r * 31 + c * 17) ^ hash));
      if (bit > 0.5) {
        ctx.fillRect(c * cellSize, r * cellSize, cellSize - 0.5, cellSize - 0.5);
      }
    }
  }
}

// 8. Tra cứu vé bảo mật (Bắt buộc Biển số/Mã vé + 4 số cuối SĐT, chỉ xem & in biên lai)
async function searchTicket() {
  const query = document.getElementById("search-ticket-input").value.trim();
  const phoneEl = document.getElementById("search-ticket-phone4");
  const phone4 = phoneEl ? phoneEl.value.replace(/\D/g, "") : "";
  const resultBox = document.getElementById("ticket-result-box");

  if (!query) {
    showToast("Vui lòng nhập Biển số xe hoặc Mã vé (SP-...)!", "error");
    return;
  }
  if (phone4.length !== 4) {
    showToast("Vui lòng nhập đúng 4 số cuối SĐT chủ xe để xác thực!", "error");
    if (phoneEl) phoneEl.focus();
    return;
  }

  try {
    const url = `${API_BASE}/api/bookings/lookup?query=${encodeURIComponent(query)}&phone4=${encodeURIComponent(phone4)}`;
    const res = await fetch(url);
    const data = await res.json();
    if (res.ok && data.success && data.booking) {
      renderTicketSearchResult(data.booking);
    } else {
      if (resultBox) {
        resultBox.innerHTML = `
          <div style="text-align: center; color: #b91c1c; background: #fef2f2; border: 1px solid #fecaca; border-radius: 8px; padding: 1.25rem; margin-top: 1rem;">
            ⚠️ ${data.message || "Không tìm thấy thông tin vé khớp với biển số/mã vé và 4 số cuối SĐT!"}
          </div>
        `;
      }
      if (res.status === 429) {
        showToast(data.message, "error");
      }
    }
  } catch (err) {
    showToast("Lỗi khi tra cứu vé!", "error");
  }
}

function renderTicketSearchResult(booking) {
  window._currentSearchBooking = booking;
  let statusBadge = "";
  const isCashUnpaid = (booking.payment_method === "cash" && booking.payment_status === "unpaid");

  let payMethodText = "";
  if (booking.payment_method === "cash") {
    payMethodText = isCashUnpaid
      ? `<span style="color: #f59e0b; font-weight: 700;">💵 Thu tiền mặt tại bãi (${Number(booking.total_amount).toLocaleString()} đ)</span>`
      : `<span style="color: #10b981; font-weight: 700;">💵 Tiền mặt (Đã thu tại bãi)</span>`;
  } else {
    payMethodText = `<span style="color: #10b981; font-weight: 700;">✅ Đã thanh toán online (${Number(booking.total_amount).toLocaleString()} đ)</span>`;
  }

  if (booking.checkin_status === "booked") {
    statusBadge = isCashUnpaid
      ? `<span style="background: rgba(245, 158, 11, 0.2); color: #b45309; padding: 4px 10px; border-radius: 999px; font-weight: 700; font-size: 0.8rem;">CHỜ VÀO BÃI • HỦY TỰ ĐỘNG SAU 30P NẾU QUÁ HẠN</span>`
      : `<span style="background: rgba(16, 185, 129, 0.2); color: #059669; padding: 4px 10px; border-radius: 999px; font-weight: 700; font-size: 0.8rem;">ĐÃ ĐẶT CHỖ (CHỜ VÀO BÃI)</span>`;
  } else if (booking.checkin_status === "checked_in") {
    statusBadge = `<span style="background: rgba(239, 68, 68, 0.15); color: #dc2626; padding: 4px 10px; border-radius: 999px; font-weight: 700; font-size: 0.8rem;">XE ĐANG TRONG BÃI (Vào: ${booking.checkin_time || "--"})</span>`;
  } else if (booking.checkin_status === "completed") {
    statusBadge = `<span style="background: rgba(100, 116, 139, 0.2); color: #475569; padding: 4px 10px; border-radius: 999px; font-weight: 700; font-size: 0.8rem;">ĐÃ HOÀN TẤT (CHECK-OUT: ${booking.checkout_time || "--"})</span>`;
  } else {
    statusBadge = `<span style="background: #fee2e2; color: #991b1b; padding: 4px 10px; border-radius: 999px; font-weight: 700; font-size: 0.8rem;">ĐÃ HỦY / HẾT HẠN GIỮ CHỖ</span>`;
  }

  const liveFee = Number(booking.live_overtime_fee || booking.overtime_fee || 0);
  const liveMin = Number(booking.live_overtime_minutes || booking.overtime_minutes || 0);
  const overtimeAlert = liveFee > 0
    ? `<div style="background: #fef2f2; border: 1px dashed #ef4444; color: #b91c1c; padding: 0.75rem; border-radius: 8px; margin-bottom: 1rem; font-size: 0.85rem;">
         ⚠️ <b>Cảnh báo quá giờ (${liveMin} phút):</b> Hệ thống áp dụng phụ thu <b>30.000đ / 10 phút muộn</b>. Phí quá giờ hiện tại: <b>${liveFee.toLocaleString()} đ</b>.
       </div>`
    : "";

  const html = `
    <div style="background: var(--bg-card); border: 1px solid var(--border); border-radius: var(--radius-md); padding: 1.5rem; margin-top: 1.25rem;">
      <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 1rem; border-bottom: 1px solid var(--border); padding-bottom: 0.75rem; flex-wrap: wrap; gap: 0.5rem;">
        <div>
          <h4 style="font-size: 1.2rem; color: #1d4ed8;">${booking.booking_code}</h4>
          <p style="font-size: 0.85rem; color: var(--text-muted);">Chủ xe (đã ẩn bảo mật): <b>${booking.customer_name}</b> (${booking.customer_phone})</p>
        </div>
        ${statusBadge}
      </div>
      ${overtimeAlert}
      <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 1rem; margin-bottom: 1.25rem;">
        <div><span style="color: var(--text-muted); font-size: 0.8rem;">Bãi đỗ:</span><br><b>${booking.lot_name}</b></div>
        <div><span style="color: var(--text-muted); font-size: 0.8rem;">Vị trí ô đỗ:</span><br><b style="color: #0284c7; font-size: 1.05rem;">${booking.slot_code} (${booking.floor})</b></div>
        <div><span style="color: var(--text-muted); font-size: 0.8rem;">Biển số xe:</span><br><b style="font-size: 1.05rem;">${booking.license_plate}</b></div>
        <div><span style="color: var(--text-muted); font-size: 0.8rem;">Khung giờ đặt:</span><br><b>${booking.start_time || "--"} → ${booking.end_time || "--"}</b></div>
        <div><span style="color: var(--text-muted); font-size: 0.8rem;">Hình thức thanh toán:</span><br>${payMethodText}</div>
      </div>
      <div style="display: flex; gap: 0.65rem; flex-wrap: wrap; align-items: center; justify-content: space-between; background: #f8fafc; padding: 0.75rem 1rem; border-radius: 8px;">
        <span style="font-size: 0.82rem; color: var(--text-muted);">🔐 Vui lòng xuất trình Mã QR trên vé cho Quản trị viên/Bảo vệ tại cổng để mở Barrier vào/ra bãi.</span>
        <button class="btn-primary" onclick="showETicket(window._currentSearchBooking, true)" style="width: auto; background: #334155; padding: 0.55rem 1rem;">
          🖨️ Xem Mã QR / In Vé
        </button>
      </div>
    </div>
  `;

  document.getElementById("ticket-result-box").innerHTML = html;
}

// 9. Admin Dashboard & Điều hành tập trung (Bắt buộc localhost + Session Token)
async function refreshAllAdminData() {
  if (!IS_LOCAL_ADMIN) return;
  await Promise.all([
    loadAdminStats(),
    loadAdminBookings(),
    initAdminLotSelector(),
    loadAdminLogs()
  ]);
}

async function adminCheckinBooking(code) {
  if (!IS_LOCAL_ADMIN) return;
  try {
    const res = await fetch(`${API_BASE}/api/checkin`, {
      method: "POST",
      headers: getAdminHeaders(),
      body: JSON.stringify({ booking_code: code })
    });
    const result = await res.json();
    if (res.status === 401 || res.status === 403 || result.unauthorized) {
      handleAdminUnauthorized(result.message);
      return;
    }
    if (result.success) {
      showToast(result.message, "success");
      refreshAllAdminData();
      loadParkingLots();
    } else {
      showToast(result.message || "Không thể Check-in vé!", "error");
    }
  } catch (err) {
    showToast("Lỗi kết nối khi Check-in!", "error");
  }
}

async function adminCheckoutBooking(code) {
  if (!IS_LOCAL_ADMIN) return;
  try {
    let res = await fetch(`${API_BASE}/api/checkout`, {
      method: "POST",
      headers: getAdminHeaders(),
      body: JSON.stringify({ booking_code: code, confirm_overtime: false })
    });
    let result = await res.json();
    if (res.status === 401 || res.status === 403 || result.unauthorized) {
      handleAdminUnauthorized(result.message);
      return;
    }
    if (result.overtime_required) {
      const ok = confirm(
        `⚠️ XÁC NHẬN THU PHỤ THU & MỞ BARRIER\n\n` +
        `${result.message}\n\n` +
        `Bấm OK để xác nhận đã thu đủ ${Number(result.total_due || 0).toLocaleString()} đ và hoàn tất Check-out.`
      );
      if (!ok) return;
      res = await fetch(`${API_BASE}/api/checkout`, {
        method: "POST",
        headers: getAdminHeaders(),
        body: JSON.stringify({ booking_code: code, confirm_overtime: true })
      });
      result = await res.json();
    }
    if (result.success) {
      showToast(result.message, "success");
      refreshAllAdminData();
      loadParkingLots();
    } else {
      showToast(result.message || "Không thể Check-out vé!", "error");
    }
  } catch (err) {
    showToast("Lỗi kết nối khi Check-out!", "error");
  }
}

async function adminCancelBooking(bookingId, bookingCode) {
  if (!IS_LOCAL_ADMIN) return;
  const reason = prompt(`Nhập lý do hủy đơn ${bookingCode} (trả ô đỗ về trạng thái Sẵn sàng):`, "Admin thu hồi chỗ theo yêu cầu / quá hạn");
  if (reason === null) return;
  try {
    const res = await fetch(`${API_BASE}/api/admin/bookings/${bookingId}/cancel`, {
      method: "POST",
      headers: getAdminHeaders(),
      body: JSON.stringify({ reason: reason.trim() || "Admin hủy đơn / thu hồi ô đỗ" })
    });
    const result = await res.json();
    if (res.status === 401 || res.status === 403 || result.unauthorized) {
      handleAdminUnauthorized(result.message);
      return;
    }
    if (result.success) {
      showToast(result.message, "success");
      refreshAllAdminData();
      loadParkingLots();
    } else {
      showToast(result.message || "Không thể hủy đơn!", "error");
    }
  } catch (err) {
    showToast("Lỗi kết nối khi hủy đơn!", "error");
  }
}

async function expireOverdueBookings() {
  if (!IS_LOCAL_ADMIN) return;
  try {
    const res = await fetch(`${API_BASE}/api/admin/bookings/expire-overdue`, {
      method: "POST",
      headers: getAdminHeaders(),
      body: JSON.stringify({})
    });
    const result = await res.json();
    if (res.status === 401 || res.status === 403 || result.unauthorized) {
      handleAdminUnauthorized(result.message);
      return;
    }
    if (result.success) {
      const cnt = result.expired_count || 0;
      showToast(cnt > 0 ? `🧹 Đã thu hồi ${cnt} đơn tiền mặt quá hạn 30 phút!` : "Không có đơn tiền mặt nào quá hạn 30 phút.", cnt > 0 ? "success" : "info");
      refreshAllAdminData();
      loadParkingLots();
    }
  } catch (err) {
    showToast("Lỗi khi quét đơn quá hạn!", "error");
  }
}
function escHtml(val) {
  return String(val ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function maskPhoneClient(phone) {
  const digits = String(phone || "").replace(/\D/g, "");
  if (digits.length < 4) return "****";
  return `${"*".repeat(Math.max(digits.length - 4, 4))}${digits.slice(-4)}`;
}

async function loadAdminStats() {
  if (!IS_LOCAL_ADMIN) {
    return;
  }
  try {
    const res = await fetch(`${API_BASE}/api/admin/stats`, {
      headers: getAdminHeaders()
    });
    const data = await res.json();
    if (res.status === 401 || res.status === 403 || data.unauthorized) {
      handleAdminUnauthorized(data.message);
      return;
    }
    if (data.success) {
      appState.adminStats = data.stats;
      renderAdminDashboard(data.stats);
    }
  } catch (err) {
    showToast("Lỗi khi tải bảng điều khiển quản trị!", "error");
  }
}

function renderAdminDashboard(stats) {
  const occEl = document.getElementById("kpi-occupancy");
  const revEl = document.getElementById("kpi-revenue");
  const bkEl = document.getElementById("kpi-total-bookings");
  const availEl = document.getElementById("kpi-available-slots");
  const otSubEl = document.getElementById("kpi-overtime-sub");
  const activeSubEl = document.getElementById("kpi-active-sub");

  if (occEl) occEl.innerText = `${stats.occupancy_rate || 0}%`;
  if (revEl) revEl.innerText = `${(stats.bookings?.total_revenue || 0).toLocaleString()} đ`;
  if (bkEl) bkEl.innerText = stats.bookings?.total_bookings || 0;
  if (availEl) availEl.innerText = stats.slots?.available || 0;

  if (otSubEl) {
    const otRev = Number(stats.bookings?.total_overtime_revenue || 0);
    otSubEl.innerText = otRev > 0
      ? `Trong đó phạt quá giờ: ${otRev.toLocaleString()} đ`
      : "Bao gồm vé & phụ thu quá giờ";
  }
  if (activeSubEl) {
    const activeCnt = stats.bookings?.active_parking || 0;
    const cancelCnt = stats.bookings?.cancelled_or_expired || 0;
    activeSubEl.innerText = `${activeCnt} đang trong bãi • ${cancelCnt} đã hủy/hết hạn`;
  }
}

async function loadAdminLogs() {
  if (!IS_LOCAL_ADMIN) return;
  const logContainer = document.getElementById("admin-logs-list");
  if (!logContainer) return;

  const actionFilter = document.getElementById("admin-logs-action-filter")?.value || "all";
  const searchKw = document.getElementById("admin-logs-search")?.value.trim() || "";

  const params = new URLSearchParams({ limit: "150" });
  if (actionFilter && actionFilter !== "all") params.set("action", actionFilter);
  if (searchKw) params.set("q", searchKw);

  try {
    const res = await fetch(`${API_BASE}/api/admin/logs?${params.toString()}`, {
      headers: getAdminHeaders()
    });
    const data = await res.json();
    if (res.status === 401 || res.status === 403 || data.unauthorized) {
      handleAdminUnauthorized(data.message);
      return;
    }
    if (data.success && Array.isArray(data.logs)) {
      if (data.logs.length === 0) {
        logContainer.innerHTML = `<li class="log-item"><span style="color: var(--text-muted);">Không có nhật ký nào phù hợp bộ lọc.</span></li>`;
        return;
      }
      logContainer.innerHTML = data.logs.map(log => {
        const timeStr = log.timestamp ? (log.timestamp.split(" ")[1] || log.timestamp) : "Vừa xong";
        const isWarn = String(log.action || "").startsWith("SECURITY_") || String(log.action || "").includes("OVERTIME") || String(log.action || "").includes("EXPIRE");
        const badgeColor = isWarn ? "#dc2626" : "var(--primary)";
        return `
          <li class="log-item">
            <span class="log-time">[${escHtml(timeStr)}]</span>
            <span style="font-size: 0.72rem; font-weight: 700; color: ${badgeColor}; margin-right: 4px;">[${escHtml(log.action || "SYS")}]</span>
            <span>${escHtml(log.description)}</span>
          </li>
        `;
      }).join("");
    }
  } catch (err) {
    console.error("Load admin logs error:", err);
  }
}

// Đặt lại dữ liệu hệ thống về cấu hình chuẩn ban đầu
async function resetDemoData() {
  if (!IS_LOCAL_ADMIN) {
    return;
  }
  if (!confirm("Bạn có chắc chắn muốn khôi phục toàn bộ dữ liệu trạng thái ô đỗ về cấu hình chuẩn ban đầu?")) return;

  try {
    const res = await fetch(`${API_BASE}/api/admin/reset`, {
      method: "POST",
      headers: getAdminHeaders()
    });
    const data = await res.json();
    if (res.status === 401 || res.status === 403 || data.unauthorized) {
      handleAdminUnauthorized(data.message);
      return;
    }
    if (data.success) {
      showToast("Đã khôi phục dữ liệu ban đầu hoàn tất!", "success");
      loadParkingLots();
      refreshAllAdminData();
    }
  } catch (err) {
    showToast("Lỗi khi khôi phục dữ liệu!", "error");
  }
}

// 10. Toast Thông báo thời gian thực (tối ưu: chỉ giữ 1 thông báo mới nhất, tránh xếp chồng làm phiền)
function showToast(message, type = "info") {
  const container = document.getElementById("toast-container");
  if (!container) return;

  // Xóa các thông báo trước đó để tránh xếp chồng hàng loạt popup
  container.innerHTML = "";

  const toast = document.createElement("div");
  toast.className = `toast ${type}`;
  let icon = "ℹ️";
  if (type === "success") icon = "✅";
  if (type === "error") icon = "⚠️";

  toast.innerHTML = `<span>${icon}</span><span>${message}</span>`;
  container.appendChild(toast);

  setTimeout(() => {
    toast.style.opacity = "0";
    toast.style.transform = "translateX(100%)";
    toast.style.transition = "all 0.3s ease";
    setTimeout(() => toast.remove(), 300);
  }, 3500);
}

function initEventListeners() {
  // Đồng bộ ngày, giờ và thời lượng đặt chỗ theo thời gian thực khi người dùng gõ phím hoặc thay đổi
  const dateInput = document.getElementById("book-date");
  if (dateInput) {
    dateInput.addEventListener("input", syncBookingDateTime);
    dateInput.addEventListener("change", syncBookingDateTime);
  }

  const timeInput = document.getElementById("book-time");
  if (timeInput) {
    timeInput.addEventListener("input", syncBookingDateTime);
    timeInput.addEventListener("change", syncBookingDateTime);
  }

  const durInput = document.getElementById("book-duration");
  if (durInput) {
    durInput.addEventListener("input", syncBookingDateTime);
    durInput.addEventListener("change", syncBookingDateTime);
  }

  // Nút tăng giảm thời lượng +/-
  const btnMinus = document.getElementById("btn-duration-minus");
  if (btnMinus) {
    btnMinus.addEventListener("click", () => adjustDuration(-0.5));
  }
  const btnPlus = document.getElementById("btn-duration-plus");
  if (btnPlus) {
    btnPlus.addEventListener("click", () => adjustDuration(0.5));
  }

  // Các nút chọn nhanh ngày (Hôm nay, Ngày mai, Ngày kia)
  document.querySelectorAll("#quick-date-pills .quick-pill-btn").forEach(btn => {
    btn.addEventListener("click", () => {
      const offset = parseInt(btn.getAttribute("data-date-offset"));
      if (!isNaN(offset)) setQuickDate(offset);
    });
  });

  // Các nút chọn nhanh giờ (Vào ngay, +15p, +30p, +1h)
  document.querySelectorAll("#quick-time-pills .quick-pill-btn").forEach(btn => {
    btn.addEventListener("click", () => {
      const action = btn.getAttribute("data-time-action");
      if (action) setQuickTime(action);
    });
  });

  // Các nút chọn nhanh thời lượng (1h, 2h, 3h, 4h, 8h, 24h)
  document.querySelectorAll("#quick-duration-pills .quick-pill-btn").forEach(btn => {
    btn.addEventListener("click", () => {
      const hours = parseFloat(btn.getAttribute("data-duration"));
      if (!isNaN(hours)) setQuickDuration(hours);
    });
  });
}


// ============================================================
// YÊU CẦU 2: QUẢN LÝ THÔNG TIN KHÁCH HÀNG, ĐIỀU HÀNH & PHÂN QUYỀN ADMIN
// ============================================================

async function loadAdminBookings() {
  if (!IS_LOCAL_ADMIN) {
    return;
  }
  const tbody = document.getElementById("admin-bookings-tbody");
  if (tbody) {
    tbody.innerHTML = `<tr><td colspan="8" style="text-align: center; color: var(--text-muted); padding: 1.5rem;">⏳ Đang tải dữ liệu đơn đặt chỗ...</td></tr>`;
  }

  try {
    const res = await fetch(`${API_BASE}/api/admin/bookings?limit=200`, {
      headers: getAdminHeaders()
    });
    const data = await res.json();
    if (res.status === 401 || res.status === 403 || data.unauthorized) {
      handleAdminUnauthorized(data.message);
      return;
    }
    if (data.success && data.bookings) {
      appState.adminBookings = data.bookings;
      filterAdminBookings();
    } else {
      if (tbody) {
        tbody.innerHTML = `<tr><td colspan="8" style="text-align: center; color: #ef4444; padding: 1.5rem;">Không thể tải danh sách đơn đặt chỗ!</td></tr>`;
      }
    }
  } catch (err) {
    console.error("Error loading admin bookings:", err);
    if (tbody) {
      tbody.innerHTML = `<tr><td colspan="8" style="text-align: center; color: #ef4444; padding: 1.5rem;">Lỗi kết nối máy chủ khi tải danh sách!</td></tr>`;
    }
  }
}

function toggleRevealPhone(bookingId) {
  appState.revealedPhones[bookingId] = !appState.revealedPhones[bookingId];
  filterAdminBookings();
}

function filterAdminBookings() {
  const searchInput = document.getElementById("admin-booking-search");
  const statusSelect = document.getElementById("admin-booking-status-filter");
  const query = searchInput ? searchInput.value.trim().toLowerCase() : "";
  const statusFilter = statusSelect ? statusSelect.value : "all";
  const allBookings = appState.adminBookings || [];

  const filtered = allBookings.filter(b => {
    if (statusFilter === "booked" && b.checkin_status !== "booked") return false;
    if (statusFilter === "checked_in" && b.checkin_status !== "checked_in") return false;
    if (statusFilter === "overtime" && !b.is_overtime) return false;
    if (statusFilter === "noshow_overdue" && !b.is_noshow_overdue) return false;
    if (statusFilter === "completed" && b.checkin_status !== "completed") return false;
    if (statusFilter === "cancelled_expired" && b.checkin_status !== "cancelled" && b.checkin_status !== "expired") return false;

    if (!query) return true;
    const name = (b.customer_name || "").toLowerCase();
    const phone = (b.customer_phone || "").toLowerCase();
    const plate = (b.license_plate || "").toLowerCase();
    const code = (b.booking_code || "").toLowerCase();
    const lot = (b.lot_name || "").toLowerCase();
    const slot = (b.slot_code || "").toLowerCase();
    return name.includes(query) || phone.includes(query) || plate.includes(query) || code.includes(query) || lot.includes(query) || slot.includes(query);
  });

  renderAdminBookings(filtered);
}

function renderAdminBookings(bookings) {
  const tbody = document.getElementById("admin-bookings-tbody");
  if (!tbody) return;

  if (!bookings || bookings.length === 0) {
    tbody.innerHTML = `<tr><td colspan="8" style="text-align: center; color: var(--text-muted); padding: 2rem;">Không có đơn đặt chỗ nào phù hợp bộ lọc!</td></tr>`;
    return;
  }

  const vehicleTypeMap = {
    sedan: "🚗 Sedan 4-5 chỗ",
    suv: "🚙 SUV / Crossover",
    hatchback: "🚗 Hatchback cỡ nhỏ",
    mpv: "🚐 MPV 7 chỗ",
    pickup: "🛻 Bán tải dân dụng",
    ev: "⚡ Ô tô điện EV",
    luxury: "⭐ Xe sang / VIP",
    car: "🚗 Sedan / Hatchback",
    moto: "🏍️ Xe 2 bánh (Cũ)"
  };

  tbody.innerHTML = bookings.map(b => {
    let statusBadge = "";
    if (b.checkin_status === "booked") {
      statusBadge = `<span style="background: #fef3c7; color: #b45309; border: 1px solid #fde68a; padding: 2px 8px; border-radius: 999px; font-size: 0.74rem; font-weight: 700; white-space: nowrap;">Chờ vào bãi</span>`;
    } else if (b.checkin_status === "checked_in") {
      statusBadge = `<span style="background: #fee2e2; color: #dc2626; border: 1px solid #fca5a5; padding: 2px 8px; border-radius: 999px; font-size: 0.74rem; font-weight: 700; white-space: nowrap;">Đang trong bãi</span>`;
    } else if (b.checkin_status === "completed") {
      statusBadge = `<span style="background: #dcfce7; color: #15803d; border: 1px solid #86efac; padding: 2px 8px; border-radius: 999px; font-size: 0.74rem; font-weight: 700; white-space: nowrap;">Đã hoàn tất</span>`;
    } else if (b.checkin_status === "expired") {
      statusBadge = `<span style="background: #f1f5f9; color: #475569; border: 1px solid #cbd5e1; padding: 2px 8px; border-radius: 999px; font-size: 0.74rem; font-weight: 700; white-space: nowrap;">Hết hạn 30p</span>`;
    } else if (b.checkin_status === "cancelled") {
      statusBadge = `<span style="background: #f3e8ff; color: #7e22ce; border: 1px solid #d8b4fe; padding: 2px 8px; border-radius: 999px; font-size: 0.74rem; font-weight: 700; white-space: nowrap;">Admin đã hủy</span>`;
    } else {
      statusBadge = `<span style="background: #f1f5f9; color: #64748b; padding: 2px 8px; border-radius: 999px; font-size: 0.74rem;">${escHtml(b.checkin_status || "--")}</span>`;
    }

    const isRevealed = Boolean(appState.revealedPhones[b.id]);
    const phoneDisplay = isRevealed ? escHtml(b.customer_phone || "--") : maskPhoneClient(b.customer_phone);

    const payStatus = b.payment_status === "paid"
      ? `<span style="color: #059669; font-size: 0.73rem; display: block; font-weight: 600;">(Đã TT)</span>`
      : `<span style="color: #d97706; font-size: 0.73rem; display: block; font-weight: 600;">(Trả tại bãi)</span>`;

    let overtimeBadge = "";
    if (b.is_overtime) {
      overtimeBadge = `<div style="margin-top: 3px; font-size: 0.72rem; font-weight: 700; color: #dc2626; background: #fef2f2; border: 1px solid #fecaca; border-radius: 4px; padding: 1px 5px; display: inline-block;">⚠️ Quá ${b.live_overtime_minutes}p (+${Number(b.live_overtime_fee || 0).toLocaleString()}đ)</div>`;
    } else if (b.overtime_fee > 0) {
      overtimeBadge = `<div style="margin-top: 3px; font-size: 0.72rem; font-weight: 600; color: #b45309;">Đã thu phạt: +${Number(b.overtime_fee).toLocaleString()}đ (${b.overtime_minutes}p)</div>`;
    } else if (b.is_noshow_overdue) {
      overtimeBadge = `<div style="margin-top: 3px; font-size: 0.72rem; font-weight: 700; color: #9a3412; background: #ffedd5; border: 1px solid #fed7aa; border-radius: 4px; padding: 1px 5px; display: inline-block;">⌛ Trễ hẹn vào bãi &gt;30p</div>`;
    } else if (b.cancelled_reason) {
      overtimeBadge = `<div style="margin-top: 3px; font-size: 0.71rem; color: var(--text-muted);">${escHtml(b.cancelled_reason)}</div>`;
    }

    const safeCodeAttr = escHtml(b.booking_code).replace(/'/g, "\\'");
    const actionButtons = [];
    if (b.checkin_status === "booked") {
      actionButtons.push(`<button type="button" class="admin-act-btn act-checkin" onclick="adminCheckinBooking('${safeCodeAttr}')">🚗 Check-in</button>`);
      actionButtons.push(`<button type="button" class="admin-act-btn act-cancel" onclick="adminCancelBooking(${b.id}, '${safeCodeAttr}')">✖ Hủy</button>`);
    } else if (b.checkin_status === "checked_in") {
      actionButtons.push(`<button type="button" class="admin-act-btn act-checkout" onclick="adminCheckoutBooking('${safeCodeAttr}')">🏁 Check-out</button>`);
    }
    actionButtons.push(`<button type="button" class="admin-act-btn act-edit" onclick="openAdminEditModal(${b.id})">✏️ Sửa</button>`);

    const vehicleDisplay = vehicleTypeMap[b.vehicle_type] || b.vehicle_type || "Ô tô";

    return `
      <tr style="border-bottom: 1px solid var(--border);">
        <td style="padding: 10px; font-weight: 700; color: var(--primary); white-space: nowrap; font-size: 0.82rem;">${escHtml(b.booking_code)}</td>
        <td style="padding: 10px;">
          <div style="font-weight: 600; font-size: 0.85rem;">${escHtml(b.customer_name || "--")}</div>
          <div style="font-size: 0.76rem; color: var(--text-muted); display: flex; align-items: center; gap: 4px; margin-top: 2px;">
            <span style="font-family: monospace;">${phoneDisplay}</span>
            <button type="button" onclick="toggleRevealPhone(${b.id})" style="border: 1px solid #cbd5e1; background: #fff; border-radius: 4px; padding: 0 5px; font-size: 0.68rem; cursor: pointer; color: #334155;" title="Ẩn/hiện SĐT đầy đủ">
              ${isRevealed ? "🙈" : "👁️"}
            </button>
          </div>
        </td>
        <td style="padding: 10px;">
          <span style="background: #f1f5f9; border: 1px solid #cbd5e1; padding: 2px 6px; border-radius: 4px; font-family: monospace; font-weight: 700; color: #0f172a; font-size: 0.8rem;">${escHtml(b.license_plate)}</span>
          <div style="font-size: 0.74rem; color: var(--text-muted); margin-top: 2px;">${escHtml(vehicleDisplay)}</div>
        </td>
        <td style="padding: 10px;">
          <div style="font-weight: 600; font-size: 0.83rem;">${escHtml(b.lot_name || "Bãi xe")}</div>
          <div style="font-size: 0.76rem; color: #059669; font-weight: 700;">Ô ${escHtml(b.slot_code || "--")} (${escHtml(b.floor || "Tầng G")})</div>
        </td>
        <td style="padding: 10px; font-size: 0.76rem; color: #334155;">
          <div style="white-space: nowrap;">Vào: <b>${escHtml(b.start_time || "--")}</b></div>
          <div style="white-space: nowrap;">Ra hẹn: <b>${escHtml(b.end_time || "--")}</b></div>
          ${overtimeBadge}
        </td>
        <td style="padding: 10px; text-align: right; font-weight: 700; color: #ea580c; white-space: nowrap;">
          ${(Number(b.total_amount) || 0).toLocaleString()} đ
          ${payStatus}
        </td>
        <td style="padding: 10px; text-align: center;">${statusBadge}</td>
        <td style="padding: 10px; text-align: center;">
          <div class="admin-action-group">${actionButtons.join("")}</div>
        </td>
      </tr>
    `;
  }).join("");
}

function initAdminLotSelector() {
  const select = document.getElementById("admin-lot-select");
  if (!select) return;
  const lots = appState.lots || [];
  if (lots.length === 0) return;

  const filterKw = (document.getElementById("admin-lot-search")?.value || "").trim().toLowerCase();
  const filteredLots = filterKw
    ? lots.filter(l => `${l.name} ${l.ward || ""} ${l.address || ""}`.toLowerCase().includes(filterKw))
    : lots;

  if (filteredLots.length === 0) {
    select.innerHTML = `<option value="">-- Không tìm thấy bãi phù hợp --</option>`;
    return;
  }

  const prevSelected = Number(appState.adminSelectedLotId || select.value);
  const selectedExists = filteredLots.some(l => l.id === prevSelected);
  const targetId = selectedExists ? prevSelected : filteredLots[0].id;
  appState.adminSelectedLotId = targetId;

  select.innerHTML = filteredLots.map(l =>
    `<option value="${l.id}">${escHtml(l.name)} (${l.ward || ""}) • ${(Number(l.hourly_rate) || 0).toLocaleString()}đ/h</option>`
  ).join("");
  select.value = String(targetId);

  loadAdminSelectedLotSlots();
}

function filterAdminLotSelect() {
  initAdminLotSelector();
}

async function loadAdminSelectedLotSlots() {
  if (!IS_LOCAL_ADMIN) return;
  const select = document.getElementById("admin-lot-select");
  const grid = document.getElementById("admin-lot-slots-grid");
  const nameEl = document.getElementById("admin-selected-lot-name");
  const rateInp = document.getElementById("admin-lot-rate-input");
  if (!select || !select.value || !grid) return;

  const lotId = Number(select.value);
  appState.adminSelectedLotId = lotId;
  grid.innerHTML = `<div style="color: var(--text-muted); font-size: 0.85rem;">⏳ Đang tải ô đỗ...</div>`;

  try {
    const res = await fetch(`${API_BASE}/api/lots/${lotId}/slots`, {
      headers: getAdminHeaders()
    });
    const data = await res.json();
    if (!data.success || !data.slots) {
      grid.innerHTML = `<div style="color: #dc2626; font-size: 0.85rem;">Không thể tải danh sách ô đỗ.</div>`;
      return;
    }

    const lot = data.lot || (appState.lots || []).find(l => l.id === lotId);
    if (lot) {
      if (nameEl) nameEl.innerText = `${lot.name} (${lot.ward || ""})`;
      if (rateInp) rateInp.value = lot.hourly_rate || 15000;
    }

    const statusLabelMap = {
      available: "Trống (Bấm khóa)",
      reserved: "Đã đặt trước",
      occupied: "Đang có xe",
      maintenance: "Bảo trì (Bấm mở)"
    };

    grid.innerHTML = data.slots.map(s => {
      const canToggle = s.status === "available" || s.status === "maintenance";
      const safeSlotCode = escHtml(s.slot_code).replace(/'/g, "\\'");
      const clickAttr = canToggle ? `onclick="toggleAdminSlotMaintenance(${s.id}, '${safeSlotCode}', '${s.status}')"` : "";
      const vehHtml = s.current_vehicle
        ? `<div class="slot-veh">🚗 ${escHtml(s.current_vehicle)}</div>`
        : `<div class="slot-sub">${statusLabelMap[s.status] || s.status}</div>`;
      return `
        <div class="admin-slot-tile st-${escHtml(s.status)}" ${clickAttr} title="${canToggle ? "Bấm để chuyển Trống / Bảo trì" : "Ô đang có đơn hoạt động"}">
          <div class="slot-name">${escHtml(s.slot_code)} (${escHtml(s.floor || "G")})</div>
          ${vehHtml}
        </div>
      `;
    }).join("");
  } catch (err) {
    grid.innerHTML = `<div style="color: #dc2626; font-size: 0.85rem;">Lỗi kết nối khi tải ô đỗ!</div>`;
  }
}

async function toggleAdminSlotMaintenance(slotId, slotCode, currentStatus) {
  if (!IS_LOCAL_ADMIN) return;
  const newStatus = currentStatus === "maintenance" ? "available" : "maintenance";
  const label = newStatus === "maintenance" ? "Khóa Bảo Trì" : "Mở lại Sẵn Sàng";
  if (!confirm(`Xác nhận ${label} cho ô ${slotCode}?`)) return;

  try {
    const res = await fetch(`${API_BASE}/api/admin/slots/${slotId}/status`, {
      method: "POST",
      headers: getAdminHeaders(),
      body: JSON.stringify({ status: newStatus })
    });
    const result = await res.json();
    if (res.status === 401 || res.status === 403 || result.unauthorized) {
      handleAdminUnauthorized(result.message);
      return;
    }
    if (result.success) {
      showToast(result.message, "success");
      loadAdminSelectedLotSlots();
      loadAdminStats();
      loadAdminLogs();
      loadParkingLots();
      if (appState.currentLot && appState.currentLot.id === appState.adminSelectedLotId) {
        loadSlots(appState.currentLot.id);
      }
    } else {
      showToast(result.message || "Không thể đổi trạng thái ô!", "error");
    }
  } catch (err) {
    showToast("Lỗi kết nối khi đổi trạng thái ô!", "error");
  }
}

async function updateAdminLotRate() {
  if (!IS_LOCAL_ADMIN) return;
  const lotId = appState.adminSelectedLotId || Number(document.getElementById("admin-lot-select")?.value);
  const rateVal = Number(document.getElementById("admin-lot-rate-input")?.value);
  if (!lotId || !rateVal) {
    showToast("Vui lòng chọn bãi đỗ và nhập đơn giá hợp lệ!", "error");
    return;
  }

  try {
    const res = await fetch(`${API_BASE}/api/admin/lots/${lotId}/rate`, {
      method: "POST",
      headers: getAdminHeaders(),
      body: JSON.stringify({ hourly_rate: rateVal })
    });
    const result = await res.json();
    if (res.status === 401 || res.status === 403 || result.unauthorized) {
      handleAdminUnauthorized(result.message);
      return;
    }
    if (result.success) {
      showToast(result.message, "success");
      await loadParkingLots();
      initAdminLotSelector();
      loadAdminLogs();
    } else {
      showToast(result.message || "Không thể cập nhật đơn giá!", "error");
    }
  } catch (err) {
    showToast("Lỗi kết nối khi cập nhật đơn giá!", "error");
  }
}

function openAdminEditModal(bookingId) {
  const bookings = appState.adminBookings || [];
  const booking = bookings.find(b => b.id === bookingId);
  if (!booking) {
    showToast("Không tìm thấy thông tin vé đỗ xe!", "error");
    return;
  }

  document.getElementById("edit-booking-id").value = booking.id;
  document.getElementById("edit-booking-code").innerText = booking.booking_code;
  document.getElementById("edit-booking-lot-slot").innerText = `${booking.lot_name || "Bãi xe"} • Ô ${booking.slot_code || "--"} (${booking.floor || "Tầng G"})`;
  document.getElementById("edit-customer-name").value = booking.customer_name || "";
  document.getElementById("edit-customer-phone").value = booking.customer_phone || "";
  document.getElementById("edit-license-plate").value = booking.license_plate || "";

  const vehicleSelect = document.getElementById("edit-vehicle-type");
  if (vehicleSelect) {
    let vType = booking.vehicle_type || "sedan";
    if (vType === "car") vType = "sedan";
    vehicleSelect.value = vType;
  }

  const modal = document.getElementById("admin-edit-booking-modal");
  if (modal) modal.classList.add("active");
}

function closeAdminEditModal() {
  const modal = document.getElementById("admin-edit-booking-modal");
  if (modal) modal.classList.remove("active");
}

async function submitAdminEditBooking(event) {
  event.preventDefault();
  const bookingId = document.getElementById("edit-booking-id").value;
  const name = document.getElementById("edit-customer-name").value.trim();
  const phone = document.getElementById("edit-customer-phone").value.trim();
  const plate = document.getElementById("edit-license-plate").value.trim().toUpperCase();
  const vehicleType = document.getElementById("edit-vehicle-type").value;

  if (!bookingId || !name || !phone || !plate) {
    showToast("Vui lòng điền đầy đủ họ tên, SĐT và biển số xe!", "error");
    return;
  }

  const submitBtn = event.target.querySelector('button[type="submit"]');
  const origText = submitBtn ? submitBtn.innerHTML : "";
  if (submitBtn) {
    submitBtn.innerHTML = "<span>⏳</span> Đang lưu...";
    submitBtn.disabled = true;
  }

  try {
    const res = await fetch(`${API_BASE}/api/admin/bookings/${bookingId}`, {
      method: "PUT",
      headers: getAdminHeaders(),
      body: JSON.stringify({
        customer_name: name,
        customer_phone: phone,
        license_plate: plate,
        vehicle_type: vehicleType
      })
    });
    const result = await res.json();
    if (res.status === 401 || res.status === 403 || result.unauthorized) {
      closeAdminEditModal();
      handleAdminUnauthorized(result.message);
      return;
    }
    if (result.success) {
      showToast(result.message || "Cập nhật thành công!", "success");
      closeAdminEditModal();

      // Tải lại danh sách đơn đặt chỗ, dashboard & nhật ký
      refreshAllAdminData();

      // Đồng bộ lại sơ đồ ô đỗ nếu đang xem bãi
      if (appState.currentLot) {
        loadSlots(appState.currentLot.id);
      }
      loadParkingLots();
    } else {
      showToast(result.message || "Không thể cập nhật thông tin!", "error");
    }
  } catch (err) {
    console.error("Admin edit booking error:", err);
    showToast("Lỗi kết nối máy chủ khi cập nhật!", "error");
  } finally {
    if (submitBtn) {
      submitBtn.innerHTML = origText;
      submitBtn.disabled = false;
    }
  }
}


// ============================================================
// BẢO MẬT QUẢN TRỊ VIÊN (ADMIN AUTHENTICATION & ACCESS CONTROL)
// ============================================================

function openAdminLoginModal() {
  const modal = document.getElementById("admin-login-modal");
  const errBox = document.getElementById("admin-login-error");
  const userInp = document.getElementById("admin-login-username");
  const passInp = document.getElementById("admin-login-password");

  if (errBox) errBox.style.display = "none";
  if (passInp) passInp.value = "";
  if (modal) {
    modal.classList.add("active");
    setTimeout(() => {
      if (userInp) {
        if (!userInp.value) userInp.focus();
        else if (passInp) passInp.focus();
      }
    }, 100);
  }
}

function closeAdminLoginModal() {
  const modal = document.getElementById("admin-login-modal");
  if (modal) modal.classList.remove("active");
}

function toggleAdminPasswordVisibility() {
  const passInp = document.getElementById("admin-login-password");
  const btn = document.getElementById("btn-toggle-admin-pw");
  if (!passInp) return;
  if (passInp.type === "password") {
    passInp.type = "text";
    if (btn) btn.innerText = "🙈";
  } else {
    passInp.type = "password";
    if (btn) btn.innerText = "👁️";
  }
}

async function submitAdminLogin(event) {
  event.preventDefault();
  const userInp = document.getElementById("admin-login-username");
  const passInp = document.getElementById("admin-login-password");
  const errBox = document.getElementById("admin-login-error");
  const submitBtn = document.getElementById("btn-submit-admin-login");

  const username = userInp ? userInp.value.trim() : "";
  const password = passInp ? passInp.value.trim() : "";

  if (!username || !password) {
    if (errBox) {
      errBox.innerText = "⚠️ Vui lòng nhập đầy đủ tài khoản và mật khẩu Admin!";
      errBox.style.display = "block";
    }
    return;
  }

  const origText = submitBtn ? submitBtn.innerHTML : "";
  if (submitBtn) {
    submitBtn.innerHTML = "⏳ Đang xác thực...";
    submitBtn.disabled = true;
  }
  if (errBox) errBox.style.display = "none";

  try {
    const res = await fetch(`${API_BASE}/api/admin/login`, {
      method: "POST",
      headers: getAdminHeaders(),
      body: JSON.stringify({ username, password })
    });
    const data = await res.json();

    if (res.ok && data.success && data.token) {
      appState.adminToken = data.token;
      appState.adminVerified = true;
      safeSetStorage("sp_admin_token", data.token);
      initAdminAuthUI();
      closeAdminLoginModal();
      showToast("✅ Xác thực Quản trị viên thành công!", "success");
      switchTab("admin");
    } else {
      if (errBox) {
        errBox.innerText = `⚠️ ${data.message || "Sai tài khoản hoặc mật khẩu Quản trị viên!"}`;
        errBox.style.display = "block";
      }
      showToast(data.message || "Sai tài khoản hoặc mật khẩu Admin!", "error");
    }
  } catch (err) {
    console.error("Admin login error:", err);
    if (errBox) {
      errBox.innerText = "⚠️ Lỗi kết nối máy chủ khi xác thực!";
      errBox.style.display = "block";
    }
  } finally {
    if (submitBtn) {
      submitBtn.innerHTML = origText;
      submitBtn.disabled = false;
    }
  }
}

async function logoutAdmin() {
  const token = appState.adminToken;
  if (IS_LOCAL_ADMIN && token) {
    try {
      await fetch(`${API_BASE}/api/admin/logout`, {
        method: "POST",
        headers: getAdminHeaders(),
        body: JSON.stringify({})
      });
    } catch (e) {}
  }

  appState.adminToken = null;
  appState.adminVerified = false;
  appState.adminStats = null;
  appState.adminBookings = [];
  appState.revealedPhones = {};
  safeRemoveStorage("sp_admin_token");
  initAdminAuthUI();

  // Xóa dữ liệu nhạy cảm trên DOM ngay khi đăng xuất
  const tbody = document.getElementById("admin-bookings-tbody");
  if (tbody) {
    tbody.innerHTML = `<tr><td colspan="8" style="text-align: center; color: var(--text-muted); padding: 2rem;">🔒 Vui lòng đăng nhập Quản trị viên để xem dữ liệu.</td></tr>`;
  }
  const logContainer = document.getElementById("admin-logs-list");
  if (logContainer) logContainer.innerHTML = "";
  const slotsGrid = document.getElementById("admin-lot-slots-grid");
  if (slotsGrid) slotsGrid.innerHTML = "";
  ["kpi-occupancy", "kpi-revenue", "kpi-total-bookings", "kpi-available-slots"].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.innerText = "--";
  });

  if (appState.currentLot) {
    loadSlots(appState.currentLot.id);
  }
  switchTab("booking");
  showToast("🔒 Đã đăng xuất khỏi chế độ Quản trị Hệ thống!", "info");
}
