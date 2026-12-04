(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const normalize = path => String(path || '').replaceAll('/', '\\').toLowerCase();
  const visual = item => item && (item.type === 'video' || item.type === 'image');

  function lutRows(project, catalog) {
    const media = new Map(project.media.map(item => [item.id, item]));
    const presets = new Map(catalog.map(item => [normalize(item.path), item]));
    const sources = project.lut_sources || [];
    const manual = new Map(sources.filter(item => item.kind === 'timeline').map(item => [normalize(item.path), item]));
    const clipsByMedia = new Map();
    const timeline = new Map();
    for (const clip of project.clips) {
      if (!visual(media.get(clip.media_id))) continue;
      clipsByMedia.set(clip.media_id, (clipsByMedia.get(clip.media_id) || 0) + 1);
      if (!clip.lut_path || (clip.lut_intensity ?? 1) <= 0) continue;
      const path = normalize(clip.lut_path);
      if (!timeline.has(path)) {
        const preset = presets.get(path);
        const item = preset || manual.get(path);
        timeline.set(path, {
          ...item, name: item?.name || clip.lut_path.split(/[\\/]/).pop(),
          kind: 'timeline', path: clip.lut_path, editable: !preset,
          registered: Boolean(item), count: 0,
        });
      }
      timeline.get(path).count++;
    }
    const baked = sources.filter(item => item.kind === 'baked').map(item => ({
      ...item, registered: true, editable: true,
      count: item.media_ids.reduce((sum, id) => sum + (clipsByMedia.get(id) || 0), 0),
    }));
    return [...baked.filter(item => item.count > 0), ...timeline.values()];
  }

  const usage = item => `${item.kind === 'baked' ? '已套進底色素材' : '時間軸 LUT'} · ${item.count} 段`;
  const source = item => item.source || item.author || (item.source_url ? '來源網址已登記' : '來源未登記');
  const credit = item => item.attribution
    ? `${item.attribution} | ${usage(item)}`
    : [`LUT：${item.name} — ${source(item)}`, item.source_url, item.license, usage(item)].filter(Boolean).join(' | ');

  function element(tag, value, className) {
    const node = document.createElement(tag);
    node.textContent = value;
    if (className) node.className = className;
    return node;
  }

  function sourceLink(label, value) {
    try {
      const url = new URL(value);
      if (!['https:', 'http:'].includes(url.protocol) || url.username || url.password) return null;
      const anchor = element('a', label);
      anchor.href = url.href;
      anchor.target = '_blank';
      anchor.rel = 'noopener noreferrer';
      return anchor;
    } catch (_) { return null; }
  }

  window.createProjectLutPanel = ({save, updated, report}) => {
    const list = $('bundled-lut-usage');
    const form = $('lut-source-form');
    const mediaSelect = $('lut-source-media');
    const bakedButton = $('lut-source-add-baked');
    const removeButton = $('lut-source-remove');
    const fields = {
      name: $('lut-source-name'), source: $('lut-source-label'),
      source_url: $('lut-source-url'), license: $('lut-source-license'),
    };
    let current = null, editing = null, saving = false;

    function closeEditor() {
      form.hidden = true;
      editing = null;
    }
    function edit(item, opener) {
      if (saving) return;
      editing = {item, opener};
      for (const [key, input] of Object.entries(fields)) input.value = item[key] || '';
      const baked = item.kind === 'baked';
      $('lut-source-heading').textContent = baked ? '登記已套進底色素材的 LUT' : '登記時間軸 LUT 來源';
      $('lut-source-media-field').hidden = !baked;
      mediaSelect.disabled = !baked;
      mediaSelect.required = baked;
      if (baked) {
        const checked = new Set(item.media_ids || []);
        const choices = new Set([...current.clips.map(clip => clip.media_id), ...checked]);
        mediaSelect.replaceChildren(...current.media.filter(media => visual(media) && choices.has(media.id)).map(
          media => new Option(media.name, media.id, false, checked.has(media.id)),
        ));
      }
      removeButton.hidden = !item.registered;
      form.hidden = false;
      fields.name.focus();
    }

    async function persist(remove) {
      if (saving || !editing) return;
      const {item, opener} = editing;
      const owner = current;
      const draft = {kind: item.kind};
      if (item.kind === 'timeline') draft.path = item.path;
      if (item.id) draft.id = item.id;
      if (!remove) {
        for (const [key, input] of Object.entries(fields)) draft[key] = input.value.trim();
        if (item.kind === 'baked') draft.media_ids = Array.from(mediaSelect.selectedOptions, option => option.value);
      }
      saving = true;
      for (const button of form.querySelectorAll('button')) button.disabled = true;
      try {
        const result = await save(draft, remove, owner);
        if (current !== owner || editing?.opener !== opener) return;
        updated(result);
        report(remove ? '已移除 LUT 來源標註。' : '已儲存 LUT 來源標註。');
        bakedButton.focus();
      } catch (error) {
        if (current === owner && editing?.opener === opener) report(error.message);
      } finally {
        saving = false;
        for (const button of form.querySelectorAll('button')) button.disabled = false;
      }
    }

    bakedButton.onclick = () => edit({kind: 'baked'}, bakedButton);
    $('lut-source-cancel').onclick = () => {
      const opener = editing?.opener;
      closeEditor();
      opener?.focus();
    };
    removeButton.onclick = () => persist(true);
    form.onsubmit = event => { event.preventDefault(); persist(false); };

    return {
      closeEditor,
      credits: (project, catalog) => lutRows(project, catalog).map(credit),
      render(project, catalog) {
        current = project;
        closeEditor();
        list.replaceChildren();
        const rows = lutRows(project, catalog);
        const visualIds = new Set(project.media.filter(visual).map(item => item.id));
        bakedButton.disabled = !project.clips.some(clip => visualIds.has(clip.media_id));
        if (!rows.length) list.append(element('p', '目前這支影片沒有 LUT 使用紀錄。', 'field-hint'));
        for (const item of rows) {
          const row = element('article', '', 'bundled-item');
          row.append(element('strong', item.name), element('p', usage(item), 'bundled-meta'));
          row.append(element('p', [source(item), item.license].filter(Boolean).join(' · '), 'bundled-meta'));
          const links = [sourceLink('素材來源', item.source_url), sourceLink('授權條款', item.license_url)].filter(Boolean);
          if (links.length) {
            const line = element('p', '', 'bundled-links');
            line.append(links[0]);
            if (links.length > 1) line.append(' · ', links[1]);
            row.append(line);
          }
          if (item.editable) {
            const button = element('button', item.registered ? '編輯來源' : '登記來源', 'button subtle');
            button.type = 'button';
            button.onclick = () => edit(item, button);
            row.append(button);
          }
          list.append(row);
        }
      },
    };
  };
})();
