/* Public-source search. Only the user's search text is sent to Wikimedia. */
(() => {
  'use strict';
  window.createPublicAssetsUI = ({getProject, request, applyProject, notify, waitForEdits, isSupported}) => {
    const toolbar = document.querySelector('.library-tools');
    if (!toolbar) return null;
    const button = document.createElement('button');
    button.type = 'button'; button.className = 'button subtle';
    button.textContent = '搜尋公開素材…';
    const bundled = document.getElementById('bundled-open');
    if (bundled) bundled.insertAdjacentElement('afterend', button); else toolbar.append(button);

    const dialog = document.createElement('dialog');
    dialog.id = 'public-assets-dialog';
    dialog.setAttribute('aria-labelledby', 'public-assets-title');
    dialog.innerHTML = `<div class="dialog-card public-assets-card">
      <div class="dialog-top"><div><div class="eyebrow">PUBLIC MATERIALS</div><h2 id="public-assets-title">搜尋公開素材</h2></div><button type="button" class="close public-assets-close" aria-label="關閉">×</button></div>
      <p class="public-assets-hint">搜尋文字會傳送至 Wikimedia Commons，縮圖、線上試聽與預覽會連接 Wikimedia；不會上傳你的影片、照片或音訊。請勿在搜尋欄輸入私人資訊。</p>
      <p class="public-assets-hint">結果顯示來源提供的作者與授權資訊，並非已逐項查證。下載前請開啟原始素材頁，確認授權、標註、商用及其他使用條件。</p>
      <p class="public-assets-hint">每個素材下載上限為 200 MiB；影片與音訊請先查看檔案大小。</p>
      <details class="public-assets-hint"><summary>其他素材庫（前往官方網站）</summary><p>以下是外部網站，不在此搜尋或自動匯入；請查看每項的授權與使用限制。</p><p><a href="https://www.pexels.com/" target="_blank" rel="noopener noreferrer">Pexels：照片、影片</a> · <a href="https://pixabay.com/" target="_blank" rel="noopener noreferrer">Pixabay：照片、影片、音樂、音效</a> · <a href="https://mixkit.co/" target="_blank" rel="noopener noreferrer">Mixkit：影片、音樂、音效</a></p></details>
      <form class="public-assets-search"><label>搜尋關鍵字<input class="public-assets-query" type="search" maxlength="100" required placeholder="例如：海浪、街景、鳥鳴"></label><label>素材類型<select class="public-assets-kind"><option value="all">全部</option><option value="image">圖片</option><option value="video">影片</option><option value="audio">音效／音樂</option></select></label><button class="button primary public-assets-submit" type="submit">搜尋</button></form>
      <p class="public-assets-status" role="status" aria-live="polite"></p><div class="public-assets-results"></div>
    </div>`;
    document.body.append(dialog);
    const $ = selector => dialog.querySelector(selector);
    const query = $('.public-assets-query'), kind = $('.public-assets-kind');
    const form = $('.public-assets-search'), submit = $('.public-assets-submit');
    const status = $('.public-assets-status'), results = $('.public-assets-results');
    let sequence = 0, importing = false;
    const say = (message, error = false) => {status.textContent = message; status.classList.toggle('error', error)};
    const text = (tag, value, cls = '') => { const node = document.createElement(tag); node.textContent = String(value ?? ''); if (cls) node.className = cls; return node; };
    function safeLink(label, url) {
      try {
        const parsed = new URL(url);
        if (parsed.protocol !== 'https:') return null;
        const a = text('a', label); a.href = parsed.href; a.target = '_blank'; a.rel = 'noopener noreferrer';
        return a;
      } catch (_) { return null; }
    }
    function thumbUrl(url) {
      try {const parsed = new URL(url); return parsed.protocol === 'https:' && parsed.hostname === 'upload.wikimedia.org' ? parsed.href : ''} catch (_) {return ''}
    }
    async function add(item, action) {
      if (importing) return;
      if (!Number.isSafeInteger(item.id) || item.id <= 0) {say('素材識別資料無效，請重新搜尋。', true); return}
      importing = true; action.disabled = true;
      try {
        if (waitForEdits) await waitForEdits();
        const owner = getProject();
        if (!owner?._project_id || !Number.isInteger(owner._revision)) throw Error('無法確認目前專案，請重新整理。');
        say('正在下載所選素材到本機並加入專案…');
        const result = await request('/api/public-assets/download', {page_id: item.id, project_id: owner._project_id, revision: owner._revision});
        if (!result?.project) throw Error('服務沒有回傳更新後的專案，請重新整理確認。');
        if (getProject()?._project_id !== owner._project_id || result.project._project_id !== owner._project_id) {
          throw Error('專案已切換，請重新整理確認；下載檔可能已保存到本機。');
        }
        applyProject(result.project);
        say('素材已下載並加入目前專案。請依原始頁授權條件使用並標註。');
        notify?.('公開素材已加入素材庫；請核對授權條件。');
      } catch (err) {say(err?.message || '無法下載此素材。', true)}
      finally {importing = false; action.disabled = false}
    }
    function render(items) {
      results.replaceChildren();
      for (const item of items) {
        const card = document.createElement('article'); card.className = 'public-assets-item';
        const imgUrl = thumbUrl(item.thumbnail_url);
        if (imgUrl) {const img = document.createElement('img'); img.src = imgUrl; img.loading = 'lazy'; img.alt = ''; img.referrerPolicy = 'no-referrer'; card.append(img)}
        const body = document.createElement('div'); body.className = 'public-assets-item-body';
        body.append(text('strong', item.title || '未命名素材'));
        const type = ({image:'圖片',video:'影片',audio:'音訊'})[item.kind] || '素材';
        const size = Number(item.size);
        const sizeLabel = Number.isFinite(size) && size > 0 ? `${(size / (1024 * 1024)).toFixed(1)} MiB` : '大小未知';
        body.append(text('p', `${type} · ${sizeLabel} · 來源：Wikimedia Commons`, 'public-assets-meta'));
        body.append(text('p', `作者：${item.creator || '未提供，請至原始頁確認'}`, 'public-assets-meta'));
        body.append(text('p', `授權：${item.license || '未提供，請至原始頁確認'}${item.attribution_required === true ? ' · 可能需要標註' : ''}`, 'public-assets-meta'));
        const links = document.createElement('p'); links.className = 'public-assets-links';
        const origin = safeLink('查看原始素材與授權', item.source_page);
        const license = safeLink('查看授權條款', item.license_url);
        if (origin) links.append(origin); if (origin && license) links.append(document.createTextNode(' · ')); if (license) links.append(license);
        if (links.childNodes.length) body.append(links);
        if (item.credit) body.append(text('p', `來源標註：${item.credit}`, 'public-assets-meta'));
        body.append(text('p', item.notice || '請在使用前核對原始頁資訊。', 'public-assets-unverified'));
        const previewUrl = thumbUrl(item.download_url);
        if (previewUrl && (item.kind === 'audio' || item.kind === 'video')) {
          const preview = text('button', item.kind === 'audio' ? '線上試聽' : '線上預覽', 'button subtle');
          preview.type = 'button';
          preview.addEventListener('click', () => {
            if (body.querySelector('audio,video')) return;
            const player = document.createElement(item.kind); player.controls = true; player.preload = 'none';
            player.referrerPolicy = 'no-referrer'; player.src = previewUrl;
            player.setAttribute('aria-label', `${item.kind === 'audio' ? '試聽' : '預覽'} ${item.title || '素材'}`);
            body.insertBefore(player, preview); preview.hidden = true;
          });
          body.append(preview);
        }
        const action = text('button', '下載到素材庫', 'button subtle'); action.type = 'button';
        if (!Number.isFinite(size) || size <= 0 || size > 200 * 1024 * 1024) {
          action.disabled = true;
          action.title = size > 200 * 1024 * 1024 ? '素材超過 200 MiB 的下載上限' : '來源沒有提供有效大小';
        }
        action.addEventListener('click', () => add(item, action)); body.append(action); card.append(body); results.append(card);
      }
    }
    button.addEventListener('click', () => {
      dialog.showModal();
      if (isSupported && !isSupported()) {submit.disabled = true; say('目前服務尚未載入公開素材搜尋，請重新啟動更新後的編輯器。', true)}
      else {submit.disabled = false; say('輸入關鍵字後搜尋。'); query.focus()}
    });
    $('.public-assets-close').addEventListener('click', () => dialog.close());
    dialog.addEventListener('close', () => {sequence++; dialog.querySelectorAll('audio,video').forEach(player => player.pause())});
    form.addEventListener('submit', async event => {
      event.preventDefault();
      const value = query.value.trim();
      if (!value || value.length > 100) {say('請輸入 1 至 100 字的搜尋詞。', true); return}
      const token = ++sequence; submit.disabled = true; results.replaceChildren(); say('正在搜尋公開素材…');
      try {
        const response = await request('/api/public-assets/search', {query:value, kind:kind.value});
        if (token !== sequence) return;
        const items = Array.isArray(response.results) ? response.results.filter(item => item && typeof item === 'object' && !Array.isArray(item)) : [];
        render(items); say(items.length ? `找到 ${items.length} 個結果。請到原始頁核對授權。` : '沒有找到符合條件的素材。');
      } catch (err) {if (token === sequence) say(err?.message || '搜尋失敗，請稍後再試。', true)}
      finally {if (token === sequence) submit.disabled = false}
    });
    return {button, dialog};
  };
})();
