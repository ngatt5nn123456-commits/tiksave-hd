(() => {
  const TIKTOK_REGEX = /https?:\/\/(?:www\.|m\.|vm\.|vt\.)?tiktokv?\.com\/[^\s"'<>]+/gi;

  const state = {
    qualityMode: 'mobile_hd', // 'mobile_hd' | 'ultra_hd'
    activeFilter: 'all',      // 'all' | 'cart' | 'nocart'
    items: [],
    serverInfo: null,
    lastAnalyzedKey: '',
    isAnalyzing: false,
    pendingAutoDownload: false,
  };

  // DOM Elements
  const urlInput = document.getElementById('urlInput');
  const detectedCountBadge = document.getElementById('detectedCountBadge');
  const btnPaste = document.getElementById('btnPaste');
  const btnClear = document.getElementById('btnClear');
  const btnAnalyze = document.getElementById('btnAnalyze');
  const progressWrap = document.getElementById('progressWrap');
  const progressText = document.getElementById('progressText');
  const progressPct = document.getElementById('progressPct');
  const progressBar = document.getElementById('progressBar');

  const resultsToolbar = document.getElementById('resultsToolbar');
  const resultsList = document.getElementById('resultsList');
  const emptyGuide = document.getElementById('emptyGuide');
  const countAll = document.getElementById('countAll');
  const countCart = document.getElementById('countCart');
  const countNoCart = document.getElementById('countNoCart');
  const batchTargetCount = document.getElementById('batchTargetCount');
  const btnDownloadAllFiltered = document.getElementById('btnDownloadAllFiltered');

  const qrModal = document.getElementById('qrModal');
  const qrImage = document.getElementById('qrImage');
  const lanUrlInput = document.getElementById('lanUrlInput');
  const extraIpsList = document.getElementById('extraIpsList');
  const btnCopyLanUrl = document.getElementById('btnCopyLanUrl');

  const settingsModal = document.getElementById('settingsModal');
  const cookieModeSelect = document.getElementById('cookieModeSelect');
  const browserSelectGroup = document.getElementById('browserSelectGroup');
  const browserNameSelect = document.getElementById('browserNameSelect');
  const cookieFileGroup = document.getElementById('cookieFileGroup');
  const sessionIdInput = document.getElementById('sessionIdInput');
  const cookiesTxtInput = document.getElementById('cookiesTxtInput');
  const cookieFileStatus = document.getElementById('cookieFileStatus');
  const saveServerCopyCheck = document.getElementById('saveServerCopyCheck');
  const cookieBadgeDot = document.getElementById('cookieBadgeDot');

  const previewModal = document.getElementById('previewModal');
  const previewVideo = document.getElementById('previewVideo');
  const previewTitle = document.getElementById('previewTitle');
  const toastEl = document.getElementById('toast');

  // Register Service Worker for PWA installability
  if ('serviceWorker' in navigator) {
    navigator.serviceWorker.register('/sw.js').catch(() => {});
  }

  let toastTimer = null;
  function showToast(msg, duration = 2800) {
    toastEl.textContent = msg;
    toastEl.classList.remove('hidden');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => toastEl.classList.add('hidden'), duration);
  }

  function extractUrls(text) {
    const matches = (text || '').match(TIKTOK_REGEX) || [];
    const seen = new Set();
    const out = [];
    for (let u of matches) {
      u = u.replace(/[.,;:!?)\]}»"']+$/, '');
      if (!seen.has(u)) {
        seen.add(u);
        out.push(u);
      }
    }
    return out;
  }

  function formatBytes(bytes) {
    if (!bytes || bytes <= 0) return '';
    const mb = bytes / (1024 * 1024);
    return mb >= 1 ? `${mb.toFixed(1)} MB` : `${Math.round(bytes / 1024)} KB`;
  }

  function formatNumber(num) {
    if (!num) return '0';
    if (num >= 1_000_000) return `${(num / 1_000_000).toFixed(1)}M`;
    if (num >= 1_000) return `${(num / 1_000).toFixed(1)}K`;
    return String(num);
  }

  function formatDuration(sec) {
    if (!sec) return '0:00';
    const m = Math.floor(sec / 60);
    const s = Math.floor(sec % 60);
    return `${m}:${s < 10 ? '0' : ''}${s}`;
  }

  function escapeHtml(str) {
    return String(str || '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function updateDetectedCount() {
    const urls = extractUrls(urlInput.value);
    detectedCountBadge.textContent = `${urls.length} link`;
    if (urlInput.value.trim().length > 0) {
      btnClear.classList.remove('hidden');
    } else {
      btnClear.classList.add('hidden');
    }
  }

  let bgAnalyzeTimer = null;
  urlInput.addEventListener('input', () => {
    updateDetectedCount();
  });

  // Auto-run background analysis immediately when user pastes a TikTok link
  urlInput.addEventListener('paste', () => {
    clearTimeout(bgAnalyzeTimer);
    bgAnalyzeTimer = setTimeout(() => {
      updateDetectedCount();
      const urls = extractUrls(urlInput.value);
      if (urls.length > 0) {
        runAnalyze({ autoDownload: urls.length === 1, silent: true });
      }
    }, 120);
  });

  // Quality mode segmented control
  document.querySelectorAll('.seg-btn').forEach((btn) => {
    btn.addEventListener('click', () => {
      document.querySelectorAll('.seg-btn').forEach((b) => b.classList.remove('active'));
      btn.classList.add('active');
      state.qualityMode = btn.dataset.qmode;
      renderResults();
    });
  });

  // Paste from clipboard & auto-download
  btnPaste.addEventListener('click', async () => {
    try {
      if (!navigator.clipboard || !navigator.clipboard.readText) {
        urlInput.focus();
        showToast('Trình duyệt yêu cầu dán thủ công: chạm giữ ô nhập → chọn Dán');
        return;
      }
      const clip = await navigator.clipboard.readText();
      if (!clip.trim()) {
        showToast('Bộ nhớ tạm đang trống');
        return;
      }
      urlInput.value = clip.trim();
      updateDetectedCount();
      const urls = extractUrls(urlInput.value);
      if (urls.length > 0) {
        runAnalyze({ autoDownload: urls.length === 1, silent: false });
      } else {
        showToast('Đã dán, nhưng chưa thấy link TikTok hợp lệ');
      }
    } catch {
      urlInput.focus();
      showToast('Hãy chạm giữ vào ô nhập và bấm Dán');
    }
  });

  btnClear.addEventListener('click', () => {
    urlInput.value = '';
    state.lastAnalyzedKey = '';
    updateDetectedCount();
    urlInput.focus();
  });

  async function downloadReadyItems(items) {
    const valid = (items || []).filter((x) => x.ok && getPreferredDownload(x));
    if (!valid.length) return;
    if (valid.length === 1) {
      const dl = getPreferredDownload(valid[0]);
      triggerBrowserDownload(dl.download_url, dl.filename);
      showToast('Đang tải video HD về máy...');
      return;
    }
    for (let i = 0; i < valid.length; i++) {
      const dl = getPreferredDownload(valid[i]);
      triggerBrowserDownload(dl.download_url, dl.filename);
      await new Promise((r) => setTimeout(r, 1150));
    }
    showToast(`Đã kích hoạt tải ${valid.length} video HD!`);
  }

  async function runAnalyze({ autoDownload = true, silent = false } = {}) {
    const urls = extractUrls(urlInput.value);
    if (urls.length === 0) {
      if (!silent) {
        showToast('Vui lòng dán ít nhất 1 đường dẫn video TikTok!');
        urlInput.focus();
      }
      return;
    }

    const key = urls.join('|');
    // If already analyzed in background, download immediately on user click!
    if (key === state.lastAnalyzedKey && state.items.some((x) => x.ok)) {
      if (autoDownload) {
        await downloadReadyItems(state.items);
      }
      return;
    }

    if (state.isAnalyzing) {
      if (autoDownload) state.pendingAutoDownload = true;
      return;
    }

    state.isAnalyzing = true;
    state.pendingAutoDownload = autoDownload;
    btnAnalyze.disabled = true;
    const btnTextEl = btnAnalyze.querySelector('.btn-text');
    if (btnTextEl) btnTextEl.textContent = '⏳ Đang lấy video HD...';

    progressWrap.classList.remove('hidden');
    state.items = [];
    state.activeFilter = 'all';
    updateActiveFilterTabUI();
    renderResults();

    const batchSize = 2;
    let completed = 0;

    try {
      for (let i = 0; i < urls.length; i += batchSize) {
        const chunk = urls.slice(i, i + batchSize);
        const pctStart = Math.round((completed / urls.length) * 100);
        progressText.textContent = `Đang lấy luồng video HD (${completed + 1}/${urls.length})...`;
        progressPct.textContent = `${pctStart}%`;
        progressBar.style.width = `${Math.max(12, pctStart)}%`;

        const resp = await fetch('/api/analyze', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ urls: chunk }),
        });
        const data = await resp.json();
        if (!resp.ok || !data.ok) {
          throw new Error(data.error || 'Lỗi máy chủ khi xử lý link');
        }

        state.items.push(...(data.items || []));
        completed += chunk.length;
        const pctDone = Math.round((completed / urls.length) * 100);
        progressPct.textContent = `${pctDone}%`;
        progressBar.style.width = `${pctDone}%`;
        renderResults();
      }

      state.lastAnalyzedKey = key;
      const okCount = state.items.filter((x) => x.ok).length;
      if (okCount > 0 && state.pendingAutoDownload) {
        await downloadReadyItems(state.items);
      } else if (okCount > 0) {
        const cartCount = state.items.filter((x) => x.ok && x.cart?.has_cart).length;
        showToast(`Sẵn sàng ${okCount} video (${cartCount} gắn giỏ)`);
      }
    } catch (err) {
      showToast(err.message || 'Có lỗi xảy ra khi kết nối máy chủ');
    } finally {
      state.isAnalyzing = false;
      state.pendingAutoDownload = false;
      btnAnalyze.disabled = false;
      if (btnTextEl) btnTextEl.textContent = '⬇️ Tải Video HD Ngay';
      setTimeout(() => {
        progressWrap.classList.add('hidden');
        progressBar.style.width = '0%';
      }, 700);
    }
  }

  // Primary download button
  btnAnalyze.addEventListener('click', () => {
    runAnalyze({ autoDownload: true, silent: false });
  });

  // Filter Tabs
  document.querySelectorAll('.filter-tab').forEach((tab) => {
    tab.addEventListener('click', () => {
      state.activeFilter = tab.dataset.filter;
      updateActiveFilterTabUI();
      renderResults();
    });
  });

  function updateActiveFilterTabUI() {
    document.querySelectorAll('.filter-tab').forEach((t) => {
      t.classList.toggle('active', t.dataset.filter === state.activeFilter);
    });
  }

  function getFilteredItems() {
    return state.items.filter((item) => {
      if (state.activeFilter === 'cart') return item.cart?.has_cart === true;
      if (state.activeFilter === 'nocart') return item.ok && !item.cart?.has_cart;
      return true;
    });
  }

  function getPreferredDownload(item) {
    if (!item?.downloads) return null;
    if (state.qualityMode === 'ultra_hd') {
      return item.downloads.ultra_hd || item.downloads.mobile_hd;
    }
    return item.downloads.mobile_hd || item.downloads.ultra_hd;
  }

  function triggerBrowserDownload(url, filename) {
    const a = document.createElement('a');
    a.href = url;
    if (filename) a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
  }

  // Share to iOS Photos / Android Gallery via Web Share API Level 2 (falls back to file download)
  async function shareOrSaveToGallery(dlEntry, btnEl) {
    if (!dlEntry) return;
    const origHtml = btnEl.innerHTML;
    try {
      btnEl.disabled = true;
      btnEl.innerHTML = '⏳ Đang tải về máy...';
      const resp = await fetch(dlEntry.download_url);
      if (!resp.ok) throw new Error('Không tải được dữ liệu video');
      const blob = await resp.blob();
      const file = new File([blob], dlEntry.filename || 'tiktok_hd.mp4', { type: 'video/mp4' });

      if (navigator.canShare && navigator.canShare({ files: [file] })) {
        await navigator.share({
          files: [file],
          title: dlEntry.filename,
        });
        showToast('Chọn "Lưu video" (Save Video) để lưu vào Ảnh!');
      } else {
        const blobUrl = URL.createObjectURL(blob);
        triggerBrowserDownload(blobUrl, dlEntry.filename);
        setTimeout(() => URL.revokeObjectURL(blobUrl), 15000);
        showToast('Đã tải video HD về mục Tải xuống của máy!');
      }
    } catch (err) {
      if (err && err.name === 'AbortError') return;
      triggerBrowserDownload(dlEntry.download_url, dlEntry.filename);
    } finally {
      btnEl.disabled = false;
      btnEl.innerHTML = origHtml;
    }
  }

  // Batch Download
  btnDownloadAllFiltered.addEventListener('click', async () => {
    const targets = getFilteredItems().filter((x) => x.ok && getPreferredDownload(x));
    if (!targets.length) {
      showToast('Không có video hợp lệ nào trong mục đang lọc');
      return;
    }

    btnDownloadAllFiltered.disabled = true;
    for (let i = 0; i < targets.length; i++) {
      const dl = getPreferredDownload(targets[i]);
      btnDownloadAllFiltered.textContent = `⏳ Đang kích hoạt tải ${i + 1}/${targets.length}...`;
      triggerBrowserDownload(dl.download_url, dl.filename);
      await new Promise((r) => setTimeout(r, 1150));
    }
    btnDownloadAllFiltered.disabled = false;
    renderResults();
    showToast(`Đã bắt đầu tải ${targets.length} video HD!`);
  });

  function renderResults() {
    if (!state.items.length) {
      resultsToolbar.classList.add('hidden');
      emptyGuide.classList.remove('hidden');
      resultsList.innerHTML = '';
      return;
    }

    emptyGuide.classList.add('hidden');
    resultsToolbar.classList.remove('hidden');

    const cartItems = state.items.filter((x) => x.cart?.has_cart);
    const noCartItems = state.items.filter((x) => x.ok && !x.cart?.has_cart);
    countAll.textContent = state.items.length;
    countCart.textContent = cartItems.length;
    countNoCart.textContent = noCartItems.length;

    const filtered = getFilteredItems();
    const downloadableFiltered = filtered.filter((x) => x.ok && getPreferredDownload(x));
    btnDownloadAllFiltered.innerHTML = `⬇️ Tải tất cả mục đang chọn (<span>${downloadableFiltered.length}</span> video)`;

    if (!filtered.length) {
      resultsList.innerHTML = `
        <div class="card" style="text-align:center;color:var(--text-muted);padding:26px;">
          Không có video nào thuộc nhóm lọc này.
        </div>`;
      return;
    }

    resultsList.innerHTML = filtered
      .map((item, idx) => {
        const hasCart = Boolean(item.cart?.has_cart);
        const badgeHtml = hasCart
          ? `<span class="cart-badge badge-cart">🛒 ${escapeHtml(item.cart.badge_label || 'CÓ GẮN GIỎ HÀNG')}</span>`
          : `<span class="cart-badge badge-nocart">🎬 KHÔNG GẮN GIỎ</span>`;

        // Render shopping cart products box if present
        let shopProductsHtml = '';
        if (hasCart && item.cart?.products?.length) {
          const prodRows = item.cart.products
            .map((p) => {
              const subParts = [];
              if (p.price) subParts.push(`Giá: ${escapeHtml(p.price)}`);
              if (p.shop_name) subParts.push(`Shop: ${escapeHtml(p.shop_name)}`);
              if (p.product_id) subParts.push(`Mã SP: ${escapeHtml(p.product_id)}`);
              if (!subParts.length && p.description) subParts.push(escapeHtml(p.description));
              return `
                <div class="product-item">
                  <div class="product-info">
                    <div class="product-name">🛍️ ${escapeHtml(p.title)}</div>
                    ${subParts.length ? `<div class="product-sub">${subParts.join(' · ')}</div>` : ''}
                  </div>
                </div>`;
            })
            .join('');
          shopProductsHtml = `
            <div class="shop-box">
              <div class="shop-box-title">📦 Thông tin Giỏ hàng TikTok Shop đính kèm</div>
              ${prodRows}
            </div>`;
        }

        if (!item.ok) {
          return `
            <article class="video-card error-card">
              <div class="card-top-badges">
                ${item.cart ? badgeHtml : '<span class="cart-badge badge-nocart">⚠️ CẦN KIỂM TRA</span>'}
              </div>
              <div style="font-size:0.82rem;word-break:break-all;color:#cbd5e1;">
                Link: ${escapeHtml(item.input_url)}
              </div>
              ${shopProductsHtml}
              <p class="error-msg">❌ ${escapeHtml(item.error || 'Không thể tải video này')}</p>
              ${
                item.needs_cookie
                  ? `<button type="button" class="btn btn-secondary btn-sm js-open-cookie" style="align-self:flex-start;">
                       🔓 Mở Cài đặt Cookie để tải video Giỏ hàng này
                     </button>`
                  : ''
              }
            </article>`;
        }

        const prefDl = getPreferredDownload(item);
        const resLabel = prefDl
          ? `${prefDl.short_side ? prefDl.short_side + 'p' : 'HD'} · ${prefDl.codec}${
              prefDl.filesize ? ' · ' + formatBytes(prefDl.filesize) : ''
            }`
          : 'HD';

        const otherAnchorsNote =
          !hasCart && item.cart?.other_anchors?.length
            ? `<div style="font-size:0.73rem;color:var(--text-muted);">Nhãn đính kèm (không phải giỏ hàng): ${escapeHtml(
                item.cart.other_anchors.map((a) => a.keyword).join(', ')
              )}</div>`
            : '';

        const qualityChips = (item.downloads?.qualities || [])
          .map(
            (q) => `
            <a class="q-chip" href="${escapeHtml(q.download_url)}" download="${escapeHtml(q.filename)}">
              ⬇️ ${escapeHtml(q.label)}${q.filesize ? ` (${formatBytes(q.filesize)})` : ''}
            </a>`
          )
          .join('');

        const audioChip = item.downloads?.audio
          ? `<a class="q-chip" href="${escapeHtml(item.downloads.audio.download_url)}" download="${escapeHtml(
              item.downloads.audio.filename
            )}">🎵 Nhạc MP3/M4A</a>`
          : '';

        return `
          <article class="video-card ${hasCart ? 'has-cart' : 'no-cart'}" data-idx="${idx}">
            <div class="card-top-badges">
              ${badgeHtml}
              <span class="res-pill">✨ Không Logo · ${escapeHtml(resLabel)}</span>
            </div>

            <div class="video-main">
              <div class="thumb-wrap js-preview" data-src="${escapeHtml(
                (item.downloads?.mobile_hd || prefDl)?.download_url || ''
              )}" data-title="${escapeHtml(item.title)}">
                ${item.thumbnail ? `<img src="${escapeHtml(item.thumbnail)}" alt="Cover" loading="lazy" />` : ''}
                <div class="thumb-play">▶️</div>
                <span class="thumb-duration">${formatDuration(item.duration)}</span>
              </div>

              <div class="video-meta">
                <div class="author-line">
                  <span>${escapeHtml(item.author?.nickname || item.author?.username)}</span>
                  <span class="author-handle">@${escapeHtml(item.author?.username)}</span>
                </div>
                <p class="video-desc">${escapeHtml(item.description || item.title)}</p>
                ${otherAnchorsNote}
                <div class="stats-row">
                  <span>👁️ ${formatNumber(item.stats?.views)}</span>
                  <span>❤️ ${formatNumber(item.stats?.likes)}</span>
                  <span>💬 ${formatNumber(item.stats?.comments)}</span>
                </div>
              </div>
            </div>

            ${shopProductsHtml}

            <div class="download-actions">
              ${
                prefDl
                  ? `<a class="btn btn-dl-main" href="${escapeHtml(prefDl.download_url)}" download="${escapeHtml(
                      prefDl.filename
                    )}">
                       ⬇️ Tải Video HD (${prefDl.filesize ? formatBytes(prefDl.filesize) : prefDl.codec})
                     </a>
                     <button type="button" class="btn btn-dl-share js-share-save" data-item-id="${escapeHtml(
                       item.video_id
                     )}">
                       📱 Lưu vào Ảnh / Chia sẻ
                     </button>`
                  : ''
              }
            </div>

            <div class="quality-drawer">
              ${qualityChips}
              ${audioChip}
            </div>
          </article>`;
      })
      .join('');

    // Wire dynamic buttons inside cards
    resultsList.querySelectorAll('.js-preview').forEach((el) => {
      el.addEventListener('click', () => {
        const src = el.dataset.src;
        if (!src) return;
        previewTitle.textContent = el.dataset.title || 'Xem trước Video HD';
        previewVideo.src = `${src}?inline=1`;
        previewModal.classList.remove('hidden');
        previewVideo.play().catch(() => {});
      });
    });

    resultsList.querySelectorAll('.js-share-save').forEach((btn) => {
      btn.addEventListener('click', () => {
        const vid = btn.dataset.itemId;
        const found = state.items.find((x) => x.video_id === vid);
        if (found) {
          shareOrSaveToGallery(getPreferredDownload(found), btn);
        }
      });
    });

    resultsList.querySelectorAll('.js-open-cookie').forEach((btn) => {
      btn.addEventListener('click', () => {
        settingsModal.classList.remove('hidden');
      });
    });
  }

  // Modal Close handlers
  document.querySelectorAll('[data-close]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const targetId = btn.dataset.close;
      document.getElementById(targetId).classList.add('hidden');
      if (targetId === 'previewModal') {
        previewVideo.pause();
        previewVideo.removeAttribute('src');
      }
    });
  });

  document.querySelectorAll('.modal-backdrop').forEach((backdrop) => {
    backdrop.addEventListener('click', (e) => {
      if (e.target === backdrop) {
        backdrop.classList.add('hidden');
        if (backdrop.id === 'previewModal') {
          previewVideo.pause();
          previewVideo.removeAttribute('src');
        }
      }
    });
  });

  function setQrUrl(targetUrl) {
    lanUrlInput.value = targetUrl;
    qrImage.src = `/api/qr?data=${encodeURIComponent(targetUrl)}`;
  }

  // Load Server Info & QR Setup
  async function loadServerInfo() {
    try {
      const resp = await fetch('/api/info');
      const info = await resp.json();
      if (!info.ok) return;
      state.serverInfo = info;

      const primaryUrl = info.primary_url || window.location.origin;
      setQrUrl(primaryUrl);

      if (info.access_urls && info.access_urls.length > 1) {
        extraIpsList.innerHTML =
          'Đổi địa chỉ mạng / VPN: ' +
          info.access_urls
            .map(
              (u) =>
                `<button type="button" class="q-chip js-switch-qr" data-url="${escapeHtml(u)}" style="margin:2px;cursor:pointer;">${escapeHtml(u)}</button>`
            )
            .join(' ');
        extraIpsList.querySelectorAll('.js-switch-qr').forEach((b) => {
          b.addEventListener('click', () => setQrUrl(b.dataset.url));
        });
      } else {
        extraIpsList.innerHTML = '';
      }

      // Populate settings UI
      const s = info.settings || {};
      cookieModeSelect.value = s.cookie_mode || 'none';
      browserNameSelect.value = s.browser_name || 'edge';
      saveServerCopyCheck.checked = Boolean(s.save_copy_on_server);
      updateCookieSettingsVisibility();

      const cookieActive = s.cookie_mode !== 'none' || info.has_cookies_file;
      cookieBadgeDot.classList.toggle('hidden', !cookieActive);
      cookieFileStatus.textContent = info.has_cookies_file
        ? '✅ Đã có dữ liệu Cookie TikTok được lưu trên máy chủ.'
        : 'Chưa có file Cookie nào được lưu.';
    } catch {}
  }

  function updateCookieSettingsVisibility() {
    const mode = cookieModeSelect.value;
    browserSelectGroup.classList.toggle('hidden', mode !== 'browser');
    cookieFileGroup.classList.toggle('hidden', mode !== 'file');
  }

  cookieModeSelect.addEventListener('change', updateCookieSettingsVisibility);

  document.getElementById('btnOpenQr').addEventListener('click', () => {
    loadServerInfo();
    qrModal.classList.remove('hidden');
  });

  document.getElementById('btnOpenSettings').addEventListener('click', () => {
    loadServerInfo();
    settingsModal.classList.remove('hidden');
  });

  btnCopyLanUrl.addEventListener('click', async () => {
    try {
      await navigator.clipboard.writeText(lanUrlInput.value);
      showToast('Đã sao chép địa chỉ mở trên điện thoại!');
    } catch {
      lanUrlInput.select();
      document.execCommand('copy');
      showToast('Đã sao chép địa chỉ!');
    }
  });

  document.getElementById('btnSaveSettings').addEventListener('click', async () => {
    const payload = {
      cookie_mode: cookieModeSelect.value,
      browser_name: browserNameSelect.value,
      save_copy_on_server: saveServerCopyCheck.checked,
      sessionid: sessionIdInput.value.trim(),
      cookies_txt: cookiesTxtInput.value.trim(),
    };
    try {
      const resp = await fetch('/api/settings', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const data = await resp.json();
      if (data.ok) {
        sessionIdInput.value = '';
        cookiesTxtInput.value = '';
        settingsModal.classList.add('hidden');
        await loadServerInfo();
        showToast('Đã lưu cài đặt thành công!');
      }
    } catch {
      showToast('Lỗi khi lưu cài đặt');
    }
  });

  document.getElementById('btnClearCookies').addEventListener('click', async () => {
    await fetch('/api/settings', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ cookie_mode: 'none', cookies_txt: '', clear_cookies: true }),
    });
    sessionIdInput.value = '';
    cookiesTxtInput.value = '';
    await loadServerInfo();
    showToast('Đã xóa Cookie đã lưu');
  });

  loadServerInfo();
})();
