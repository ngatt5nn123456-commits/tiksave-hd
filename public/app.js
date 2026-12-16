(() => {
  const TIKTOK_REGEX = /https?:\/\/(?:www\.|m\.|vm\.|vt\.)?tiktokv?\.com\/[^\s"'<>]+/gi;

  const urlInput = document.getElementById('urlInput');
  const statusStrip = document.getElementById('statusStrip');
  const btnPaste = document.getElementById('btnPaste');
  const btnClear = document.getElementById('btnClear');
  const btnSavePhotos = document.getElementById('btnSavePhotos');
  const btnText = btnSavePhotos.querySelector('.btn-text');
  const toastEl = document.getElementById('toast');

  const state = {
    currentKey: '',
    prepPromise: null,
    items: [],
    preloadedFiles: [], // [{ file, downloadUrl, filename }]
  };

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

  function escapeHtml(str) {
    return String(str || '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function triggerBrowserDownload(url, filename) {
    const a = document.createElement('a');
    a.href = url;
    if (filename) a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
  }

  function renderStatusStrip() {
    if (!state.items.length) {
      statusStrip.classList.add('hidden');
      statusStrip.innerHTML = '';
      return;
    }

    const first = state.items[0];
    statusStrip.classList.remove('hidden');

    if (!first.ok) {
      statusStrip.innerHTML = `
        <div class="status-info">
          <span class="status-badge err">⚠️ Không tải được</span>
          <div class="status-title">${escapeHtml(first.error || 'Lỗi đọc link TikTok')}</div>
        </div>`;
      return;
    }

    const hasCart = Boolean(first.cart?.has_cart);
    const badgeClass = hasCart ? 'cart' : 'nocart';
    const badgeText = hasCart ? '🛒 Có gắn giỏ hàng' : '🎬 Không gắn giỏ';
    const extraTxt = state.items.length > 1 ? ` (+${state.items.length - 1} video nữa)` : '';

    statusStrip.innerHTML = `
      ${first.thumbnail ? `<img class="status-thumb" src="${escapeHtml(first.thumbnail)}" alt="" />` : ''}
      <div class="status-info">
        <span class="status-badge ${badgeClass}">${badgeText}${extraTxt}</span>
        <div class="status-title">${escapeHtml(first.description || first.title || '@' + (first.author?.username || ''))}</div>
      </div>`;
  }

  async function prepareInBackground(urls) {
    const key = urls.join('|');
    if (key === state.currentKey && state.prepPromise) {
      return state.prepPromise;
    }

    state.currentKey = key;
    state.items = [];
    state.preloadedFiles = [];
    btnText.textContent = '⏳ Đang chuẩn bị video...';

    const job = (async () => {
      try {
        const resp = await fetch('/api/analyze', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ urls }),
        });
        const data = await resp.json();
        if (!resp.ok || !data.ok) {
          throw new Error(data.error || 'Không thể xử lý link TikTok');
        }

        // Ignore if user already cleared or pasted a newer link
        if (state.currentKey !== key) return;

        state.items = data.items || [];
        renderStatusStrip();

        // Pre-fetch MP4 blob(s) in background so iOS Share Sheet opens instantaneously on tap!
        const validItems = state.items.filter(
          (x) => x.ok && (x.downloads?.mobile_hd || x.downloads?.ultra_hd)
        );

        const loaded = [];
        for (const item of validItems) {
          if (state.currentKey !== key) return;
          const dl = item.downloads.mobile_hd || item.downloads.ultra_hd;
          try {
            const vResp = await fetch(dl.download_url);
            if (vResp.ok) {
              const blob = await vResp.blob();
              const file = new File([blob], dl.filename || 'tiktok_hd.mp4', { type: 'video/mp4' });
              loaded.push({ file, downloadUrl: dl.download_url, filename: dl.filename });
            } else {
              loaded.push({ file: null, downloadUrl: dl.download_url, filename: dl.filename });
            }
          } catch {
            loaded.push({ file: null, downloadUrl: dl.download_url, filename: dl.filename });
          }
        }

        if (state.currentKey !== key) return;
        state.preloadedFiles = loaded;
        btnText.textContent = loaded.length ? '📱 Lưu vào Ảnh' : '📱 Thử lại';
      } catch (err) {
        if (state.currentKey === key) {
          state.items = [{ ok: false, error: err.message }];
          renderStatusStrip();
          btnText.textContent = '📱 Lưu vào Ảnh';
        }
      }
    })();

    state.prepPromise = job;
    return job;
  }

  let inputDebounce = null;
  function handleInputChanged() {
    clearTimeout(inputDebounce);
    inputDebounce = setTimeout(() => {
      const urls = extractUrls(urlInput.value);
      if (!urls.length) {
        state.currentKey = '';
        state.prepPromise = null;
        state.items = [];
        state.preloadedFiles = [];
        btnText.textContent = '📱 Lưu vào Ảnh';
        renderStatusStrip();
        return;
      }
      prepareInBackground(urls);
    }, 150);
  }

  urlInput.addEventListener('paste', handleInputChanged);
  urlInput.addEventListener('input', handleInputChanged);

  // Paste button
  if (btnPaste) {
    btnPaste.addEventListener('click', async () => {
      try {
        if (!navigator.clipboard || !navigator.clipboard.readText) {
          throw new Error('Trình duyệt không hỗ trợ đọc clipboard tự động');
        }
        const clipText = (await navigator.clipboard.readText()).trim();
        if (!clipText) {
          showToast('Bộ nhớ tạm (Clipboard) đang trống!');
          urlInput.focus();
          return;
        }
        urlInput.value = clipText;
        handleInputChanged();
        showToast('Đã dán link!');
      } catch (_err) {
        urlInput.focus();
        showToast('Hãy cấp quyền Dán hoặc nhấn Ctrl+V vào ô nhập nhé!');
      }
    });
  }

  // Clear button
  btnClear.addEventListener('click', () => {
    urlInput.value = '';
    state.currentKey = '';
    state.prepPromise = null;
    state.items = [];
    state.preloadedFiles = [];
    btnText.textContent = '📱 Lưu vào Ảnh';
    renderStatusStrip();
    urlInput.focus();
  });

  // Save to Photos button
  btnSavePhotos.addEventListener('click', async () => {
    const urls = extractUrls(urlInput.value);
    if (!urls.length) {
      showToast('Hãy dán link TikTok vào ô trước nhé!');
      urlInput.focus();
      return;
    }

    const key = urls.join('|');
    if (state.currentKey !== key || !state.prepPromise) {
      btnSavePhotos.disabled = true;
      await prepareInBackground(urls);
      btnSavePhotos.disabled = false;
    } else if (!state.preloadedFiles.length) {
      btnSavePhotos.disabled = true;
      await state.prepPromise;
      btnSavePhotos.disabled = false;
    }

    if (!state.preloadedFiles.length) {
      const errMsg = state.items[0]?.error || 'Không tìm thấy video hợp lệ để lưu.';
      showToast(errMsg);
      return;
    }

    const files = state.preloadedFiles.map((x) => x.file).filter(Boolean);

    // Prefer native iOS/Android Share Sheet -> "Save Video" directly to Photos!
    if (files.length && navigator.canShare && navigator.canShare({ files })) {
      try {
        await navigator.share({
          files,
          title: files.length === 1 ? files[0].name : `${files.length} Video TikTok HD`,
        });
        showToast('Chọn "Lưu video" (Save Video) để lưu vào Ảnh!');
        return;
      } catch (err) {
        if (err && err.name === 'AbortError') return;
        // Fallback to direct download if share gesture expired after async fetch
      }
    }

    // Fallback: Direct file download
    for (let i = 0; i < state.preloadedFiles.length; i++) {
      const entry = state.preloadedFiles[i];
      if (entry.file) {
        const blobUrl = URL.createObjectURL(entry.file);
        triggerBrowserDownload(blobUrl, entry.filename);
        setTimeout(() => URL.revokeObjectURL(blobUrl), 15000);
      } else {
        triggerBrowserDownload(entry.downloadUrl, entry.filename);
      }
      if (i < state.preloadedFiles.length - 1) {
        await new Promise((r) => setTimeout(r, 900));
      }
    }
    showToast('Đã tải video HD về máy!');
  });
})();
