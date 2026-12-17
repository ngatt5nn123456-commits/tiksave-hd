const state = {
  selectedCategoryId: "",
  categories: [],
  products: [],
  kols: [],
  currentDetail: null,
};

const fmtVND = (n) =>
  new Intl.NumberFormat("vi-VN").format(Math.round(Number(n || 0))) + "₫";

const fmtCompactVND = (n) => {
  const val = Number(n || 0);
  if (val >= 1e9) return (val / 1e9).toFixed(2) + " tỷ ₫";
  if (val >= 1e6) return (val / 1e6).toFixed(1) + " tr ₫";
  return fmtVND(val);
};

const fmtNum = (n) => new Intl.NumberFormat("vi-VN").format(Math.round(Number(n || 0)));

const fmtCompactNum = (n) => {
  const val = Number(n || 0);
  if (val >= 1e6) return (val / 1e6).toFixed(2) + "M";
  if (val >= 1e3) return (val / 1e3).toFixed(1) + "K";
  return String(val);
};

const esc = (str) =>
  String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");

function isDemoProduct(itemId) {
  return Number(itemId) < 1000000;
}

function buildShopeeAffUrl(productUrl, itemId) {
  const affId = (localStorage.getItem("shopee_affiliate_id") || "").trim();
  const subId = (localStorage.getItem("shopee_sub_id") || "").trim();
  if (!affId || !productUrl) return "";
  if (itemId && isDemoProduct(itemId)) return "__DEMO__";
  const cleanUrl = productUrl.split("?")[0];
  const m =
    cleanUrl.match(/shopee\.vn\/product\/(\d+)\/(\d+)/i) ||
    cleanUrl.match(/-i\.(\d+)\.(\d+)/i);
  if (m) {
    let out = `https://shopee.vn/universal-link/product/${m[1]}/${m[2]}?mmp_pid=an_${encodeURIComponent(affId)}&utm_source=an_${encodeURIComponent(affId)}&utm_medium=affiliates`;
    if (subId) out += `&utm_content=${encodeURIComponent(subId)}`;
    return out;
  }
  let out = `https://s.shopee.vn/an_redir?origin_link=${encodeURIComponent(cleanUrl)}&affiliate_id=${encodeURIComponent(affId)}`;
  if (subId) out += `&sub_id=${encodeURIComponent(subId)}`;
  return out;
}

function showToast(msg) {
  const box = document.getElementById("toastContainer");
  const el = document.createElement("div");
  el.className = "toast";
  el.textContent = msg;
  box.appendChild(el);
  setTimeout(() => el.remove(), 3000);
}

async function apiGet(url) {
  const res = await fetch(url);
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || "Lỗi kết nối máy chủ");
  return data;
}

async function apiPost(url, body) {
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || "Lỗi xử lý yêu cầu");
  return data;
}

function renderSparklineSVG(values, color = "#ee4d2d") {
  if (!values || values.length < 2) {
    return `<span style="font-size:11px;color:#9ca3af">Mới theo dõi</span>`;
  }
  const w = 104;
  const h = 30;
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = Math.max(1, max - min);
  const pts = values
    .map((v, i) => {
      const x = (i / (values.length - 1)) * (w - 4) + 2;
      const y = h - 4 - ((v - min) / span) * (h - 8);
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");
  return `<svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}">
    <polyline fill="none" stroke="${color}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" points="${pts}" />
  </svg>`;
}

function renderBarTrendSVG(series, valueKey = "revenue", secondKey = "sold") {
  if (!series || !series.length) return "<p class='section-hint'>Chưa có dữ liệu lịch sử.</p>";
  const w = 740;
  const h = 210;
  const padL = 56;
  const padR = 16;
  const padT = 18;
  const padB = 32;
  const plotW = w - padL - padR;
  const plotH = h - padT - padB;
  const maxVal = Math.max(1, ...series.map((d) => Number(d[valueKey] || 0)));
  const barW = Math.max(6, plotW / series.length - 5);

  let bars = "";
  let labels = "";
  series.forEach((d, idx) => {
    const val = Number(d[valueKey] || 0);
    const bh = (val / maxVal) * plotH;
    const x = padL + idx * (plotW / series.length) + 2;
    const y = padT + plotH - bh;
    const dateLabel = (d.date || "").slice(5); // MM-DD
    const secInfo = secondKey && d[secondKey] !== undefined ? ` | Bán: ${fmtNum(d[secondKey])}` : "";
    bars += `<rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${barW.toFixed(1)}" height="${Math.max(2, bh).toFixed(1)}" rx="3" fill="#ee4d2d" opacity="0.86">
      <title>${d.date}: ${fmtVND(val)}${secInfo}</title>
    </rect>`;
    if (idx % 4 === 0 || idx === series.length - 1) {
      labels += `<text x="${(x + barW / 2).toFixed(1)}" y="${h - 10}" font-size="10" fill="#6b7280" text-anchor="middle">${dateLabel}</text>`;
    }
  });

  const gridLines = [0, 0.5, 1]
    .map((ratio) => {
      const y = padT + plotH * (1 - ratio);
      const labelVal = fmtCompactVND(maxVal * ratio).replace(" ₫", "");
      return `<line x1="${padL}" y1="${y}" x2="${w - padR}" y2="${y}" stroke="#e5e7eb" stroke-dasharray="3,3"/>
              <text x="${padL - 6}" y="${y + 4}" font-size="10" fill="#6b7280" text-anchor="end">${labelVal}</text>`;
    })
    .join("");

  return `<svg viewBox="0 0 ${w} ${h}" style="width:100%;height:auto;display:block">
    ${gridLines}
    ${bars}
    ${labels}
  </svg>`;
}

async function loadOverview() {
  const data = await apiGet("/api/shopee/overview");
  const k = data.kpis;
  state.categories = data.categories || [];

  document.getElementById("kpiRevenue").textContent = fmtCompactVND(k.total_revenue_30d);
  document.getElementById("kpiSold").textContent = fmtNum(k.total_sold_30d) + " SP";
  document.getElementById("kpiProducts").textContent = fmtNum(k.total_products);
  document.getElementById("kpiAvgComm").textContent = k.avg_commission + "%";
  document.getElementById("kpiKols").textContent = fmtNum(k.total_kols) + " KOL";
  document.getElementById("kpiPromos").textContent = fmtNum(k.total_promotions);
  document.getElementById("kpiViews").textContent = fmtCompactNum(k.total_kol_views);

  renderCategoryPills();
  populateCategorySelects();
  renderCategoriesTab(data.market_trend_30d || []);
}

function renderCategoryPills() {
  const bar = document.getElementById("categoryPills");
  const totalCount = state.categories.reduce((acc, c) => acc + Number(c.product_count || 0), 0);

  let html = `<button class="cat-pill ${state.selectedCategoryId === "" ? "active" : ""}" data-cat="">
    🔥 Tất cả ngành hàng <span class="count">${totalCount}</span>
  </button>`;

  state.categories.forEach((c) => {
    const active = String(state.selectedCategoryId) === String(c.id) ? "active" : "";
    html += `<button class="cat-pill ${active}" data-cat="${c.id}">
      ${esc(c.icon)} ${esc(c.name)} <span class="count">${c.product_count}</span>
    </button>`;
  });

  bar.innerHTML = html;
  bar.querySelectorAll(".cat-pill").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.selectedCategoryId = btn.dataset.cat;
      renderCategoryPills();
      loadProducts();
    });
  });
}

function populateCategorySelects() {
  const opts = state.categories
    .map((c) => `<option value="${c.id}">${esc(c.icon)} ${esc(c.name)}</option>`)
    .join("");
  document.getElementById("mpCategory").innerHTML = opts;
  document.getElementById("syncCategory").innerHTML = opts;
  const altCat = document.getElementById("altCategory");
  if (altCat) altCat.innerHTML = opts;
}

function renderCategoriesTab(marketTrend) {
  document.getElementById("marketTrendChart").innerHTML = renderBarTrendSVG(marketTrend, "revenue", "sold");

  const totalRev = Math.max(
    1,
    state.categories.reduce((acc, c) => acc + Number(c.revenue_30d || 0), 0)
  );
  const shareHtml = state.categories
    .map((c) => {
      const pct = ((Number(c.revenue_30d || 0) / totalRev) * 100).toFixed(1);
      return `<div class="cat-share-item">
        <div class="flex-between">
          <strong>${esc(c.icon)} ${esc(c.name)}</strong>
          <span class="text-orange" style="font-weight:800">${fmtCompactVND(c.revenue_30d)} (${pct}%)</span>
        </div>
        <div class="prod-meta" style="margin-top:4px">
          <span>${c.product_count} sản phẩm</span> •
          <span>Bán 30N: ${fmtNum(c.sold_30d)}</span> •
          <span>🎥 ${c.kol_count} KOL tham gia</span>
        </div>
        <div class="cat-bar-track"><div class="cat-bar-fill" style="width:${pct}%"></div></div>
      </div>`;
    })
    .join("");
  document.getElementById("categoryShareList").innerHTML = shareHtml;
}

async function loadProducts() {
  const qs = new URLSearchParams();
  if (state.selectedCategoryId) qs.set("category_id", state.selectedCategoryId);
  const search = document.getElementById("filterSearch").value.trim();
  const minP = document.getElementById("filterMinPrice").value.trim();
  const maxP = document.getElementById("filterMaxPrice").value.trim();
  const minK = document.getElementById("filterMinKols").value;
  const sortBy = document.getElementById("filterSortBy").value;
  const mallOnly = document.getElementById("filterMallOnly").checked;

  if (search) qs.set("search", search);
  if (minP) qs.set("min_price", minP);
  if (maxP) qs.set("max_price", maxP);
  if (minK) qs.set("min_kols", minK);
  if (sortBy) qs.set("sort_by", sortBy);
  if (mallOnly) qs.set("mall_only", "1");

  const data = await apiGet("/api/shopee/products?" + qs.toString());
  const serverItems = data.items || [];
  let cachedSynced = [];
  try {
    cachedSynced = JSON.parse(localStorage.getItem("shopee_synced_products") || "[]");
  } catch (_e) {}

  const hideDemo = document.getElementById("filterHideDemo")?.checked;

  const byId = new Map();
  serverItems.forEach((p) => byId.set(Number(p.item_id), p));
  cachedSynced.forEach((p) => {
    const id = Number(p.item_id);
    if (byId.has(id)) return;
    if (state.selectedCategoryId && String(p.category_id) !== String(state.selectedCategoryId)) return;
    if (search) {
      const hay = `${p.name} ${p.tags || ""} ${p.shop_name || ""}`.toLowerCase();
      if (!hay.includes(search.toLowerCase())) return;
    }
    if (minP && Number(p.price) < Number(minP)) return;
    if (maxP && Number(p.price) > Number(maxP)) return;
    if (minK && Number(p.kol_count || 0) < Number(minK)) return;
    if (mallOnly && !p.is_mall) return;
    byId.set(id, p);
  });

  let mergedList = Array.from(byId.values());
  const hasRealProducts = mergedList.some((p) => !isDemoProduct(p.item_id));
  if (hideDemo && hasRealProducts) {
    mergedList = mergedList.filter((p) => !isDemoProduct(p.item_id));
  }
  state.products = mergedList.sort((a, b) => Number(b[sortBy] || 0) - Number(a[sortBy] || 0));
  document.getElementById("productCountLabel").textContent = state.products.length;

  const tbody = document.getElementById("productTableBody");
  if (!state.products.length) {
    tbody.innerHTML = `<tr><td colspan="9" style="text-align:center;padding:32px;color:#6b7280">Không tìm thấy sản phẩm phù hợp bộ lọc.</td></tr>`;
    return;
  }

  tbody.innerHTML = state.products
    .map((p, idx) => {
      const rank = idx + 1;
      const rankCls = rank <= 3 ? `rank-${rank}` : "";
      const growthCls = p.growth_rate_7d >= 0 ? "growth-up" : "growth-down";
      const growthSign = p.growth_rate_7d >= 0 ? "+" : "";
      return `<tr data-itemid="${p.item_id}">
        <td><span class="rank-num ${rankCls}">${rank}</span></td>
        <td>
          <div class="prod-title">${esc(p.name)}</div>
          <div class="prod-meta">
            ${p.is_mall ? '<span class="mall-tag">Mall</span>' : ""}
            ${isDemoProduct(p.item_id) ? '<span class="comm-tag" style="background:#f3f4f6;color:#6b7280">Mẫu Demo</span>' : ""}
            <span>${esc(p.category_icon)} ${esc(p.category_name)}</span> •
            <span>🏪 ${esc(p.shop_name)}</span>
          </div>
          <div class="prod-link-row">
            <a href="${esc(p.product_url)}" target="_blank" rel="noopener" class="prod-url-link stop-prop">${esc(p.product_url)}</a>
            <button type="button" class="btn-copy-inline stop-prop" data-copy-url="${esc(p.product_url)}" title="Copy link gốc sản phẩm">📋</button>
            <button type="button" class="btn-aff-inline stop-prop" data-aff-url="${esc(p.product_url)}" data-item-id="${p.item_id}" title="Tạo link Universal Affiliate mở thẳng App Shopee (Zalo)">🔗 Copy Aff (Zalo)</button>
          </div>
        </td>
        <td>
          <div style="font-weight:700">${fmtVND(p.price)}</div>
          <span class="comm-tag">HH ${p.commission_rate}%</span>
        </td>
        <td>
          <div style="font-weight:700">${fmtNum(p.sold_30d)}</div>
          <div style="font-size:11px;color:#6b7280">Tổng: ${fmtCompactNum(p.historical_sold)}</div>
        </td>
        <td>
          <div style="font-weight:800;color:#ee4d2d">${fmtCompactVND(p.revenue_30d)}</div>
          <div style="font-size:11px;color:#6b7280">7N: ${fmtCompactVND(p.revenue_7d)}</div>
        </td>
        <td>${renderSparklineSVG(p.sparkline_14d, p.growth_rate_7d >= 0 ? "#059669" : "#dc2626")}</td>
        <td><span class="growth-badge ${growthCls}">${growthSign}${p.growth_rate_7d}%</span></td>
        <td>
          ${
            p.kol_count > 0
              ? `<div class="kol-pill">🎥 ${p.kol_count} KOL</div>
                 <div style="font-size:11px;color:#6b7280;margin-top:2px">${fmtCompactNum(p.kol_views)} views</div>`
              : `<div class="kol-empty-badge">Chưa quét</div>
                 <div><button type="button" class="btn-add-kol-inline stop-prop" data-kol-url="${esc(p.product_url)}">+ Gắn KOL</button></div>`
          }
        </td>
        <td class="row-actions">
          <div style="display:flex;gap:6px">
            <a href="${esc(p.product_url)}" target="_blank" rel="noopener" class="btn btn-outline btn-sm stop-prop" title="Mở sản phẩm trên Shopee">Shopee ↗</a>
            <button class="btn btn-primary btn-sm">Chi tiết</button>
          </div>
        </td>
      </tr>`;
    })
    .join("");

  tbody.querySelectorAll(".btn-copy-inline").forEach((btn) => {
    btn.addEventListener("click", async (e) => {
      e.stopPropagation();
      const url = btn.dataset.copyUrl;
      if (!url) return;
      await navigator.clipboard.writeText(url);
      showToast("Đã copy link sản phẩm: " + url);
    });
  });

  tbody.querySelectorAll(".btn-aff-inline").forEach((btn) => {
    btn.addEventListener("click", async (e) => {
      e.stopPropagation();
      const rawUrl = btn.dataset.affUrl;
      const itemId = btn.dataset.itemId;
      if (!rawUrl) return;
      const affUrl = buildShopeeAffUrl(rawUrl, itemId);
      if (affUrl === "__DEMO__") {
        showToast("Đây là sản phẩm mẫu (Demo) không có trên Shopee thật!");
        return;
      }
      if (!affUrl) {
        await loadSettings();
        openModal("modalSettings");
        setTimeout(() => document.getElementById("setShopeeAffId")?.focus(), 100);
        showToast("Hãy nhập Shopee Affiliate ID của bạn để tạo link Aff gửi Zalo!");
        return;
      }
      await navigator.clipboard.writeText(affUrl);
      showToast("Đã copy link Universal Affiliate — gửi Zalo sẽ mở thẳng App Shopee!");
    });
  });

  tbody.querySelectorAll(".btn-add-kol-inline").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      const url = btn.dataset.kolUrl || "";
      document.getElementById("scanText").value = `Link sản phẩm Shopee: ${url}`;
      openModal("modalKolScanner");
    });
  });

  tbody.querySelectorAll("tr[data-itemid]").forEach((tr) => {
    tr.addEventListener("click", (e) => {
      if (e.target.closest(".stop-prop")) return;
      openProductDrawer(Number(tr.dataset.itemid));
    });
  });
}

function renderSimilarCards(items, isCrossShop = false) {
  const simGrid = document.getElementById("drawerSimilarGrid");
  if (!items || !items.length) {
    simGrid.innerHTML = `<p class="section-hint">Chưa tìm thấy shop khác bán sản phẩm tương tự. Hãy bấm "🔍 Tìm 5 Shop (Sàn Cam API)" nếu đã cấu hình Key.</p>`;
    return;
  }
  simGrid.innerHTML = items
    .map(
      (sp) => `<div class="sim-card">
        <div>
          <div class="sim-top">
            <span class="sim-score">⚡ ${sp.similarity_pct}% giống</span>
            <span style="font-size:11px;color:#6b7280">${isCrossShop ? `HH ${sp.commission_rate}%` : `🎥 ${sp.kol_count || 0} KOL`}</span>
          </div>
          <div class="sim-name">${esc(sp.name)}</div>
          <div style="font-size:12px;color:#374151;margin-bottom:4px">🏪 <strong>${esc(sp.shop_name || "Shopee Shop")}</strong></div>
          <div style="font-weight:800;color:#ee4d2d;margin-bottom:4px">
            ${fmtVND(sp.price)}
            <span style="font-size:11px;font-weight:600;color:#6b7280">(${sp.price_diff_pct >= 0 ? "+" : ""}${sp.price_diff_pct}%)</span>
          </div>
          <div style="font-size:12px;color:#374151;margin-bottom:6px">
            DT 30N: <strong>${fmtCompactVND(sp.revenue_30d)}</strong> • Bán: ${fmtNum(sp.sold_30d)}
          </div>
          <div class="sim-reasons">
            ${(sp.match_reasons || []).map((r) => `<span class="reason-chip">${esc(r)}</span>`).join("")}
          </div>
        </div>
        <div style="display:flex;gap:6px;margin-top:6px;flex-wrap:wrap">
          <button type="button" class="btn-aff-inline" style="flex:1;padding:6px 8px" data-aff-url="${esc(sp.product_url)}" data-item-id="${sp.item_id}">🔗 Copy Aff (Zalo)</button>
          <a href="${esc(sp.product_url)}" target="_blank" rel="noopener" class="btn btn-outline btn-sm">Link SP ↗</a>
        </div>
      </div>`
    )
    .join("");

  simGrid.querySelectorAll(".btn-aff-inline").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const affUrl = buildShopeeAffUrl(btn.dataset.affUrl, btn.dataset.itemId);
      if (!affUrl || affUrl === "__DEMO__") {
        showToast("Hãy nhập Shopee Affiliate ID trong Cấu Hình API trước nhé!");
        return;
      }
      await navigator.clipboard.writeText(affUrl);
      showToast("Đã copy link Universal Affiliate của shop này!");
    });
  });
}

async function fetch5DifferentShops(detail) {
  const storedKey = localStorage.getItem("addlivetag_api_key") || "";
  if (!storedKey) return false;
  const simGrid = document.getElementById("drawerSimilarGrid");
  simGrid.innerHTML = `<p class="section-hint">⏳ Đang tìm 5 shop khác nhau bán sản phẩm giống hệt trên Shopee...</p>`;
  try {
    const res = await apiPost("/api/shopee/addlivetag/similar-shops", {
      item_id: detail.item_id,
      shop_id: detail.shop_id,
      name: detail.name,
      price: detail.price,
      limit: 5,
      api_key: storedKey,
    });
    if (res.items && res.items.length) {
      renderSimilarCards(res.items, true);
      return true;
    }
  } catch (_e) {}
  return false;
}

async function openProductDrawer(itemId) {
  let detail = null;
  try {
    detail = await apiGet(`/api/shopee/products/${itemId}`);
  } catch (_err) {
    const localProd = state.products.find((p) => Number(p.item_id) === Number(itemId));
    if (!localProd) throw _err;
    detail = {
      ...localProd,
      shop_url: `https://shopee.vn/shop/${localProd.shop_id}`,
      snapshots_30d: [],
      kol_promotions: [],
      similar_products: [],
    };
  }
  state.currentDetail = detail;

  document.getElementById("drawerCategory").textContent = `${detail.category_icon} ${detail.category_name}`;
  document.getElementById("drawerTitle").textContent = detail.name;
  document.getElementById("drawerShopMeta").innerHTML = `
    ${detail.is_mall ? '<span class="mall-tag">Shopee Mall</span> ' : ""}
    <strong>${esc(detail.shop_name)}</strong> (${esc(detail.shop_location)}) • ⭐ ${detail.rating} (${fmtNum(detail.review_count)} đánh giá) • Mã SP: <code>${detail.item_id}</code>
  `;

  document.getElementById("drawerProductUrl").href = detail.product_url;
  const dAff = buildShopeeAffUrl(detail.product_url, detail.item_id);
  document.getElementById("drawerAffiliateUrl").href =
    dAff && dAff !== "__DEMO__" ? dAff : detail.affiliate_url || detail.product_url;

  document.getElementById("dPrice").textContent = fmtVND(detail.price);
  document.getElementById("dComm").textContent = `Hoa hồng Affiliate: ${detail.commission_rate}%`;
  document.getElementById("dRev30").textContent = fmtCompactVND(detail.revenue_30d);
  document.getElementById("dRev7").textContent = `7 ngày: ${fmtCompactVND(detail.revenue_7d)}`;
  document.getElementById("dSold30").textContent = fmtNum(detail.sold_30d) + " SP";
  document.getElementById("dHistSold").textContent = `Lũy kế toàn sàn: ${fmtNum(detail.historical_sold)}`;
  document.getElementById("dKolCount").textContent = `${detail.kol_count} KOL`;
  const gSign = detail.growth_rate_7d >= 0 ? "+" : "";
  document.getElementById("dGrowth").textContent = `Tăng trưởng 7N: ${gSign}${detail.growth_rate_7d}%`;

  document.getElementById("drawerChart").innerHTML = renderBarTrendSVG(
    detail.snapshots_30d,
    "daily_revenue",
    "daily_sold"
  );

  // KOL promotions list
  document.getElementById("drawerKolBadgeCount").textContent = detail.kol_count;
  const kolBox = document.getElementById("drawerKolList");
  if (!detail.kol_promotions.length) {
    kolBox.innerHTML = `<p class="section-hint">Chưa ghi nhận bài đăng KOL nào gắn link sản phẩm này. Bấm "+ Gắn thêm bài KOL" để quét link mới.</p>`;
  } else {
    kolBox.innerHTML = detail.kol_promotions
      .map(
        (kp) => `<div class="kol-promo-card">
          <div class="kol-left">
            <div class="kol-avatar" style="background:${esc(kp.avatar_color)}">${esc(kp.kol_name.charAt(0))}</div>
            <div>
              <div style="font-weight:700">
                ${esc(kp.kol_name)} <span style="color:#6b7280;font-weight:500">${esc(kp.handle)}</span>
                <span class="platform-tag">${esc(kp.platform)}</span>
              </div>
              <div style="font-size:13px;margin:2px 0">${esc(kp.content_title)}</div>
              <div style="font-size:11px;color:#6b7280">
                Ngày đăng: ${esc(kp.published_at)} • 👁️ ${fmtCompactNum(kp.views)} views • 🖱️ ~${fmtNum(kp.estimated_clicks)} clicks link Shopee
              </div>
            </div>
          </div>
          <a href="${esc(kp.content_url)}" target="_blank" rel="noopener" class="btn btn-outline btn-sm">Xem bài đăng ↗</a>
        </div>`
      )
      .join("");
  }

  // Similar products grid (auto-fetch 5 different shops via AddLiveTag if key is saved)
  renderSimilarCards(detail.similar_products || [], false);
  if (localStorage.getItem("addlivetag_api_key")) {
    fetch5DifferentShops(detail);
  }

  document.getElementById("drawerBackdrop").classList.remove("hidden");
  document.getElementById("productDrawer").classList.remove("hidden");
}

function closeDrawer() {
  document.getElementById("drawerBackdrop").classList.add("hidden");
  document.getElementById("productDrawer").classList.add("hidden");
}

async function loadKols() {
  const data = await apiGet("/api/shopee/kols");
  state.kols = data.items || [];

  const opts = state.kols
    .map((k) => `<option value="${k.id}">${esc(k.name)} (${esc(k.handle)} - ${esc(k.platform)})</option>`)
    .join("");
  document.getElementById("scanKolSelect").innerHTML = opts;
  document.getElementById("ytKolSelect").innerHTML = opts;

  const tbody = document.getElementById("kolTableBody");
  tbody.innerHTML = state.kols
    .map(
      (k, i) => `<tr>
        <td><span class="rank-num ${i < 3 ? "rank-" + (i + 1) : ""}">${i + 1}</span></td>
        <td>
          <div style="display:flex;align-items:center;gap:10px">
            <div class="kol-avatar" style="background:${esc(k.avatar_color)}">${esc(k.name.charAt(0))}</div>
            <div>
              <div style="font-weight:700">${esc(k.name)}</div>
              <div style="font-size:12px;color:#6b7280">${esc(k.handle)}</div>
            </div>
          </div>
        </td>
        <td><span class="platform-tag">${esc(k.platform)}</span></td>
        <td><strong>${fmtCompactNum(k.followers)}</strong></td>
        <td>${esc(k.category_focus)}</td>
        <td><span class="kol-pill">${k.product_count} sản phẩm</span></td>
        <td><strong>${fmtCompactNum(k.total_views)}</strong></td>
        <td>${fmtNum(k.total_clicks)}</td>
        <td>
          ${k.channel_url ? `<a href="${esc(k.channel_url)}" target="_blank" rel="noopener" class="btn btn-outline btn-sm">Mở kênh ↗</a>` : "--"}
        </td>
      </tr>`
    )
    .join("");
}

async function loadSettings() {
  const s = await apiGet("/api/shopee/settings");
  document.getElementById("setShopeeAppId").value = s.shopee_app_id || "";
  document.getElementById("setShopeeSecret").value = s.shopee_app_secret || "";
  document.getElementById("setYoutubeKey").value = s.youtube_api_key || "";
  document.getElementById("setGeminiKey").value = s.gemini_api_key || "";
  const altKeyEl = document.getElementById("setAddlivetagKey");
  if (altKeyEl) {
    const localKey = localStorage.getItem("addlivetag_api_key") || "";
    altKeyEl.value = s.addlivetag_api_key || localKey;
  }
  const affIdEl = document.getElementById("setShopeeAffId");
  if (affIdEl) {
    affIdEl.value = s.shopee_affiliate_id || localStorage.getItem("shopee_affiliate_id") || "";
  }
  const subIdEl = document.getElementById("setShopeeSubId");
  if (subIdEl) {
    subIdEl.value = s.shopee_sub_id || localStorage.getItem("shopee_sub_id") || "";
  }
}

function openModal(id) {
  document.getElementById(id).classList.remove("hidden");
}

function closeModal(id) {
  document.getElementById(id).classList.add("hidden");
}

function showResultBox(boxId, message, isError = false) {
  const box = document.getElementById(boxId);
  box.textContent = message;
  box.classList.toggle("error", isError);
  box.classList.remove("hidden");
}

function bindEvents() {
  // Top navigation tabs
  document.querySelectorAll(".nav-tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".nav-tab").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
      btn.classList.add("active");
      document.getElementById("tab-" + btn.dataset.tab).classList.add("active");
    });
  });

  // Subtabs inside modals
  document.querySelectorAll(".modal-card").forEach((modal) => {
    modal.querySelectorAll(".sub-tab").forEach((st) => {
      st.addEventListener("click", () => {
        modal.querySelectorAll(".sub-tab").forEach((b) => b.classList.remove("active"));
        modal.querySelectorAll(".subtab-content").forEach((c) => c.classList.remove("active"));
        st.classList.add("active");
        const map = {
          "scan-post": "formScanPost",
          "import-csv": "formImportKolCsv",
          "scan-yt": "formScanYoutube",
          "new-kol": "formNewKol",
          "manual-prod": "formManualProduct",
          "api-sync": "formShopeeSync",
          "addlivetag-sync": "formAddlivetagSync",
        };
        document.getElementById(map[st.dataset.subtab]).classList.add("active");
      });
    });
  });

  // Close modal buttons
  document.querySelectorAll("[data-close]").forEach((btn) => {
    btn.addEventListener("click", () => closeModal(btn.dataset.close));
  });

  // Filters
  let debounceTimer;
  const triggerFilter = () => {
    clearTimeout(debounceTimer);
    debounceTimer = setTimeout(loadProducts, 200);
  };
  ["filterSearch", "filterMinPrice", "filterMaxPrice"].forEach((id) =>
    document.getElementById(id).addEventListener("input", triggerFilter)
  );
  ["filterMinKols", "filterSortBy", "filterMallOnly", "filterHideDemo"].forEach((id) =>
    document.getElementById(id)?.addEventListener("change", loadProducts)
  );

  document.getElementById("btnResetFilters").addEventListener("click", () => {
    state.selectedCategoryId = "";
    document.getElementById("filterSearch").value = "";
    document.getElementById("filterMinPrice").value = "";
    document.getElementById("filterMaxPrice").value = "";
    document.getElementById("filterMinKols").value = "";
    document.getElementById("filterSortBy").value = "revenue_30d";
    document.getElementById("filterMallOnly").checked = false;
    renderCategoryPills();
    loadProducts();
  });

  // Drawer controls
  document.getElementById("btnCloseDrawer").addEventListener("click", closeDrawer);
  document.getElementById("drawerBackdrop").addEventListener("click", closeDrawer);
  document.getElementById("btnCopyProductLink").addEventListener("click", async () => {
    if (!state.currentDetail) return;
    await navigator.clipboard.writeText(state.currentDetail.product_url);
    showToast("Đã copy link sản phẩm Shopee!");
  });

  document.getElementById("btnFind5Shops")?.addEventListener("click", async () => {
    if (!state.currentDetail) return;
    const ok = await fetch5DifferentShops(state.currentDetail);
    if (!ok) {
      showToast("Hãy nhập AddLiveTag API Key trong ⚙️ Cấu Hình API để tìm 5 shop!");
    }
  });

  document.getElementById("btnScanForThisProduct").addEventListener("click", () => {
    if (state.currentDetail) {
      document.getElementById("scanText").value =
        `Link mua chính hãng trên Shopee: ${state.currentDetail.product_url}`;
    }
    openModal("modalKolScanner");
  });

  // Topbar action buttons
  document.getElementById("btnOpenKolScanner").addEventListener("click", () => openModal("modalKolScanner"));
  document.getElementById("btnAddKolDirect").addEventListener("click", () => {
    openModal("modalKolScanner");
    document.querySelector('[data-subtab="new-kol"]').click();
  });
  document.getElementById("btnOpenAddProduct").addEventListener("click", () => openModal("modalAddProduct"));
  document.getElementById("btnOpenSettings").addEventListener("click", async () => {
    await loadSettings();
    openModal("modalSettings");
  });

  document.getElementById("btnExportExcel").addEventListener("click", () => {
    const qs = new URLSearchParams();
    if (state.selectedCategoryId) qs.set("category_id", state.selectedCategoryId);
    const s = document.getElementById("filterSearch").value.trim();
    if (s) qs.set("search", s);
    window.location.href = "/api/shopee/export/excel?" + qs.toString();
    showToast("Đang tải báo cáo Excel (.xlsx)...");
  });

  // Form: Scan KOL Post Text
  document.getElementById("formScanPost").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const res = await apiPost("/api/shopee/kols/scan-text", {
        kol_id: Number(document.getElementById("scanKolSelect").value),
        platform: document.getElementById("scanPlatform")?.value || "",
        content_title: document.getElementById("scanTitle").value,
        content_url: document.getElementById("scanContentUrl").value,
        views: Number(document.getElementById("scanViews").value || 0),
        description_text: document.getElementById("scanText").value,
      });
      showResultBox(
        "kolScanResultBox",
        `Đã phát hiện ${res.total_links_found} link Shopee, khớp thành công ${res.matched_count} sản phẩm vào hồ sơ KOL!`
      );
      await Promise.all([loadOverview(), loadProducts(), loadKols()]);
      if (state.currentDetail) openProductDrawer(state.currentDetail.item_id);
    } catch (err) {
      showResultBox("kolScanResultBox", err.message, true);
    }
  });

  // CSV file loader + Form: Bulk KOL CSV Import
  const csvFileEl = document.getElementById("kolCsvFile");
  if (csvFileEl) {
    csvFileEl.addEventListener("change", async (e) => {
      const file = e.target.files?.[0];
      if (!file) return;
      document.getElementById("kolCsvText").value = await file.text();
    });
  }
  const csvForm = document.getElementById("formImportKolCsv");
  if (csvForm) {
    csvForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        const res = await apiPost("/api/shopee/kols/import-csv", {
          csv_text: document.getElementById("kolCsvText").value,
        });
        showResultBox(
          "kolScanResultBox",
          `Đã nhập ${res.imported_kols} KOL đa nền tảng, khớp thành công ${res.matched_promos} lượt quảng bá!`
        );
        await Promise.all([loadOverview(), loadProducts(), loadKols()]);
      } catch (err) {
        showResultBox("kolScanResultBox", err.message, true);
      }
    });
  }

  // Form: Scan YouTube Channel
  document.getElementById("formScanYoutube").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const res = await apiPost("/api/shopee/kols/scan-youtube", {
        kol_id: Number(document.getElementById("ytKolSelect").value),
        youtube_channel_id: document.getElementById("ytChannelId").value,
        max_videos: Number(document.getElementById("ytMaxVideos").value || 10),
      });
      showResultBox(
        "kolScanResultBox",
        `Đã quét ${res.videos_scanned} video YouTube, tự động gắn ${res.matched_count} lượt quảng bá sản phẩm Shopee!`
      );
      await Promise.all([loadOverview(), loadProducts(), loadKols()]);
    } catch (err) {
      showResultBox("kolScanResultBox", err.message, true);
    }
  });

  // Form: New KOL
  document.getElementById("formNewKol").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const res = await apiPost("/api/shopee/kols", {
        name: document.getElementById("newKolName").value,
        handle: document.getElementById("newKolHandle").value,
        platform: document.getElementById("newKolPlatform").value,
        followers: Number(document.getElementById("newKolFollowers").value || 0),
        category_focus: document.getElementById("newKolFocus").value,
        channel_url: document.getElementById("newKolUrl").value,
      });
      showResultBox("kolScanResultBox", `Đã lưu hồ sơ KOL ${res.kol.name} (${res.kol.handle})!`);
      e.target.reset();
      await Promise.all([loadOverview(), loadKols()]);
    } catch (err) {
      showResultBox("kolScanResultBox", err.message, true);
    }
  });

  // Form: AddLiveTag (San Cam) Market Sync
  const altForm = document.getElementById("formAddlivetagSync");
  if (altForm) {
    altForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        const storedKey = localStorage.getItem("addlivetag_api_key") || "";
        const kw = document.getElementById("altKeyword").value.trim();
        const catId = Number(document.getElementById("altCategory").value);
        const res = await apiPost("/api/shopee/sync/addlivetag", {
          keyword: kw,
          category_id: catId,
          sort: document.getElementById("altSort").value,
          limit: Number(document.getElementById("altLimit").value || 20),
          api_key: storedKey,
        });
        if (Array.isArray(res.products) && res.products.length) {
          let prev = [];
          try {
            prev = JSON.parse(localStorage.getItem("shopee_synced_products") || "[]");
          } catch (_e) {}
          const merged = new Map();
          prev.forEach((p) => merged.set(Number(p.item_id), p));
          res.products.forEach((p) => merged.set(Number(p.item_id), p));
          localStorage.setItem("shopee_synced_products", JSON.stringify(Array.from(merged.values()).slice(-400)));
        }
        state.selectedCategoryId = String(catId);
        document.getElementById("filterSearch").value = kw;
        closeModal("modalAddProduct");
        const skipTxt = res.skipped_count > 0 ? ` (đã lọc bỏ ${res.skipped_count} SP không còn tồn tại)` : "";
        showToast(`Đã kéo ${res.synced_count} SP còn tồn tại cho "${kw}"${skipTxt}!`);
        await Promise.all([loadOverview(), loadProducts()]);
      } catch (err) {
        showResultBox("prodSyncResultBox", err.message, true);
      }
    });
  }

  // Button: Auto-lookup single Shopee URL via AddLiveTag
  const btnLookup = document.getElementById("btnLookupShopeeUrl");
  if (btnLookup) {
    btnLookup.addEventListener("click", async () => {
      const urlVal = document.getElementById("mpUrl").value.trim();
      if (!urlVal) {
        showToast("Hãy dán link Shopee trước nhé!");
        return;
      }
      try {
        btnLookup.disabled = true;
        btnLookup.textContent = "⏳...";
        const storedKey = localStorage.getItem("addlivetag_api_key") || "";
        const res = await apiPost("/api/shopee/addlivetag/lookup", { url: urlVal, api_key: storedKey });
        const p = res.product;
        if (p.product_url) document.getElementById("mpUrl").value = p.product_url;
        if (p.name) document.getElementById("mpName").value = p.name;
        if (p.shop_name) document.getElementById("mpShopName").value = p.shop_name;
        if (p.price) document.getElementById("mpPrice").value = p.price;
        if (p.historical_sold !== undefined) document.getElementById("mpSold").value = p.historical_sold;
        if (p.commission_rate) document.getElementById("mpComm").value = p.commission_rate;
        if (p.tags) document.getElementById("mpTags").value = p.tags;
        showResultBox("prodSyncResultBox", `Đã tự lấy thông tin SP #${p.item_id} từ Sàn Cam API! Bấm Lưu để thêm vào bảng.`);
      } catch (err) {
        showResultBox("prodSyncResultBox", err.message, true);
      } finally {
        btnLookup.disabled = false;
        btnLookup.textContent = "🔍 Tự lấy";
      }
    });
  }

  // Form: Manual Product
  document.getElementById("formManualProduct").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const res = await apiPost("/api/shopee/products/manual", {
        product_url: document.getElementById("mpUrl").value,
        name: document.getElementById("mpName").value,
        category_id: Number(document.getElementById("mpCategory").value),
        shop_name: document.getElementById("mpShopName").value,
        price: Number(document.getElementById("mpPrice").value),
        historical_sold: Number(document.getElementById("mpSold").value),
        commission_rate: Number(document.getElementById("mpComm").value),
        tags: document.getElementById("mpTags").value,
      });
      showResultBox("prodSyncResultBox", `Đã lưu sản phẩm #${res.item_id} và cập nhật Snapshot doanh số!`);
      e.target.reset();
      await Promise.all([loadOverview(), loadProducts()]);
    } catch (err) {
      showResultBox("prodSyncResultBox", err.message, true);
    }
  });

  // Form: Shopee Affiliate Sync
  document.getElementById("formShopeeSync").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const res = await apiPost("/api/shopee/sync/shopee", {
        keyword: document.getElementById("syncKeyword").value,
        category_id: Number(document.getElementById("syncCategory").value),
        limit: Number(document.getElementById("syncLimit").value || 20),
      });
      showResultBox("prodSyncResultBox", `Đồng bộ thành công ${res.synced_count} sản phẩm từ Shopee Affiliate API!`);
      await Promise.all([loadOverview(), loadProducts()]);
    } catch (err) {
      showResultBox("prodSyncResultBox", err.message, true);
    }
  });

  // Form: API Settings
  document.getElementById("formSettings").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const altVal = (document.getElementById("setAddlivetagKey")?.value || "").trim();
      if (altVal && !altVal.includes("••••")) {
        localStorage.setItem("addlivetag_api_key", altVal);
      }
      const affIdVal = (document.getElementById("setShopeeAffId")?.value || "").trim();
      const subIdVal = (document.getElementById("setShopeeSubId")?.value || "").trim();
      localStorage.setItem("shopee_affiliate_id", affIdVal);
      localStorage.setItem("shopee_sub_id", subIdVal);
      await apiPost("/api/shopee/settings", {
        shopee_app_id: document.getElementById("setShopeeAppId").value,
        shopee_app_secret: document.getElementById("setShopeeSecret").value,
        youtube_api_key: document.getElementById("setYoutubeKey").value,
        gemini_api_key: document.getElementById("setGeminiKey").value,
        addlivetag_api_key: altVal,
        shopee_affiliate_id: affIdVal,
        shopee_sub_id: subIdVal,
      });
      showResultBox("settingsResultBox", "Đã lưu cấu hình API thành công!");
      await loadSettings();
    } catch (err) {
      showResultBox("settingsResultBox", err.message, true);
    }
  });

  document.getElementById("btnRunGeminiEmbed").addEventListener("click", async () => {
    try {
      const res = await apiPost("/api/shopee/ai/embed", {});
      showResultBox("settingsResultBox", `Đã sinh Vector AI (gemini-embedding-001) cho ${res.embedded_products} sản phẩm!`);
    } catch (err) {
      showResultBox("settingsResultBox", err.message, true);
    }
  });
}

async function init() {
  bindEvents();
  await Promise.all([loadOverview(), loadProducts(), loadKols()]);
}

window.openProductDrawer = openProductDrawer;
init();
