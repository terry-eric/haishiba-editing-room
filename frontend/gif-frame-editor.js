(() => {
  'use strict';

  window.createGifFrameEditor = ({ api, act, project, error, pause, sourceTime }) => {
    const byId = id => document.getElementById(id);
    const dialog = byId('gif-frame-dialog');
    const list = byId('gif-frame-list');
    const delay = byId('gif-frame-delay');
    const preview = byId('gif-frame-preview');
    const insertOptions = byId('gif-frame-image');
    const apply = byId('gif-frame-apply');
    const insert = byId('gif-frame-insert');
    const replace = byId('gif-frame-replace');
    const status = byId('gif-frame-status');
    const total = byId('gif-frame-total');
    const minus = byId('gif-frame-minus');
    const plus = byId('gif-frame-plus');
    const close = byId('gif-frame-close');
    let edit = null;
    const stage=preview.parentElement, box=document.createElement('div'), tools=document.createElement('div');
    stage.before(box);box.append(stage,tools);tools.className='frame-tools';
    tools.innerHTML='<label><input type="checkbox"> 疊影</label><label><input type="checkbox"> 比例線</label><select aria-label="腳步"><option>未標記</option><option>左腳著地</option><option>右腳著地</option><option>騰空</option></select><button type="button">首尾</button><select aria-label="播放速度"><option value="1">1×</option><option value="2">0.5×</option></select><button type="button">循環</button><button type="button">漸快 20%</button><small>腳步標記只存於本機。比例線為等分參考。</small>';
    const [onion,grid,feet,seam,rate,loop,ramp]=tools.querySelectorAll('input,select,button');
    const ghosts=[new Image(),new Image()];
    const marks=document.createElement('div');marks.className='pose-grid';
    for(const img of ghosts){img.className='ghost';img.alt='';stage.append(img)}
    stage.append(marks);
    let playingTimer,labels=new WeakMap();
    function storeKey(){return 'ride-foot-'+edit.projectId+'-'+edit.clipId+'-'+project().clips.find(c=>c.id===edit.clipId)?.media_id}
    function saveFeet(){try{localStorage.setItem(storeKey(),JSON.stringify(edit.frames.map(f=>labels.get(f)||0)))}catch{}}
    function loadFeet(){try{const rows=JSON.parse(localStorage.getItem(storeKey()));if(rows?.length===edit.frames.length)edit.frames.forEach((f,i)=>labels.set(f,rows[i]))}catch{}}
    function stopLoop(){clearTimeout(playingTimer);playingTimer=null;loop.textContent='循環'}
    function guide(){
      if(!edit?.frames)return;
      const n=edit.frames.length,i=edit.selection;
      feet.selectedIndex=labels.get(edit.frames[i])||0;
      marks.hidden=!grid.checked;
      ghosts.forEach((img,k)=>{
        img.hidden=!onion.checked||n<2||(n===2&&k===1);
        if(img.hidden)return;
        const f=edit.frames[(i+(k?1:n-1))%n];
        img.src=f.image_id?'/api/media/'+encodeURIComponent(f.image_id):'/api/gif-frames/'+encodeURIComponent(edit.clipId)+'/'+f.index+'?media='+encodeURIComponent(edit.mediaId)
      });
    }
    onion.onchange=grid.onchange=guide;
    feet.onchange=()=>{if(edit?.frames){labels.set(edit.frames[edit.selection],feet.selectedIndex);if(!edit.dirty)saveFeet()}};
    seam.onclick=()=>{if(edit?.frames){stopLoop();onion.checked=true;select(edit.selection===0?edit.frames.length-1:0)}};
    loop.onclick=()=>{
      if(playingTimer)return stopLoop();
      if(!edit?.frames||edit.busy)return;
      loop.textContent='停止';
      const step=()=>{if(!edit?.frames||edit.busy)return stopLoop();playingTimer=setTimeout(()=>{if(!edit?.frames||edit.busy)return stopLoop();select((edit.selection+1)%edit.frames.length);step()},edit.frames[edit.selection].duration_ms*Number(rate.value))};
      step();
    };
    ramp.onclick=()=>{
      if(!edit?.frames||edit.busy)return;
      stopLoop();edit.frames.forEach((f,i)=>f.duration_ms=Math.max(1,Math.round(f.duration_ms/(1+.2*i/Math.max(1,edit.frames.length-1)))));
      edit.dirty=true;updateList();select(edit.selection)
    };


    function updateList() {
      list.replaceChildren(...edit.frames.map((frame, i) => {
        const suffix = frame.image_id ? ('index' in frame ? '（換圖）' : '（插圖）') : '';
        return new Option(`第 ${i + 1} 格${suffix} · ${Math.round(frame.duration_ms)} 毫秒`, String(i));
      }));
      list.selectedIndex = edit.selection;
    }

    function updateControls() {
      const ready = Boolean(edit?.frames?.length) && !edit.busy;
      for (const element of [list, delay, insertOptions, minus, plus,feet,seam,rate,loop,ramp]) element.disabled = !ready;
      insert.disabled = !ready || !insertOptions.value || edit.frames.length >= 1000;
      replace.disabled = !ready || !insertOptions.value;
      apply.disabled = !ready || !edit.dirty || !delay.checkValidity();
      close.disabled = Boolean(edit?.busy);
    }

    function totals() {
      const ms = edit.frames.reduce((sum, frame) => sum + Math.round(frame.duration_ms), 0);
      total.textContent = `${edit.frames.length} 格 · 素材長度 ${(ms / 1000).toFixed(3)} 秒`;
      updateControls();
    }

    function select(index) {
      edit.selection = index;
      const frame = edit.frames[index];
      list.selectedIndex = index;
      delay.value = Math.round(frame.duration_ms);
      const version = encodeURIComponent(edit.mediaId);
      preview.alt = `第 ${index + 1} 格預覽`;
      preview.src = frame.image_id ? `/api/media/${encodeURIComponent(frame.image_id)}`
        : `/api/gif-frames/${encodeURIComponent(edit.clipId)}/${frame.index}?media=${version}`;
      preview.hidden = false;
      guide();
      totals();
    }

    function setDelay(ms) {
      const frame = edit.frames[edit.selection];
      frame.duration_ms = Math.max(1, Math.min(60000, ms));
      edit.dirty = true;
      delay.value = Math.round(frame.duration_ms);
      const suffix = frame.image_id ? ('index' in frame ? '（換圖）' : '（插圖）') : '';
      list.options[edit.selection].textContent = `第 ${edit.selection + 1} 格${suffix} · ${delay.value} 毫秒`;
      totals();
    }

    async function open(clip) {
      const current = project();
      const opening = edit = {
        clipId: clip.id, mediaId: clip.media_id, projectId: current._project_id, revision: current._revision,
        fps: current.fps, selection: 0, dirty: false, busy: false,
      };
      const time = sourceTime(clip);
      pause();
      list.replaceChildren();
      preview.hidden = true;
      preview.removeAttribute('src');
      delay.value = '';
      total.textContent = '';
      status.textContent = '正在讀取影格…';
      const pictures = current.media.filter(media => media.type === 'image');
      insertOptions.replaceChildren(new Option(pictures.length ? '選擇素材庫的圖片' : '請先匯入圖片至素材庫', ''),
        ...pictures.map(media => new Option(media.name, media.id)));
      updateControls();
      dialog.showModal();
      try {
        const result = await api(`/api/gif-frames/${encodeURIComponent(clip.id)}`);
        if (edit !== opening || !dialog.open) return;
        if (result.media_id !== opening.mediaId) throw Error('片段已變更，請關閉後重新開啟');
        opening.stamp = result.stamp;
        opening.frames = result.delays.map((duration_ms, index) => ({ index, duration_ms })); loadFeet();
        let position = 0;
        const selected = result.delays.findIndex(ms => (position += ms) > time * 1000);
        updateList();
        select(selected < 0 ? opening.frames.length - 1 : selected);
        status.textContent = '';
      } catch (failure) {
        if (edit === opening) status.textContent = failure.message;
      }
    }

    list.onchange = () => select(list.selectedIndex);
    delay.oninput = () => {
      if (delay.checkValidity()) setDelay(Number(delay.value));
      else updateControls();
    };
    minus.onclick = () => setDelay(edit.frames[edit.selection].duration_ms - 1000 / edit.fps);
    plus.onclick = () => setDelay(edit.frames[edit.selection].duration_ms + 1000 / edit.fps);
    insertOptions.onchange = updateControls;
    replace.onclick = () => {
      edit.frames[edit.selection].image_id = insertOptions.value;
      edit.dirty = true;
      updateList();
      select(edit.selection);
      status.textContent = `已替換第 ${edit.selection + 1} 格的圖片`;
    };
    insert.onclick = () => {
      const index = edit.selection + 1;
      edit.frames.splice(index, 0, { image_id: insertOptions.value, duration_ms: 3 * 1000 / edit.fps });
      edit.dirty = true;
      updateList();
      select(index);
      status.textContent = `已在第 ${index + 1} 格插入圖片`;
    };
    apply.onclick = async () => {
      stopLoop();
      edit.busy = true;
      updateControls();
      status.textContent = '正在套用到時間軸…';
      const ok = await act({ action: 'edit_gif', clip_id: edit.clipId, media_id: edit.mediaId,
        project_id: edit.projectId, revision: edit.revision, stamp: edit.stamp,
        frames: edit.frames.map(frame => ({ ...frame, duration_ms: Math.round(frame.duration_ms) })) });
      if (ok) {saveFeet();dialog.close()}
      else {
        edit.busy = false;
        status.textContent = error() || '無法套用逐格編輯';
        updateControls();
      }
    };
    close.onclick = () => dialog.close();
    dialog.addEventListener('cancel', event => { if (edit?.busy) event.preventDefault(); });
    dialog.addEventListener('close', () => { stopLoop();if (!dialog.open) edit = null; });
    return { open };
  };
})();
