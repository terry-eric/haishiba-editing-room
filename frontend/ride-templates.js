(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const dialog = $('ride-template-dialog');
  const search = $('ride-template-search');
  const group = $('ride-template-group');
  const list = $('ride-template-list');
  const status = $('ride-template-status');
  const preview = $('ride-template-preview');
  let items = [];
  let selected = null;

  const button = $('ride-template-open');
  const kindFilter = $('ride-template-kind');

  function select(item) {
    selected = item;
    $('ride-template-name').textContent = item?.name || '選擇一個模板';
    window.transitionBank.show(item);
    const matte = item?.kind === 'matte';
    $('ride-template-description').textContent = item?.description || '';
    preview.querySelector('video, audio')?.pause();
    preview.replaceChildren();
    status.textContent = item && !item.available ? '這個模板的預覽檔目前無法讀取。' : '';
    for (const row of list.children) row.setAttribute('aria-pressed', String(row.dataset.id === item?.id));
    if (!item?.available) return;
    const player = document.createElement((item.kind === 'video' || matte) ? 'video' : item.kind === 'audio' ? 'audio' : 'img');
    if (player instanceof HTMLMediaElement) {
      player.controls = true;
      player.preload = 'metadata';
      player.setAttribute('aria-label', item.name);
    } else player.alt = item.name;
    if (player instanceof HTMLVideoElement) player.playsInline = true;
    player.addEventListener('error', () => {
      if (selected === item && dialog.open) status.textContent = '無法讀取預覽素材。';
    });
    if (matte) { player.loop=true; player.muted=true; player.autoplay=true; }
    player.src = item.preview;
    preview.append(player);
  }

  function render() {
    const words = search.value.trim().toLocaleLowerCase().split(/\s+/).filter(Boolean);
    const shown = items.filter(item => {
      const text = [item.name, item.description, item.group, item.keywords].join(' ').toLocaleLowerCase();
      const type = item.kind === 'matte' ? 'matte' : 'preset';
      return (!kindFilter.value || kindFilter.value === type) &&
             (!group.value || group.value === item.group) && words.every(word => text.includes(word));
    });
    $('ride-template-count').textContent = shown.length ? `${shown.length} 個模板` : '沒有符合的模板';
    list.replaceChildren();
    for (const item of shown) {
      const row = document.createElement('button');
      row.type = 'button';
      row.className = 'button subtle ride-template-item';
      row.dataset.id = item.id;
      row.setAttribute('aria-pressed', String(selected === item));
      const kind = document.createElement('small');
      kind.textContent = `${item.group} · ${item.kind === 'matte' ? '動態灰階遮罩' : '可套用轉場'}`;
      row.append(item.name, kind);
      row.onclick = () => select(item);
      list.append(row);
    }
    if (!shown.includes(selected)) select(shown[0] || null);
  }

  async function open(presetId) {
    if (dialog.open) return;
    window.bundledEditor.pausePreview();
    dialog.showModal();
    $('ride-template-count').textContent = '正在讀取模板…';
    try {
      const response = await fetch('/api/ride-templates');
      if (!response.ok) throw Error('無法讀取本機的特效模板。');
      const data = await response.json();
      if (!dialog.open) return;
      items = data.items.filter(item => item.preset_key && window.transitionBank.has(item.id));
      const previousGroup = group.value;
      group.replaceChildren(new Option('全部', ''));
      for (const name of new Set(items.map(item => item.group))) group.add(new Option(name, name));
      group.value = Array.from(group.options).some(option => option.value === previousGroup) ? previousGroup : '';
      if(typeof presetId==='string'){search.value='';group.value='';kindFilter.value='';}
      render();
      if(typeof presetId==='string'){const item=items.find(i=>i.id===presetId);if(item)select(item);}
    } catch (error) {
      if (dialog.open) $('ride-template-count').textContent = error.message;
    }
  }

  window.openRidePreset=open;
  button.onclick = () => open();
  $('ride-template-close').onclick = () => dialog.close();
  dialog.addEventListener('close', () => select(null));
  search.addEventListener('input', render);
  group.addEventListener('change', render);
  kindFilter.addEventListener('change', render);
  if (new URLSearchParams(location.search).get('templates') === '1') open();
})();
