'use strict';
window.createFootageEventPanel = function ({api, getProject, accept}) {
  const el = id => document.getElementById(id);
  const panel = el('footage-events'), status = el('event-status'), scanButton = el('event-rescan');
  const results = el('event-results'), dialog = el('footage-event-editor'), video = el('screen-video');
  let selection = null, rendered = '', editing = null, seekWhenReady = null;

  function current(view) {
    return view && selection === view && getProject()?._project_id === view.project;
  }
  function mediaOf(view) {
    return current(view) ? getProject().media.find(m => m.id === view.media) : null;
  }
  function message(view, text) {
    if (current(view)) status.textContent = text;
  }
  function timestamp(seconds) {
    const cs = Math.round(seconds * 100);
    return Math.floor(cs / 6000) + ':' + String(Math.floor(cs / 100) % 60).padStart(2,'0') +
      '.' + String(cs % 100).padStart(2,'0');
  }
  function button(label, click) {
    const element = document.createElement('button');
    element.type = 'button'; element.className = 'button subtle'; element.textContent = label;
    element.addEventListener('click', click);
    return element;
  }
  function seek(view, time) {
    if (!current(view)) return;
    if (!video.getAttribute('src') || video.readyState < 1) {
      seekWhenReady = {view,time};
      message(view,'預覽載入後會跳至 ' + timestamp(time));
      return;
    }
    video.pause();
    video.currentTime = time;
    video.scrollIntoView({block:'nearest'});
  }
  video.addEventListener('loadedmetadata', () => {
    const pending = seekWhenReady;
    seekWhenReady = null;
    if (pending) seek(pending.view,pending.time);
  });
  function post(view, action, fields = {}, revision = getProject()?._revision) {
    return api('/api/events', {action,media_id:view.media,project_id:view.project,revision,...fields});
  }
  async function scan(view, force) {
    if (!current(view) || view.scanning) return;
    view.scanning = true; scanButton.disabled = true;
    message(view,'正在檢查素材並尋找事件…');
    try {
      let job = await post(view,'scan', force ? {force:true} : {});
      while (current(view) && job.status === 'running') {
        const progress = Number(job.progress);
        message(view, '自動分析中' + (Number.isFinite(progress) ? ' · ' + Math.round(progress) + '%' : '…'));
        await new Promise(resolve => setTimeout(resolve,800));
        if (!current(view)) return;
        job = await api('/api/events/job/' + encodeURIComponent(job.job_id));
      }
      if (!current(view)) return;
      if (job.status !== 'completed') throw Error(job.error || '分析未完成，可重新分析。');
      const fresh = await api('/api/project');
      if (!current(view) || fresh._project_id !== view.project) return;
      accept(fresh);
      const media = mediaOf(view);
      const count = media?.events?.length || 0;
      const scanInfo = media?.event_scan;
      let summary = count ? '找到 ' + count + ' 個事件' : '分析完成，未找到明顯事件。';
      if (count && scanInfo?.semantic_status === 'observed') {
        summary += ' · AI 已描述 ' + scanInfo.described_count + ' 個';
      } else if (count && ['unavailable','technical_only','disabled'].includes(scanInfo?.semantic_status)) {
        summary += ' · 依畫面與聲音變化標記';
      }
      message(view,summary);
    } catch (err) {
      message(view,'事件分析失敗：' + err.message);
    } finally {
      view.scanning = false;
      if (current(view)) scanButton.disabled = false;
    }
  }
  function edit(view,event) {
    if (!current(view)) return;
    editing = {view, id:event.id, revision:getProject()._revision};
    const duration = mediaOf(view).duration;
    for (const field of ['label','reason','start','time','end']) {
      const input = el('event-' + field);
      input.value = event[field] ?? '';
      if (input.type === 'number') input.max = duration;
    }
    el('event-edit-error').textContent = '';
    dialog.showModal();
  }
  el('event-edit-form').addEventListener('submit', async e => {
    e.preventDefault();
    const draft = editing;
    if (!draft || draft.saving || !current(draft.view)) return;
    const changes = {label:el('event-label').value.trim(), reason:el('event-reason').value.trim()};
    for (const key of ['start','time','end']) changes[key] = el('event-' + key).valueAsNumber;
    if (!changes.label || !(changes.start <= changes.time && changes.time <= changes.end && changes.start < changes.end)) {
      el('event-edit-error').textContent = '請填事件名稱，並讓關鍵時間落在入點與出點之間。'; return;
    }
    draft.saving = true; el('event-save').disabled = true;
    try {
      const response = await post(draft.view,'update',{event_id:draft.id,changes},draft.revision);
      if (!current(draft.view)) return;
      accept(response.project);
      if (editing === draft) dialog.close();
      message(draft.view,'事件已儲存。');
    } catch (err) {
      if (editing === draft) el('event-edit-error').textContent = err.message;
    } finally {
      draft.saving = false; el('event-save').disabled = false;
    }
  });
  el('event-cancel').onclick = () => dialog.close();
  dialog.addEventListener('close',()=>{editing = null;});

  async function appendClip(view,event,control) {
    if (control.disabled || !current(view)) return;
    control.disabled = true;
    try {
      const response = await post(view,'add_clip',{event_id:event.id});
      if (current(view)) {
        accept(response.project);
        message(view,'已將「' + event.label + '」加入時間軸。');
      }
    } catch (err) {
      message(view,err.message);
    } finally {
      control.disabled = false;
    }
  }
  function row(view,event) {
    const item = document.createElement('article'); item.className = 'event-item';
    const thumb = document.createElement('img'); thumb.className = 'event-thumbnail'; thumb.alt = '';
    thumb.loading = 'lazy'; thumb.decoding = 'async';
    thumb.addEventListener('error',()=>{thumb.hidden=true;});
    thumb.src = '/api/media/' + encodeURIComponent(view.media) + '/frame?time=' + encodeURIComponent(event.time);
    const body = document.createElement('div'); body.className = 'event-body';
    const title = document.createElement('h4'); title.textContent = event.label;
    const times = document.createElement('p'); times.className = 'event-times-text';
    times.textContent = '關鍵 ' + timestamp(event.time) + ' · 建議剪 ' + timestamp(event.start) + '–' + timestamp(event.end);
    const reason = document.createElement('p'); reason.textContent = event.reason || '';
    body.append(title,times,reason);
    const actions = document.createElement('div'); actions.className = 'event-actions';
    const add = button('加入時間軸',()=>appendClip(view,event,add));
    actions.append(button('跳到重點',()=>seek(view,event.time)),button('編輯',()=>edit(view,event)),add);
    item.append(thumb,body,actions);
    return item;
  }
  function refresh() {
    const view = selection, media = mediaOf(view);
    if (!media) return;
    const events = media.events || [];
    const search = el('event-filter').value.trim().toLocaleLowerCase();
    const signature = JSON.stringify([search,events]);
    if (signature === rendered) return;
    rendered = signature;
    el('event-filter-label').hidden = !events.length;
    const shown = events.filter(event => (event.label + ' ' + event.reason).toLocaleLowerCase().includes(search));
    results.replaceChildren(...shown.map(event => row(view,event)));
    if (search && !shown.length) results.textContent = '沒有符合的事件。';
  }
  el('event-filter').addEventListener('input',refresh);
  function close() {
    selection = null; seekWhenReady = null; rendered = '';
    panel.hidden = true; status.textContent = ''; el('event-filter').value = ''; results.replaceChildren();
    if (dialog.open) dialog.close();
  }
  scanButton.onclick = () => scan(selection,true);
  function open(media, projectId) {
    if (media.type !== 'video') { close(); return; }
    if (selection?.media === media.id && selection.project === projectId) { refresh(); return; }
    close();
    selection = {project:projectId,media:media.id};
    panel.hidden = false;
    refresh();
    void scan(selection,false);
  }
  return {open,close,refresh};
};
