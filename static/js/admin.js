/* SmartParking.vn — Dedicated Enterprise Admin Portal Controller */
(function () {
  "use strict";

  const OWNER_KEY_STORAGE = "sp_owner_key";
  const ADMIN_TOKEN_STORAGE = "sp_admin_token";

  const state = {
    ownerKey: "",
    adminToken: "",
    username: "admin",
    activeSection: "overview",
    stats: null,
    lots: [],
    wards: [],
    bookings: [],
    logs: [],
    revealedPhones: {},
    selectedLotId: null,
    selectedFloor: null,
    currentSlots: [],
    pendingOvertimeCode: null,
    autoRefreshTimer: null,
    overviewDays: 14,
    overviewWard: "all",
    dateFrom: "",
    dateTo: "",
    drillDate: null,
    granularity: "day",
    seriesVisible: { base: true, overtime: true, bookings: true }
  };

  const SECTION_META = {
    overview: ["Tổng quan Vận hành", "Mạng lưới 110 bãi đỗ trọng điểm • 22 phường nội thành Hà Nội"],
    bookings: ["Điều hành Barrier & Đơn đặt chỗ", "Xác nhận xe vào/ra bãi, kiểm soát phụ phí quá giờ 30.000đ/10p và quản trị đơn"],
    "floor-map": ["Sơ đồ 2D & Điều phối Ô đỗ", "Giám sát biển số xe thực tế, khóa/mở bảo trì ô đỗ (Chế độ Quản trị)"],
    lots: ["Quản lý 110 Bãi đỗ & Bảng giá", "Theo dõi công suất 6.312 vị trí và điều chỉnh đơn giá theo giờ"],
    logs: ["Nhật ký Hoạt động & Kiểm toán An ninh", "Theo dõi kiểm toán barrier, đăng nhập và cảnh báo giới hạn tần suất"]
  };

  // --- Safe Storage ---
  function getLocal(k) { try { return localStorage.getItem(k) || ""; } catch { return ""; } }
  function setLocal(k, v) { try { localStorage.setItem(k, v); } catch {} }
  function removeLocal(k) { try { localStorage.removeItem(k); } catch {} }
  function getSession(k) { try { return sessionStorage.getItem(k) || ""; } catch { return ""; } }
  function setSession(k, v) { try { sessionStorage.setItem(k, v); } catch {} }
  function removeSession(k) { try { sessionStorage.removeItem(k); } catch {} }

  // --- Dọn khóa cũ (nếu còn lưu trong trình duyệt) & nạp Session Token ---
  function bootstrapOwnerKeyFromUrl() {
    removeLocal(OWNER_KEY_STORAGE);
    if (window.location.hash && window.history && window.history.replaceState) {
      window.history.replaceState(null, "", window.location.pathname);
    }
    state.ownerKey = "";
    const tok = getSession(ADMIN_TOKEN_STORAGE);
    state.adminToken = /^[\x20-\x7E]+$/.test(tok) ? tok : "";
  }

  function adminHeaders() {
    const h = { "Content-Type": "application/json" };
    if (state.adminToken && /^[\x20-\x7E]+$/.test(state.adminToken)) {
      h["X-Admin-Token"] = state.adminToken;
    }
    return h;
  }

  function fmtMoney(n) {
    return (Number(n) || 0).toLocaleString("vi-VN") + "đ";
  }

  function esc(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function maskPhone(phone, id) {
    const p = String(phone || "");
    if (state.revealedPhones[id] || p.length < 7) return p || "--";
    return p.slice(0, 3) + "****" + p.slice(-3);
  }

  function toast(msg, type = "info") {
    const box = document.getElementById("toast-container");
    if (!box) return;
    const el = document.createElement("div");
    el.className = `toast ${type}`;
    el.textContent = msg;
    box.appendChild(el);
    setTimeout(() => { el.remove(); }, 3600);
  }

  async function apiFetch(url, opts = {}) {
    const res = await fetch(url, {
      ...opts,
      headers: { ...adminHeaders(), ...(opts.headers || {}) }
    });
    let data = {};
    try { data = await res.json(); } catch {}
    if (res.status === 403 && data.gate_blocked) {
      showScreen("gate-blocked");
      throw new Error(data.message || "Bị chặn bởi bảo mật Lớp 1 (403)");
    }
    if (res.status === 401 && data.requires_login) {
      state.adminToken = "";
      removeSession(ADMIN_TOKEN_STORAGE);
      showScreen("login");
      throw new Error(data.message || "Phiên đăng nhập hết hạn");
    }
    return { res, data };
  }

  // --- Screen Management ---
  function showScreen(name) {
    document.getElementById("screen-gate-blocked").classList.toggle("hidden", name !== "gate-blocked");
    document.getElementById("screen-login").classList.toggle("hidden", name !== "login");
    document.getElementById("admin-shell").classList.toggle("hidden", name !== "shell");
    if (name !== "shell") stopAutoRefresh();
  }

  async function verifyAccessAndBoot() {
    try {
      const res = await fetch("/api/admin/verify", { headers: adminHeaders() });
      const data = await res.json().catch(() => ({}));
      if (res.ok && data.authorized) {
        state.username = data.username || "admin";
        document.getElementById("sidebar-admin-name").textContent = state.username;
        showScreen("shell");
        await refreshAllData();
        startAutoRefresh();
        return;
      }
      showScreen("login");
    } catch (err) {
      showScreen("login");
    }
  }

  // --- Login & Logout ---
  async function handleLoginSubmit(e) {
    e.preventDefault();
    const u = document.getElementById("login-username").value.trim();
    const p = document.getElementById("login-password").value.trim();
    const errBox = document.getElementById("login-error");
    const btn = document.getElementById("login-submit-btn");
    errBox.classList.add("hidden");
    btn.disabled = true;
    btn.textContent = "Đang xác thực...";

    try {
      const res = await fetch("/api/admin/login", {
        method: "POST",
        headers: adminHeaders(),
        body: JSON.stringify({ username: u, password: p })
      });
      const data = await res.json().catch(() => ({}));
      if (res.status === 403 || data.gate_blocked) {
        showScreen("gate-blocked");
        return;
      }
      if (!res.ok || !data.success) {
        errBox.textContent = data.message || "Đăng nhập thất bại!";
        errBox.classList.remove("hidden");
        return;
      }
      state.adminToken = data.token;
      state.username = data.username || u;
      setSession(ADMIN_TOKEN_STORAGE, data.token);
      document.getElementById("sidebar-admin-name").textContent = state.username;
      document.getElementById("login-password").value = "";
      showScreen("shell");
      toast("Đăng nhập Cổng Quản trị thành công!", "success");
      await refreshAllData();
      startAutoRefresh();
    } catch (err) {
      errBox.textContent = "Lỗi kết nối tới máy chủ!";
      errBox.classList.remove("hidden");
    } finally {
      btn.disabled = false;
      btn.textContent = "Đăng nhập Cổng Quản trị →";
    }
  }

  async function handleLogout() {
    try {
      await fetch("/api/admin/logout", { method: "POST", headers: adminHeaders() });
    } catch {}
    state.adminToken = "";
    removeSession(ADMIN_TOKEN_STORAGE);
    stopAutoRefresh();
    showScreen("login");
    toast("Đã đăng xuất phiên Quản trị.", "info");
  }

  // --- Data Sync ---
  async function refreshAllData() {
    try {
      const [statsRes, lotsRes, bookingsRes, logsRes] = await Promise.all([
        apiFetch("/api/admin/stats?days=30&ward=all"),
        apiFetch("/api/lots"),
        apiFetch("/api/admin/bookings?limit=600"),
        apiFetch("/api/admin/logs?limit=150")
      ]);

      state.stats = statsRes.data.stats;
      state.lots = lotsRes.data.lots || [];
      state.wards = lotsRes.data.wards || [];
      state.bookings = bookingsRes.data.bookings || [];
      state.logs = logsRes.data.logs || [];

      renderOverview();
      renderBookingsTable();
      populateLotSelectors();
      renderLotsTable();
      renderLogsTable();

      if (state.activeSection === "floor-map" && state.selectedLotId) {
        await loadFloorMapSlots(state.selectedLotId, state.selectedFloor);
      }

      const now = new Date();
      document.getElementById("last-sync-label").textContent =
        "Cập nhật: " + now.toLocaleTimeString("vi-VN", { hour12: false });
    } catch (err) {
      console.error(err);
    }
  }

  function startAutoRefresh() {
    stopAutoRefresh();
    const toggle = document.getElementById("toggle-autorefresh");
    if (!toggle || !toggle.checked) return;
    state.autoRefreshTimer = setInterval(() => {
      if (!document.hidden && !document.getElementById("admin-shell").classList.contains("hidden")) {
        refreshAllData();
      }
    }, 15000);
  }

  function stopAutoRefresh() {
    if (state.autoRefreshTimer) {
      clearInterval(state.autoRefreshTimer);
      state.autoRefreshTimer = null;
    }
  }

  // --- Section Switching ---
  function switchSection(sec) {
    state.activeSection = sec;
    document.querySelectorAll(".side-link").forEach(b => {
      b.classList.toggle("active", b.dataset.section === sec);
    });
    document.querySelectorAll(".admin-section").forEach(s => {
      s.classList.toggle("active", s.id === `sec-${sec}`);
    });
    const meta = SECTION_META[sec] || ["Cổng Quản trị", ""];
    document.getElementById("topbar-title").textContent = meta[0];
    document.getElementById("topbar-subtitle").textContent = meta[1];

    if (sec === "floor-map") {
      if (!state.selectedLotId && state.lots.length > 0) {
        state.selectedLotId = state.lots[0].id;
      }
      if (state.selectedLotId) {
        document.getElementById("map-lot-select").value = String(state.selectedLotId);
        loadFloorMapSlots(state.selectedLotId, state.selectedFloor);
      }
    }
  }

  // --- MODULE 1: INSTANT CLIENT-SIDE EXECUTIVE ANALYTICS (<5ms, ZERO LAG) ---
  function fmtShortMoney(n) {
    const v = Number(n) || 0;
    if (v >= 1000000) return (v / 1000000).toFixed(1).replace(/\.0$/, "") + "tr";
    if (v >= 1000) return Math.round(v / 1000) + "k";
    return String(v);
  }

  function toIsoDate(d) {
    const y = d.getFullYear();
    const m = String(d.getMonth() + 1).padStart(2, "0");
    const day = String(d.getDate()).padStart(2, "0");
    return `${y}-${m}-${day}`;
  }

  function parseIsoDate(s) {
    const [y, m, d] = s.split("-").map(Number);
    return new Date(y, (m || 1) - 1, d || 1);
  }

  function fmtDDMM(iso) {
    return `${iso.slice(8, 10)}/${iso.slice(5, 7)}`;
  }

  function applyDeltaPill(el, delta) {
    if (!el) return;
    if (delta === null || delta === undefined) {
      el.className = "delta-pill neutral";
      el.textContent = "Toàn kỳ";
      return;
    }
    if (delta > 0) {
      el.className = "delta-pill up";
      el.textContent = `▲ +${delta}%`;
    } else if (delta < 0) {
      el.className = "delta-pill down";
      el.textContent = `▼ ${delta}%`;
    } else {
      el.className = "delta-pill neutral";
      el.textContent = "0% so kỳ trước";
    }
  }

  function computeInstantAnalytics() {
    const today = new Date();
    today.setHours(0, 0, 0, 0);
    const todayIso = toIsoDate(today);

    const wardFilter = state.overviewWard && state.overviewWard !== "all" ? state.overviewWard : null;

    // 1. Determine active date range [fromIso, toIso]
    let fromIso = "";
    let toIso = todayIso;
    let isAll = false;

    if (state.drillDate) {
      fromIso = state.drillDate;
      toIso = state.drillDate;
    } else if (state.dateFrom && state.dateTo) {
      fromIso = state.dateFrom <= state.dateTo ? state.dateFrom : state.dateTo;
      toIso = state.dateFrom <= state.dateTo ? state.dateTo : state.dateFrom;
    } else if (state.overviewDays === 0) {
      isAll = true;
      const dates = state.bookings
        .map(b => String(b.start_time || "").slice(0, 10))
        .filter(s => /^\d{4}-\d{2}-\d{2}$/.test(s))
        .sort();
      fromIso = dates.length ? dates[0] : toIsoDate(new Date(today.getTime() - 29 * 86400000));
      toIso = todayIso;
    } else {
      const span = Math.max(1, state.overviewDays || 14);
      const startD = new Date(today.getTime() - (span - 1) * 86400000);
      fromIso = toIsoDate(startD);
      toIso = todayIso;
    }

    // Sync date picker inputs without triggering change events
    const inpFrom = document.getElementById("overview-date-from");
    const inpTo = document.getElementById("overview-date-to");
    if (inpFrom && inpFrom.value !== fromIso) inpFrom.value = fromIso;
    if (inpTo && inpTo.value !== toIso) inpTo.value = toIso;

    const fromDt = parseIsoDate(fromIso);
    const toDt = parseIsoDate(toIso);
    const spanDays = Math.max(1, Math.round((toDt - fromDt) / 86400000) + 1);
    const isSingleDay = spanDays === 1;

    // Previous period for +% comparison
    const prevToDt = new Date(fromDt.getTime() - 86400000);
    const prevFromDt = new Date(prevToDt.getTime() - (spanDays - 1) * 86400000);
    const prevFromIso = toIsoDate(prevFromDt);
    const prevToIso = toIsoDate(prevToDt);

    // 2. Real-time slot KPIs filtered by ward
    const scopedLots = wardFilter ? state.lots.filter(l => l.ward === wardFilter) : state.lots;
    const totalSlots = scopedLots.reduce((acc, l) => acc + (Number(l.total_slots ?? l.total_count) || 0), 0);
    const availSlots = scopedLots.reduce((acc, l) => acc + (Number(l.available_count ?? l.available_slots) || 0), 0);
    const usedSlots = Math.max(0, totalSlots - availSlots);
    const occRate = totalSlots > 0 ? Number(((usedSlots / totalSlots) * 100).toFixed(1)) : 0;
    const maintSlots = wardFilter ? 0 : ((state.stats && state.stats.slots && state.stats.slots.maintenance) || 0);

    // 3. Aggregate bookings in RAM (<2ms)
    let periodRev = 0, periodOtRev = 0, periodBookings = 0, periodValid = 0;
    let prevRev = 0, prevBookings = 0;
    const payBk = { qr_count: 0, qr_amount: 0, cash_count: 0, cash_amount: 0 };
    const stBk = { completed: 0, checked_in: 0, booked: 0, cancelled_expired: 0 };
    const wardRevMap = {};
    const bucketMap = new Map();

    // Pre-seed buckets
    if (isSingleDay) {
      for (let h = 6; h <= 22; h++) {
        const key = String(h).padStart(2, "0");
        bucketMap.set(key, { key, label: `${key}h`, base_revenue: 0, overtime_revenue: 0, total_revenue: 0, bookings: 0, clickable: false });
      }
    } else if (state.granularity === "week" && spanDays >= 8) {
      let cur = new Date(fromDt.getTime());
      let wIdx = 1;
      while (cur <= toDt) {
        const wEnd = new Date(Math.min(toDt.getTime(), cur.getTime() + 6 * 86400000));
        const k = `W${wIdx}`;
        bucketMap.set(k, {
          key: k,
          startIso: toIsoDate(cur),
          endIso: toIsoDate(wEnd),
          label: `${fmtDDMM(toIsoDate(cur))}-${fmtDDMM(toIsoDate(wEnd))}`,
          base_revenue: 0, overtime_revenue: 0, total_revenue: 0, bookings: 0, clickable: false
        });
        cur = new Date(wEnd.getTime() + 86400000);
        wIdx++;
      }
    } else {
      for (let i = 0; i < spanDays; i++) {
        const dIso = toIsoDate(new Date(fromDt.getTime() + i * 86400000));
        bucketMap.set(dIso, {
          key: dIso,
          label: fmtDDMM(dIso),
          base_revenue: 0, overtime_revenue: 0, total_revenue: 0, bookings: 0, clickable: true
        });
      }
    }

    const weekBuckets = state.granularity === "week" && !isSingleDay && spanDays >= 8 ? [...bucketMap.values()] : null;

    for (const b of state.bookings) {
      if (wardFilter && b.lot_ward !== wardFilter) continue;
      const stStr = String(b.start_time || "");
      const bDate = stStr.slice(0, 10);
      if (!/^\d{4}-\d{2}-\d{2}$/.test(bDate)) continue;

      const cSt = b.checkin_status || "";
      const isValid = cSt !== "cancelled" && cSt !== "expired";
      const totA = Number(b.total_amount) || 0;
      const otA = Number(b.overtime_fee) || 0;
      const baseA = Math.max(0, totA - otA);

      const inCur = isAll || (bDate >= fromIso && bDate <= toIso);
      const inPrev = !isAll && (bDate >= prevFromIso && bDate <= prevToIso);

      if (inCur) {
        periodBookings++;
        if (cSt === "completed") stBk.completed++;
        else if (cSt === "checked_in") stBk.checked_in++;
        else if (cSt === "booked") stBk.booked++;
        else stBk.cancelled_expired++;

        if (isValid) {
          periodValid++;
          periodRev += totA;
          periodOtRev += otA;
          const pm = String(b.payment_method || "").toLowerCase();
          if (pm === "cash") {
            payBk.cash_count++;
            payBk.cash_amount += totA;
          } else {
            payBk.qr_count++;
            payBk.qr_amount += totA;
          }
          const wn = b.lot_ward || "Khác";
          if (!wardRevMap[wn]) wardRevMap[wn] = { revenue: 0, bookings: 0 };
          wardRevMap[wn].revenue += totA;
          wardRevMap[wn].bookings++;
        }

        // Put into chart bucket
        let targetBucket = null;
        if (isSingleDay) {
          const hr = Math.max(6, Math.min(22, parseInt(stStr.slice(11, 13), 10) || 8));
          targetBucket = bucketMap.get(String(hr).padStart(2, "0"));
        } else if (weekBuckets) {
          targetBucket = weekBuckets.find(wb => bDate >= wb.startIso && bDate <= wb.endIso);
        } else {
          targetBucket = bucketMap.get(bDate);
        }
        if (targetBucket) {
          targetBucket.bookings++;
          if (isValid) {
            targetBucket.base_revenue += baseA;
            targetBucket.overtime_revenue += otA;
            targetBucket.total_revenue += totA;
          }
        }
      } else if (inPrev) {
        prevBookings++;
        if (isValid) prevRev += totA;
      }
    }

    const pctDelta = (c, p) => (isAll || p <= 0 ? null : Number((((c - p) / p) * 100).toFixed(1)));

    // Ward performance
    const wardSlotMap = {};
    for (const l of scopedLots) {
      const w = l.ward || "Khác";
      if (!wardSlotMap[w]) wardSlotMap[w] = { ward: w, lots_count: 0, total_slots: 0, used_slots: 0 };
      wardSlotMap[w].lots_count++;
      const lTot = Number(l.total_slots ?? l.total_count) || 0;
      const lAv = Number(l.available_count ?? l.available_slots) || 0;
      wardSlotMap[w].total_slots += lTot;
      wardSlotMap[w].used_slots += Math.max(0, lTot - lAv);
    }
    const wardPerf = Object.values(wardSlotMap).map(w => {
      const rv = wardRevMap[w.ward] || { revenue: 0, bookings: 0 };
      return {
        ...w,
        occupancy_pct: w.total_slots > 0 ? Number(((w.used_slots / w.total_slots) * 100).toFixed(1)) : 0,
        revenue: rv.revenue,
        bookings: rv.bookings
      };
    }).sort((a, b) => b.revenue - a.revenue || b.occupancy_pct - a.occupancy_pct).slice(0, 10);

    // Hotspots
    const hotspots = scopedLots.map(l => {
      const ts = Number(l.total_slots ?? l.total_count) || 1;
      const av = Number(l.available_count ?? l.available_slots) || 0;
      const us = Math.max(0, ts - av);
      return {
        id: l.id, name: l.name, ward: l.ward,
        available_slots: av, total_slots: ts, used_slots: us,
        occupancy_pct: Number(((us / ts) * 100).toFixed(1))
      };
    }).sort((a, b) => b.occupancy_pct - a.occupancy_pct || b.used_slots - a.used_slots).slice(0, 6);

    return {
      isSingleDay, spanDays, fromIso, toIso, isAll,
      totalSlots, availSlots, usedSlots, occRate, maintSlots, scopedLotsCount: scopedLots.length,
      periodRev, periodOtRev, periodBookings,
      revDelta: pctDelta(periodRev, prevRev),
      bookDelta: pctDelta(periodBookings, prevBookings),
      aov: periodValid > 0 ? Math.round(periodRev / periodValid) : 0,
      completionRate: periodBookings > 0 ? Number(((periodValid / periodBookings) * 100).toFixed(1)) : 100.0,
      series: [...bucketMap.values()],
      payBk, stBk, wardPerf, hotspots
    };
  }

  function renderOverview() {
    if (!state.lots.length && !state.stats) return;
    const an = computeInstantAnalytics();

    document.getElementById("kpi-revenue").textContent = fmtMoney(an.periodRev);
    document.getElementById("kpi-overtime-rev").textContent = fmtMoney(an.periodOtRev);
    document.getElementById("kpi-aov").textContent = fmtMoney(an.aov);
    applyDeltaPill(document.getElementById("kpi-rev-delta"), an.revDelta);

    document.getElementById("kpi-total-bookings").textContent = an.periodBookings.toLocaleString("vi-VN");
    document.getElementById("kpi-completion-rate").textContent = `${an.completionRate}%`;
    document.getElementById("kpi-active-cars").textContent = an.usedSlots.toLocaleString("vi-VN");
    applyDeltaPill(document.getElementById("kpi-book-delta"), an.bookDelta);

    document.getElementById("kpi-occupancy").textContent = `${an.occRate}%`;
    document.getElementById("kpi-occupancy-bar").style.width = `${Math.min(100, an.occRate)}%`;

    document.getElementById("kpi-available-slots").textContent = an.availSlots.toLocaleString("vi-VN");
    document.getElementById("kpi-total-slots").textContent = an.totalSlots.toLocaleString("vi-VN");
    document.getElementById("kpi-maint-badge").textContent = `${an.maintSlots} bảo trì`;
    document.getElementById("kpi-scope-label").textContent =
      state.overviewWard && state.overviewWard !== "all" ? `${state.overviewWard} (${an.scopedLotsCount} bãi)` : `${an.scopedLotsCount} bãi`;

    const openBookings = state.bookings.filter(x => x.checkin_status === "booked" || x.checkin_status === "checked_in").length;
    document.getElementById("badge-active-bookings").textContent = String(openBookings);

    // Chart header dynamic title + drill-back button + granularity pills
    const titleEl = document.getElementById("rev-chart-title");
    const subEl = document.getElementById("rev-chart-subtitle");
    const granBox = document.getElementById("chart-granularity-pills");
    const drillBtn = document.getElementById("btn-drill-back");
    if (an.isSingleDay) {
      titleEl.textContent = `Biểu đồ Doanh thu & Lượt gửi theo khung giờ (Ngày ${fmtDDMM(an.fromIso)})`;
      subEl.textContent = "Phân tích giờ cao điểm 06h–22h • Di chuột vào từng khung giờ để xem chi tiết";
      granBox.classList.add("hidden");
      drillBtn.classList.toggle("hidden", !state.drillDate);
    } else {
      const modeLbl = state.granularity === "week" && an.spanDays >= 8 ? "theo tuần" : "theo ngày";
      titleEl.textContent = `Biểu đồ Doanh thu & Lượt gửi ${modeLbl} (${fmtDDMM(an.fromIso)} → ${fmtDDMM(an.toIso)})`;
      subEl.textContent = "Di chuột xem chi tiết • Nhấp vào cột ngày để soi từng khung giờ • Nhấp chú thích để bật/tắt lớp";
      granBox.classList.toggle("hidden", an.spanDays < 8);
      drillBtn.classList.add("hidden");
    }

    // Alert strip
    const overtimeList = state.bookings.filter(x => x.is_overtime);
    const noshowList = state.bookings.filter(x => x.is_noshow_overdue);
    const secCount = state.logs.filter(l => (l.action || "").includes("SECURITY") || (l.action || "").includes("FAILED")).length;
    document.getElementById("overview-alert-text").innerHTML =
      `Hiện có <strong>${overtimeList.length}</strong> xe quá giờ cần thu phụ phí, ` +
      `<strong>${noshowList.length}</strong> đơn chờ quá 30 phút và ` +
      `<strong>${secCount}</strong> cảnh báo an ninh gần nhất.`;

    renderRevenueDailyChart(an.series, an.isSingleDay);
    renderPaymentAndStatusChart(an.payBk, an.stBk);
    renderWardPerformance(an.wardPerf);
    renderHotspots(an.hotspots);

    const recent = (state.logs || []).slice(0, 5);
    document.getElementById("overview-recent-logs").innerHTML = recent.length
      ? recent.map(l => {
          const isSec = (l.action || "").includes("SECURITY") || (l.action || "").includes("FAILED");
          return `
            <div class="compact-log-item ${isSec ? "sec" : ""}">
              <div class="compact-log-head">
                <strong>${esc(l.action)}</strong>
                <span>${esc(l.created_at || "")}</span>
              </div>
              <div>${esc(l.description)}</div>
            </div>`;
        }).join("")
      : `<div class="muted-text">Chưa có nhật ký hoạt động.</div>`;
  }

  function renderRevenueDailyChart(series, isHourly) {
    const wrap = document.getElementById("chart-revenue-daily");
    if (!wrap) return;
    if (!series.length) {
      wrap.innerHTML = `<div class="muted-text" style="padding:32px;text-align:center;">Chưa có dữ liệu doanh thu trong kỳ chọn.</div>`;
      return;
    }

    const showBase = state.seriesVisible.base;
    const showOt = state.seriesVisible.overtime;
    const showBook = state.seriesVisible.bookings;

    const W = 660, H = 248, padL = 50, padR = 32, padT = 18, padB = 34;
    const plotW = W - padL - padR;
    const plotH = H - padT - padB;
    const maxRev = Math.max(50000, ...series.map(d => (showBase ? d.base_revenue : 0) + (showOt ? d.overtime_revenue : 0)));
    const maxBook = Math.max(3, ...series.map(d => d.bookings || 0));
    const stepX = plotW / series.length;
    const barW = Math.min(30, Math.max(8, stepX * 0.58));

    let gridSvg = "";
    for (let i = 0; i <= 4; i++) {
      const y = padT + plotH - (plotH * i) / 4;
      const val = Math.round((maxRev * i) / 4);
      gridSvg += `<line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="#e2e8f0" stroke-dasharray="3 3" />`;
      gridSvg += `<text x="${padL - 8}" y="${y + 4}" text-anchor="end" font-size="10.5" fill="#64748b">${fmtShortMoney(val)}</text>`;
    }

    let barsSvg = "";
    const linePts = [];
    const labelStride = series.length > 20 ? 3 : series.length > 12 ? 2 : 1;
    series.forEach((d, idx) => {
      const cx = padL + stepX * idx + stepX / 2;
      const x = cx - barW / 2;
      const baseVal = showBase ? (d.base_revenue || 0) : 0;
      const otVal = showOt ? (d.overtime_revenue || 0) : 0;
      const baseH = (baseVal / maxRev) * plotH;
      const otH = (otVal / maxRev) * plotH;
      const yBase = padT + plotH - baseH;
      const yOt = yBase - otH;

      const ly = padT + plotH - ((d.bookings || 0) / maxBook) * plotH;
      linePts.push([cx, ly, d]);

      const showLbl = idx % labelStride === 0 || idx === series.length - 1;
      barsSvg += `
        <g class="svg-bar-group" data-idx="${idx}" data-drill="${d.clickable ? esc(d.key) : ""}">
          <rect x="${cx - stepX / 2}" y="${padT}" width="${stepX}" height="${plotH}" fill="transparent" />
          ${baseH > 0.5 ? `<rect class="bar-rect" x="${x}" y="${yBase}" width="${barW}" height="${baseH}" rx="3" fill="#2563eb" />` : ""}
          ${otH > 0.5 ? `<rect class="bar-rect" x="${x}" y="${yOt}" width="${barW}" height="${otH}" rx="2" fill="#f59e0b" />` : ""}
          ${showLbl ? `<text x="${cx}" y="${H - 12}" text-anchor="middle" font-size="10" fill="#64748b">${esc(d.label)}</text>` : ""}
        </g>`;
    });

    const polyStr = linePts.map(p => `${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(" ");
    const lineSvg = showBook
      ? `<polyline fill="none" stroke="#059669" stroke-width="2.2" points="${polyStr}" pointer-events="none" />` +
        linePts.map((p, idx) =>
          `<circle cx="${p[0].toFixed(1)}" cy="${p[1].toFixed(1)}" r="3.4" fill="#059669" stroke="#fff" stroke-width="1.4" data-idx="${idx}" />`
        ).join("")
      : "";

    wrap.innerHTML = `
      <svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="xMidYMid meet">
        ${gridSvg}
        ${barsSvg}
        ${lineSvg}
      </svg>
      <div class="svg-tooltip hidden" id="rev-chart-tooltip"></div>`;

    const tip = document.getElementById("rev-chart-tooltip");
    wrap.querySelectorAll(".svg-bar-group, circle[data-idx]").forEach(el => {
      el.addEventListener("mouseenter", e => {
        const d = series[Number(el.dataset.idx)];
        if (!d) return;
        const heading = isHourly ? `Khung giờ ${esc(d.label)}` : `Kỳ ${esc(d.label)}`;
        tip.innerHTML =
          `<strong>${heading}</strong><br/>` +
          `Doanh thu vé: <strong>${fmtMoney(d.base_revenue)}</strong><br/>` +
          `Phụ phí quá giờ: <strong>${fmtMoney(d.overtime_revenue)}</strong><br/>` +
          `Số lượt gửi: <strong>${d.bookings} lượt</strong>` +
          (d.clickable ? `<br/><span style="color:#93c5fd;font-size:11px;">Nhấp để xem theo khung giờ</span>` : "");
        const rect = wrap.getBoundingClientRect();
        tip.style.left = `${Math.min(rect.width - 105, Math.max(105, e.clientX - rect.left))}px`;
        tip.style.top = `${Math.max(62, e.clientY - rect.top)}px`;
        tip.classList.remove("hidden");
      });
      el.addEventListener("mouseleave", () => tip.classList.add("hidden"));
      if (el.dataset.drill) {
        el.addEventListener("click", () => {
          state.drillDate = el.dataset.drill;
          renderOverview();
        });
      }
    });
  }

  function renderPaymentAndStatusChart(pay, st) {
    const donutBox = document.getElementById("chart-payment-donut");
    const statusBox = document.getElementById("chart-status-bars");
    if (!donutBox || !statusBox) return;

    const qrAmt = pay.qr_amount || 0;
    const cashAmt = pay.cash_amount || 0;
    const totalAmt = qrAmt + cashAmt;
    const qrPct = totalAmt > 0 ? Math.round((qrAmt / totalAmt) * 100) : 0;
    const cashPct = totalAmt > 0 ? 100 - qrPct : 0;

    const R = 50, C = 2 * Math.PI * R;
    const qrDash = totalAmt > 0 ? (qrAmt / totalAmt) * C : 0;

    donutBox.innerHTML = `
      <div class="donut-svg-box">
        <svg viewBox="0 0 120 120">
          <circle cx="60" cy="60" r="${R}" fill="none" stroke="#e2e8f0" stroke-width="14" />
          <circle cx="60" cy="60" r="${R}" fill="none" stroke="#f59e0b" stroke-width="14"
            stroke-dasharray="${C} ${C}" transform="rotate(-90 60 60)" />
          <circle cx="60" cy="60" r="${R}" fill="none" stroke="#2563eb" stroke-width="14"
            stroke-dasharray="${qrDash.toFixed(1)} ${C.toFixed(1)}" transform="rotate(-90 60 60)" />
        </svg>
        <div class="donut-center-label">
          <strong>${qrPct}%</strong>
          <span>Không tiền mặt</span>
        </div>
      </div>
      <div class="donut-legend">
        <div class="donut-leg-row">
          <div class="donut-leg-left"><i class="donut-leg-swatch" style="background:#2563eb"></i>QR / Ví điện tử</div>
          <div class="donut-leg-val"><strong>${fmtMoney(qrAmt)}</strong><span>${pay.qr_count || 0} đơn (${qrPct}%)</span></div>
        </div>
        <div class="donut-leg-row">
          <div class="donut-leg-left"><i class="donut-leg-swatch" style="background:#f59e0b"></i>Tiền mặt tại bãi</div>
          <div class="donut-leg-val"><strong>${fmtMoney(cashAmt)}</strong><span>${pay.cash_count || 0} đơn (${cashPct}%)</span></div>
        </div>
      </div>`;

    const totSt = Math.max(1, (st.completed || 0) + (st.checked_in || 0) + (st.booked || 0) + (st.cancelled_expired || 0));
    const rows = [
      ["Hoàn thành", st.completed || 0, "#059669"],
      ["Đang đỗ", st.checked_in || 0, "#2563eb"],
      ["Chờ vào bãi", st.booked || 0, "#f59e0b"],
      ["Hủy / Quá 30p", st.cancelled_expired || 0, "#94a3b8"]
    ];
    statusBox.innerHTML = rows.map(([lbl, cnt, col]) => {
      const pct = Math.round((cnt / totSt) * 100);
      return `
        <div class="st-bar-row">
          <span>${lbl}</span>
          <div class="st-bar-track"><div class="st-bar-fill" style="width:${pct}%;background:${col}"></div></div>
          <strong class="text-right">${cnt}</strong>
        </div>`;
    }).join("");
  }

  function renderWardPerformance(wards) {
    const box = document.getElementById("chart-ward-performance");
    if (!box) return;
    if (!wards.length) {
      box.innerHTML = `<div class="muted-text">Chưa có dữ liệu phường trong phạm vi lọc.</div>`;
      return;
    }
    const maxRev = Math.max(1, ...wards.map(w => w.revenue || 0));
    box.innerHTML = wards.map(w => {
      const revPct = Math.max(4, Math.round(((w.revenue || 0) / maxRev) * 100));
      const cls = w.occupancy_pct >= 75 ? "high" : w.occupancy_pct >= 50 ? "mid" : "";
      return `
        <div class="ward-row">
          <div class="ward-row-head">
            <span><span class="ward-name">${esc(w.ward)}</span> <span class="ward-meta">(${w.lots_count} bãi • ${w.occupancy_pct}% lấp đầy)</span></span>
            <span class="ward-rev">${fmtMoney(w.revenue)}</span>
          </div>
          <div class="bar-track"><div class="bar-fill ${cls}" style="width:${revPct}%"></div></div>
        </div>`;
    }).join("");
  }

  function renderHotspots(hotspots) {
    const box = document.getElementById("overview-hotspots");
    if (!box) return;
    const top4 = hotspots.slice(0, 4);
    box.innerHTML = top4.length
      ? top4.map(h => `
          <div class="hotspot-item">
            <div class="hotspot-info">
              <div class="hotspot-name" title="${esc(h.name)}">${esc(h.name)}</div>
              <div class="hotspot-sub">${esc(h.ward)} • Còn <strong>${h.available_slots}/${h.total_slots}</strong> ô trống</div>
            </div>
            <div class="hotspot-right">
              <span class="status-badge ${h.occupancy_pct >= 75 ? "st-sec" : "st-booked"}">${h.occupancy_pct}%</span>
              <button class="btn btn-outline btn-sm" data-hotspot-map="${h.id}">Sơ đồ 2D</button>
            </div>
          </div>`).join("")
      : `<div class="muted-text">Không có bãi điểm nóng.</div>`;
  }

  // --- MODULE 2: BARRIER & BOOKINGS ---
  function renderBookingsTable() {
    const kw = (document.getElementById("booking-search-input").value || "").trim().toLowerCase();
    const st = document.getElementById("booking-status-filter").value;

    const filtered = state.bookings.filter(b => {
      if (st === "cancelled") {
        if (!["cancelled", "expired"].includes(b.checkin_status)) return false;
      } else if (st !== "all" && b.checkin_status !== st) {
        return false;
      }
      if (!kw) return true;
      const hay = `${b.booking_code} ${b.license_plate} ${b.customer_name} ${b.customer_phone} ${b.lot_name} ${b.slot_code}`.toLowerCase();
      return hay.includes(kw);
    });

    const tbody = document.getElementById("bookings-tbody");
    if (!filtered.length) {
      tbody.innerHTML = `<tr><td colspan="6" class="empty-cell">Không có đơn đặt chỗ nào khớp bộ lọc.</td></tr>`;
      return;
    }

    const stLabel = {
      booked: "Chờ vào bãi",
      checked_in: "Đang đỗ",
      completed: "Hoàn thành",
      cancelled: "Đã hủy",
      expired: "Hết hạn 30p"
    };

    tbody.innerHTML = filtered.map(b => {
      const canIn = b.checkin_status === "booked";
      const canOut = b.checkin_status === "booked" || b.checkin_status === "checked_in";
      const canEdit = b.checkin_status === "booked" || b.checkin_status === "checked_in";
      const otBadge = b.is_overtime
        ? `<div><span class="status-badge st-overtime">Quá giờ ${b.live_overtime_minutes}p (+${fmtMoney(b.live_overtime_fee)})</span></div>`
        : "";
      const noshowBadge = b.is_noshow_overdue
        ? `<div><span class="status-badge st-overtime">Quá 30p chưa vào</span></div>`
        : "";
      const payText = b.payment_status === "paid" ? "Đã thanh toán" : "Thu tại cổng";

      return `
        <tr>
          <td>
            <strong><code>${esc(b.booking_code)}</code></strong>
            <div class="muted-text">${esc(b.start_time)} → ${esc(b.end_time)}</div>
          </td>
          <td>
            <div><strong>${esc(b.customer_name)}</strong> <span class="plate-tag">${esc(b.license_plate)}</span></div>
            <div class="muted-text">
              ${esc(maskPhone(b.customer_phone, b.id))}
              <button class="btn-link" style="font-size:11.5px;" data-toggle-phone="${b.id}">
                ${state.revealedPhones[b.id] ? "Ẩn" : "Hiện SĐT"}
              </button>
            </div>
          </td>
          <td>
            <div><strong>${esc(b.lot_name || "--")}</strong></div>
            <div class="muted-text">Ô <strong>${esc(b.slot_code || "--")}</strong> • ${esc(b.floor || "")}</div>
          </td>
          <td>
            <strong>${fmtMoney(b.total_amount)}</strong>
            <div class="muted-text">${esc(payText)}</div>
          </td>
          <td>
            <span class="status-badge st-${esc(b.checkin_status)}">${stLabel[b.checkin_status] || esc(b.checkin_status)}</span>
            ${otBadge}${noshowBadge}
          </td>
          <td class="text-right">
            <div class="action-btns">
              ${canIn ? `<button class="btn btn-primary btn-sm" data-checkin="${esc(b.booking_code)}">Vào bãi</button>` : ""}
              ${canOut ? `<button class="btn btn-success btn-sm" data-checkout="${esc(b.booking_code)}">Ra bãi</button>` : ""}
              ${canEdit ? `<button class="btn btn-outline btn-sm" data-edit-booking="${b.id}">Sửa</button>` : ""}
              ${canEdit ? `<button class="btn btn-warning btn-sm" data-cancel-booking="${b.id}">Hủy</button>` : ""}
            </div>
          </td>
        </tr>`;
    }).join("");
  }

  async function doCheckin(code) {
    const clean = (code || "").trim();
    if (!clean) return toast("Vui lòng nhập mã vé!", "warning");
    try {
      const { data } = await apiFetch("/api/checkin", {
        method: "POST",
        body: JSON.stringify({ booking_code: clean })
      });
      if (data.success) {
        toast(data.message || "Check-in thành công!", "success");
        document.getElementById("barrier-code-input").value = "";
        await refreshAllData();
      } else {
        toast(data.message || "Không thể check-in!", "error");
      }
    } catch (e) { toast(e.message, "error"); }
  }

  async function doCheckout(code, confirmOvertime = false) {
    const clean = (code || "").trim();
    if (!clean) return toast("Vui lòng nhập mã vé!", "warning");
    try {
      const { res, data } = await apiFetch("/api/checkout", {
        method: "POST",
        body: JSON.stringify({ booking_code: clean, confirm_overtime: confirmOvertime })
      });
      if (res.status === 409 && data.overtime_required) {
        state.pendingOvertimeCode = clean;
        document.getElementById("overtime-message").textContent = data.message || "";
        document.getElementById("ot-minutes").textContent = `${data.late_minutes || 0} phút`;
        document.getElementById("ot-fee").textContent = fmtMoney(data.overtime_fee || 0);
        document.getElementById("ot-unpaid").textContent = fmtMoney(data.unpaid_base || 0);
        document.getElementById("ot-total").textContent = fmtMoney(data.total_due || 0);
        openModal("modal-overtime");
        return;
      }
      if (data.success) {
        closeModal("modal-overtime");
        toast(data.message || "Check-out hoàn tất!", "success");
        document.getElementById("barrier-code-input").value = "";
        await refreshAllData();
      } else {
        toast(data.message || "Không thể check-out!", "error");
      }
    } catch (e) { toast(e.message, "error"); }
  }

  async function doExpireOverdue() {
    try {
      const { data } = await apiFetch("/api/admin/bookings/expire-overdue", { method: "POST" });
      toast(data.message || `Đã thu hồi ${data.expired_count || 0} đơn quá hạn 30 phút.`, "success");
      await refreshAllData();
    } catch (e) { toast(e.message, "error"); }
  }

  async function doCancelBooking(id) {
    const reason = prompt("Nhập lý do hủy đơn / thu hồi ô đỗ:", "Admin thu hồi theo yêu cầu vận hành");
    if (reason === null) return;
    try {
      const { data } = await apiFetch(`/api/admin/bookings/${id}/cancel`, {
        method: "POST",
        body: JSON.stringify({ reason })
      });
      if (data.success) {
        toast(data.message || "Đã hủy đơn thành công!", "success");
        await refreshAllData();
      } else {
        toast(data.message || "Không thể hủy đơn!", "error");
      }
    } catch (e) { toast(e.message, "error"); }
  }

  function openEditBookingModal(id) {
    const b = state.bookings.find(x => x.id === Number(id));
    if (!b) return;
    document.getElementById("edit-booking-id").value = b.id;
    document.getElementById("edit-customer-name").value = b.customer_name || "";
    document.getElementById("edit-customer-phone").value = b.customer_phone || "";
    document.getElementById("edit-license-plate").value = b.license_plate || "";
    document.getElementById("edit-vehicle-type").value = b.vehicle_type || "Ô tô 4-5 chỗ";
    openModal("modal-edit-booking");
  }

  async function handleSaveBookingEdit(e) {
    e.preventDefault();
    const id = document.getElementById("edit-booking-id").value;
    try {
      const { data } = await apiFetch(`/api/admin/bookings/${id}`, {
        method: "PUT",
        body: JSON.stringify({
          customer_name: document.getElementById("edit-customer-name").value.trim(),
          customer_phone: document.getElementById("edit-customer-phone").value.trim(),
          license_plate: document.getElementById("edit-license-plate").value.trim(),
          vehicle_type: document.getElementById("edit-vehicle-type").value
        })
      });
      if (data.success) {
        closeModal("modal-edit-booking");
        toast("Đã cập nhật thông tin khách hàng!", "success");
        await refreshAllData();
      } else {
        toast(data.message || "Cập nhật thất bại!", "error");
      }
    } catch (err) { toast(err.message, "error"); }
  }

  function exportBookingsCSV() {
    if (!state.bookings.length) return toast("Không có dữ liệu để xuất!", "warning");
    const headers = ["Ma_Ve", "Khach_Hang", "SDT", "Bien_So", "Bai_Do", "O_Do", "Bat_Dau", "Ket_Thuc", "Tong_Tien_VND", "Trang_Thai", "Thanh_Toan"];
    const rows = state.bookings.map(b => [
      b.booking_code, b.customer_name, b.customer_phone, b.license_plate,
      b.lot_name, b.slot_code, b.start_time, b.end_time,
      b.total_amount, b.checkin_status, b.payment_status
    ].map(v => `"${String(v ?? "").replace(/"/g, '""')}"`).join(","));
    const csv = "\uFEFF" + [headers.join(","), ...rows].join("\n");
    const blob = new Blob([csv], { type: "text/csv;charset=utf-8;" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `SmartParking_BaoCaoDon_${new Date().toISOString().slice(0, 10)}.csv`;
    a.click();
    toast("Đã xuất báo cáo CSV thành công!", "success");
  }

  // --- MODULE 3: 2D FLOOR MAP (MANAGEMENT ONLY - NO BOOKING) ---
  function populateLotSelectors() {
    const wardSel = document.getElementById("lots-ward-filter");
    const curWard = wardSel.value;
    wardSel.innerHTML = `<option value="all">Tất cả ${state.wards.length || 22} phường</option>` +
      state.wards.map(w => `<option value="${esc(w)}">${esc(w)}</option>`).join("");
    if (curWard && [...wardSel.options].some(o => o.value === curWard)) wardSel.value = curWard;

    const ovWardSel = document.getElementById("overview-ward-filter");
    if (ovWardSel) {
      ovWardSel.innerHTML = `<option value="all">📍 Toàn bộ ${state.wards.length || 22} phường nội thành</option>` +
        state.wards.map(w => `<option value="${esc(w)}">📍 ${esc(w)}</option>`).join("");
      if (state.overviewWard && [...ovWardSel.options].some(o => o.value === state.overviewWard)) {
        ovWardSel.value = state.overviewWard;
      }
    }

    filterMapLotDropdown();
  }

  function filterMapLotDropdown() {
    const kw = (document.getElementById("map-lot-search").value || "").trim().toLowerCase();
    const sel = document.getElementById("map-lot-select");
    const matches = state.lots.filter(l =>
      !kw || `${l.name} ${l.ward} ${l.address}`.toLowerCase().includes(kw)
    );
    sel.innerHTML = matches.map(l => {
      const av = Number(l.available_count ?? l.available_slots) || 0;
      return `<option value="${l.id}">[${l.id}] ${esc(l.name)} — ${esc(l.ward)} (${av}/${l.total_slots} trống)</option>`;
    }).join("");
    if (state.selectedLotId && matches.some(l => l.id === Number(state.selectedLotId))) {
      sel.value = String(state.selectedLotId);
    } else if (matches.length > 0 && state.activeSection === "floor-map") {
      state.selectedLotId = matches[0].id;
      sel.value = String(state.selectedLotId);
    }
  }

  async function loadFloorMapSlots(lotId, preferredFloor = null) {
    if (!lotId) return;
    state.selectedLotId = Number(lotId);
    try {
      const { data } = await apiFetch(`/api/lots/${lotId}/slots`);
      const lot = data.lot;
      const slots = data.slots || [];
      state.currentSlots = slots;

      const floors = [...new Set(slots.map(s => s.floor || "Tầng G"))];
      if (!preferredFloor || !floors.includes(preferredFloor)) {
        state.selectedFloor = floors[0] || "Tầng G";
      } else {
        state.selectedFloor = preferredFloor;
      }

      document.getElementById("map-lot-info").innerHTML =
        `<strong>${esc(lot.name)}</strong> • ${esc(lot.ward)} • Giá: <strong>${fmtMoney(lot.hourly_rate)}/giờ</strong>`;

      document.getElementById("map-floor-tabs").innerHTML = floors.map(f =>
        `<button class="floor-tab-btn ${f === state.selectedFloor ? "active" : ""}" data-floor="${esc(f)}">${esc(f)}</button>`
      ).join("");

      renderFloorGrid();
    } catch (e) { toast(e.message, "error"); }
  }

  function renderFloorGrid() {
    const slots = state.currentSlots.filter(s => (s.floor || "Tầng G") === state.selectedFloor);
    const labelMap = { available: "Trống", reserved: "Đã đặt", occupied: "Đang đỗ", maintenance: "Bảo trì" };
    document.getElementById("admin-slot-grid").innerHTML = slots.map(s => `
      <div class="slot-tile ${esc(s.status)}" data-slot-id="${s.id}">
        <div class="slot-code">${esc(s.slot_code)}</div>
        <div class="slot-state">${labelMap[s.status] || esc(s.status)}</div>
        ${s.current_vehicle ? `<div class="slot-plate">${esc(s.current_vehicle)}</div>` : ""}
      </div>
    `).join("");
  }

  function openSlotActionModal(slotId) {
    const s = state.currentSlots.find(x => x.id === Number(slotId));
    if (!s) return;
    const relatedBooking = state.bookings.find(
      b => Number(b.slot_id) === Number(s.id) && (b.checkin_status === "booked" || b.checkin_status === "checked_in")
    );

    document.getElementById("slot-modal-title").textContent = `Điều phối ô đỗ ${s.slot_code} (${s.floor})`;
    const body = document.getElementById("slot-modal-body");
    const foot = document.getElementById("slot-modal-footer");

    if (relatedBooking) {
      body.innerHTML = `
        <p style="margin-bottom:10px;">Ô đang gắn với đơn <strong><code>${esc(relatedBooking.booking_code)}</code></strong>:</p>
        <div class="overtime-summary">
          <div><span>Khách hàng:</span><strong>${esc(relatedBooking.customer_name)}</strong></div>
          <div><span>Biển số xe:</span><strong>${esc(relatedBooking.license_plate)}</strong></div>
          <div><span>Trạng thái:</span><strong>${esc(relatedBooking.checkin_status)}</strong></div>
          <div><span>Khung giờ:</span><strong>${esc(relatedBooking.start_time)} → ${esc(relatedBooking.end_time)}</strong></div>
        </div>`;
      foot.innerHTML = `
        <button class="btn btn-outline" data-close="modal-slot-action">Đóng</button>
        ${relatedBooking.checkin_status === "booked"
          ? `<button class="btn btn-primary" id="slot-btn-in">✓ Check-in Vào bãi</button>` : ""}
        <button class="btn btn-success" id="slot-btn-out">↗ Check-out Ra bãi</button>`;
      const btnIn = document.getElementById("slot-btn-in");
      if (btnIn) btnIn.onclick = () => { closeModal("modal-slot-action"); doCheckin(relatedBooking.booking_code); };
      document.getElementById("slot-btn-out").onclick = () => { closeModal("modal-slot-action"); doCheckout(relatedBooking.booking_code); };
    } else if (s.status === "maintenance") {
      body.innerHTML = `<p>Ô <strong>${esc(s.slot_code)}</strong> hiện đang ở trạng thái <strong>Khóa bảo trì</strong>. Bạn có muốn mở lại ô đỗ này để khách có thể đặt chỗ?</p>`;
      foot.innerHTML = `
        <button class="btn btn-outline" data-close="modal-slot-action">Đóng</button>
        <button class="btn btn-success" id="slot-btn-avail">✓ Mở lại ô Trống</button>`;
      document.getElementById("slot-btn-avail").onclick = () => updateSlotStatus(s.id, "available");
    } else {
      body.innerHTML = `<p>Ô <strong>${esc(s.slot_code)}</strong> hiện đang <strong>Trống</strong>. Trong chế độ Quản trị, bạn có thể tạm khóa ô này để bảo trì hoặc vệ sinh kỹ thuật.</p>`;
      foot.innerHTML = `
        <button class="btn btn-outline" data-close="modal-slot-action">Đóng</button>
        <button class="btn btn-warning" id="slot-btn-maint">🔧 Khóa Bảo trì ô này</button>`;
      document.getElementById("slot-btn-maint").onclick = () => updateSlotStatus(s.id, "maintenance");
    }
    openModal("modal-slot-action");
  }

  async function updateSlotStatus(slotId, status) {
    try {
      const { data } = await apiFetch(`/api/admin/slots/${slotId}/status`, {
        method: "POST",
        body: JSON.stringify({ status })
      });
      closeModal("modal-slot-action");
      if (data.success) {
        toast(data.message || "Đã cập nhật trạng thái ô đỗ!", "success");
        await refreshAllData();
      } else {
        toast(data.message || "Không thể cập nhật trạng thái ô đỗ!", "error");
      }
    } catch (e) { toast(e.message, "error"); }
  }

  // --- MODULE 4: 110 LOTS & PRICING ---
  function renderLotsTable() {
    const kw = (document.getElementById("lots-search-input").value || "").trim().toLowerCase();
    const ward = document.getElementById("lots-ward-filter").value;
    const sortBy = document.getElementById("lots-sort-select").value;

    let list = state.lots.filter(l => {
      if (ward !== "all" && l.ward !== ward) return false;
      if (!kw) return true;
      return `${l.name} ${l.address} ${l.ward}`.toLowerCase().includes(kw);
    });

    list.sort((a, b) => {
      if (sortBy === "rate_desc") return (b.hourly_rate || 0) - (a.hourly_rate || 0);
      if (sortBy === "name_asc") return (a.name || "").localeCompare(b.name || "", "vi");
      const aAv = Number(a.available_count ?? a.available_slots) || 0;
      const bAv = Number(b.available_count ?? b.available_slots) || 0;
      const pa = ((a.total_slots - aAv) / (a.total_slots || 1));
      const pb = ((b.total_slots - bAv) / (b.total_slots || 1));
      return pb - pa;
    });

    document.getElementById("lots-count-label").textContent = `${list.length} / ${state.lots.length} bãi đỗ`;
    document.getElementById("lots-tbody").innerHTML = list.map(l => {
      const av = Number(l.available_count ?? l.available_slots) || 0;
      const used = Math.max(0, (l.total_slots || 0) - av);
      const pct = Math.round((used / (l.total_slots || 1)) * 100);
      return `
        <tr>
          <td><strong>#${l.id}</strong></td>
          <td>
            <div><strong>${esc(l.name)}</strong></div>
            <div class="muted-text">${esc(l.address)}</div>
          </td>
          <td>${esc(l.ward)}</td>
          <td><strong>${av}/${l.total_slots}</strong> trống (${pct}% đầy)</td>
          <td><strong>${fmtMoney(l.hourly_rate)}</strong></td>
          <td class="text-right">
            <div class="action-btns">
              <button class="btn btn-outline btn-sm" data-view-map="${l.id}">Sơ đồ 2D</button>
              <button class="btn btn-primary btn-sm" data-edit-rate="${l.id}">Đổi giá</button>
            </div>
          </td>
        </tr>`;
    }).join("");
  }

  function openEditRateModal(lotId) {
    const l = state.lots.find(x => x.id === Number(lotId));
    if (!l) return;
    document.getElementById("rate-lot-id").value = l.id;
    document.getElementById("rate-lot-name").textContent = `Bãi đỗ: ${l.name} (${l.ward})`;
    document.getElementById("rate-value-input").value = l.hourly_rate || 25000;
    openModal("modal-edit-rate");
  }

  async function handleSaveRate(e) {
    e.preventDefault();
    const id = document.getElementById("rate-lot-id").value;
    const rate = Number(document.getElementById("rate-value-input").value);
    try {
      const { data } = await apiFetch(`/api/admin/lots/${id}/rate`, {
        method: "POST",
        body: JSON.stringify({ hourly_rate: rate })
      });
      if (data.success) {
        closeModal("modal-edit-rate");
        toast(data.message || "Đã cập nhật đơn giá bãi đỗ!", "success");
        await refreshAllData();
      } else {
        toast(data.message || "Không thể cập nhật giá!", "error");
      }
    } catch (err) { toast(err.message, "error"); }
  }

  // --- MODULE 5: AUDIT & SECURITY LOGS ---
  async function loadFilteredLogs() {
    const action = document.getElementById("logs-action-filter").value;
    const q = document.getElementById("logs-search-input").value.trim();
    const qs = new URLSearchParams({ limit: "200" });
    if (action && action !== "all") qs.set("action", action);
    if (q) qs.set("q", q);
    try {
      const { data } = await apiFetch(`/api/admin/logs?${qs.toString()}`);
      state.logs = data.logs || [];
      renderLogsTable();
    } catch (e) { toast(e.message, "error"); }
  }

  function renderLogsTable() {
    const tbody = document.getElementById("logs-tbody");
    if (!state.logs.length) {
      tbody.innerHTML = `<tr><td colspan="4" class="empty-cell">Không có sự kiện nào khớp bộ lọc.</td></tr>`;
      return;
    }
    tbody.innerHTML = state.logs.map(l => {
      const isSec = (l.action || "").includes("SECURITY") || (l.action || "").includes("FAILED");
      return `
        <tr>
          <td style="white-space:nowrap;">${esc(l.created_at || "")}</td>
          <td><span class="status-badge ${isSec ? "st-sec" : "st-info"}">${esc(l.action)}</span></td>
          <td>${esc(l.lot_name || "Hệ thống")}</td>
          <td>${esc(l.description)}</td>
        </tr>`;
    }).join("");
  }

  async function doResetDemo() {
    if (!confirm("Xác nhận khôi phục toàn bộ dữ liệu demo ban đầu (110 bãi, 6.312 chỗ)?")) return;
    try {
      const { data } = await apiFetch("/api/admin/reset", { method: "POST" });
      if (data.success) {
        toast(data.message || "Đã khôi phục dữ liệu demo!", "success");
        await refreshAllData();
      }
    } catch (e) { toast(e.message, "error"); }
  }

  // --- Modals ---
  function openModal(id) { document.getElementById(id).classList.remove("hidden"); }
  function closeModal(id) { document.getElementById(id).classList.add("hidden"); }

  // --- Event Binding ---
  function bindEvents() {
    document.getElementById("admin-login-form").addEventListener("submit", handleLoginSubmit);
    document.getElementById("btn-admin-logout").addEventListener("click", handleLogout);
    document.getElementById("btn-manual-refresh").addEventListener("click", () => {
      refreshAllData().then(() => toast("Đã đồng bộ dữ liệu mới nhất.", "info"));
    });
    document.getElementById("toggle-autorefresh").addEventListener("change", e => {
      if (e.target.checked) startAutoRefresh();
      else stopAutoRefresh();
    });

    document.querySelectorAll(".side-link").forEach(btn => {
      btn.addEventListener("click", () => switchSection(btn.dataset.section));
    });
    document.querySelectorAll("[data-jump]").forEach(btn => {
      btn.addEventListener("click", () => switchSection(btn.dataset.jump));
    });
    document.getElementById("btn-overview-goto-bookings").addEventListener("click", () => switchSection("bookings"));
    document.getElementById("btn-overview-expire").addEventListener("click", doExpireOverdue);

    // Executive Overview INSTANT filters (<5ms, zero network round-trip)
    document.getElementById("overview-period-pills").addEventListener("click", e => {
      const btn = e.target.closest(".period-pill");
      if (!btn) return;
      state.overviewDays = Number(btn.dataset.days);
      state.dateFrom = "";
      state.dateTo = "";
      state.drillDate = null;
      document.querySelectorAll(".period-pill").forEach(b => b.classList.toggle("active", b === btn));
      renderOverview();
    });
    const onDateRangeChange = () => {
      const f = document.getElementById("overview-date-from").value;
      const t = document.getElementById("overview-date-to").value;
      if (!f || !t) return;
      state.dateFrom = f;
      state.dateTo = t;
      state.drillDate = null;
      document.querySelectorAll(".period-pill").forEach(b => b.classList.remove("active"));
      renderOverview();
    };
    document.getElementById("overview-date-from").addEventListener("change", onDateRangeChange);
    document.getElementById("overview-date-to").addEventListener("change", onDateRangeChange);

    document.getElementById("overview-ward-filter").addEventListener("change", e => {
      state.overviewWard = e.target.value || "all";
      renderOverview();
    });
    document.getElementById("chart-granularity-pills").addEventListener("click", e => {
      const btn = e.target.closest(".gran-pill");
      if (!btn) return;
      state.granularity = btn.dataset.gran;
      document.querySelectorAll(".gran-pill").forEach(b => b.classList.toggle("active", b === btn));
      renderOverview();
    });
    document.getElementById("btn-drill-back").addEventListener("click", () => {
      state.drillDate = null;
      renderOverview();
    });
    document.getElementById("rev-chart-legend").addEventListener("click", e => {
      const btn = e.target.closest(".legend-toggle");
      if (!btn) return;
      const key = btn.dataset.series;
      state.seriesVisible[key] = !state.seriesVisible[key];
      btn.classList.toggle("active", state.seriesVisible[key]);
      renderOverview();
    });
    document.getElementById("overview-hotspots").addEventListener("click", e => {
      const btn = e.target.closest("[data-hotspot-map]");
      if (!btn) return;
      state.selectedLotId = Number(btn.dataset.hotspotMap);
      state.selectedFloor = null;
      switchSection("floor-map");
    });

    // Barrier quick actions
    document.getElementById("btn-quick-checkin").addEventListener("click", () => {
      doCheckin(document.getElementById("barrier-code-input").value);
    });
    document.getElementById("btn-quick-checkout").addEventListener("click", () => {
      doCheckout(document.getElementById("barrier-code-input").value);
    });
    document.getElementById("btn-expire-overdue").addEventListener("click", doExpireOverdue);
    document.getElementById("btn-export-csv").addEventListener("click", exportBookingsCSV);

    document.getElementById("booking-search-input").addEventListener("input", renderBookingsTable);
    document.getElementById("booking-status-filter").addEventListener("change", renderBookingsTable);

    // Bookings table delegation
    document.getElementById("bookings-tbody").addEventListener("click", e => {
      const btn = e.target.closest("button");
      if (!btn) return;
      if (btn.dataset.togglePhone) {
        const id = btn.dataset.togglePhone;
        state.revealedPhones[id] = !state.revealedPhones[id];
        renderBookingsTable();
      } else if (btn.dataset.checkin) {
        doCheckin(btn.dataset.checkin);
      } else if (btn.dataset.checkout) {
        doCheckout(btn.dataset.checkout);
      } else if (btn.dataset.editBooking) {
        openEditBookingModal(btn.dataset.editBooking);
      } else if (btn.dataset.cancelBooking) {
        doCancelBooking(btn.dataset.cancelBooking);
      }
    });

    // Floor map
    document.getElementById("map-lot-search").addEventListener("input", filterMapLotDropdown);
    document.getElementById("map-lot-select").addEventListener("change", e => {
      loadFloorMapSlots(Number(e.target.value), null);
    });
    document.getElementById("map-floor-tabs").addEventListener("click", e => {
      const btn = e.target.closest(".floor-tab-btn");
      if (!btn) return;
      state.selectedFloor = btn.dataset.floor;
      document.querySelectorAll(".floor-tab-btn").forEach(b => b.classList.toggle("active", b === btn));
      renderFloorGrid();
    });
    document.getElementById("admin-slot-grid").addEventListener("click", e => {
      const tile = e.target.closest(".slot-tile");
      if (tile) openSlotActionModal(tile.dataset.slotId);
    });

    // Lots & pricing
    document.getElementById("lots-search-input").addEventListener("input", renderLotsTable);
    document.getElementById("lots-ward-filter").addEventListener("change", renderLotsTable);
    document.getElementById("lots-sort-select").addEventListener("change", renderLotsTable);
    document.getElementById("lots-tbody").addEventListener("click", e => {
      const btn = e.target.closest("button");
      if (!btn) return;
      if (btn.dataset.viewMap) {
        state.selectedLotId = Number(btn.dataset.viewMap);
        state.selectedFloor = null;
        switchSection("floor-map");
      } else if (btn.dataset.editRate) {
        openEditRateModal(btn.dataset.editRate);
      }
    });

    // Logs & reset
    document.getElementById("logs-action-filter").addEventListener("change", loadFilteredLogs);
    let logSearchTimer = null;
    document.getElementById("logs-search-input").addEventListener("input", () => {
      clearTimeout(logSearchTimer);
      logSearchTimer = setTimeout(loadFilteredLogs, 280);
    });
    document.getElementById("btn-reset-demo").addEventListener("click", doResetDemo);

    // Forms & Modals
    document.getElementById("btn-confirm-overtime").addEventListener("click", () => {
      if (state.pendingOvertimeCode) doCheckout(state.pendingOvertimeCode, true);
    });
    document.getElementById("form-edit-booking").addEventListener("submit", handleSaveBookingEdit);
    document.getElementById("form-edit-rate").addEventListener("submit", handleSaveRate);

    document.addEventListener("click", e => {
      const closer = e.target.closest("[data-close]");
      if (closer) closeModal(closer.dataset.close);
    });
  }

  // --- Boot ---
  document.addEventListener("DOMContentLoaded", () => {
    bootstrapOwnerKeyFromUrl();
    bindEvents();
    verifyAccessAndBoot();
  });
})();
