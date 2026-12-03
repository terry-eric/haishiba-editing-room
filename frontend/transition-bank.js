(() => {
  const templates = window.ridePresets.filter(p => p.key !== 'action');
  const byId = new Map(templates.map(p => [p.id, p]));
  const $ = id => document.getElementById(id);
  const fields = $('transition-sources');
  let active = null, busy = false, owner = null;
  function list(query) {
    const host = $('library-list');
    const items = templates.filter(p => (p.name + p.group + p.key).toLowerCase().includes(query));
    $('library-count').textContent = items.length + ' / ' + byId.size + ' 個可重用轉場';
    host.replaceChildren();
    for (const p of items) {
      const row = document.createElement('button');
      row.type = 'button';
      row.className = 'button subtle ride-template-item bank-row';
      const small = document.createElement('small');
      small.textContent = p.group;
      row.append(p.name, small);
      row.onclick = () => window.openRidePreset(p.id);
      host.append(row);
    }
    if (!items.length) host.textContent = '找不到符合的轉場';
  }

  function suggest(project, media) {
    const clips = project.clips.filter(c => media.some(m => m.id === c.media_id)).sort((a,b) => a.start-b.start);
    const time = window.bundledEditor.playhead();
    const pairs = [];
    for (let i = 1; i < clips.length; i++) {
      const next = clips[i];
      const prev = clips.slice(0,i).reverse().find(c => c.track === next.track);
      if (prev) pairs.push([prev,next]);
    }
    pairs.sort((a,b) => Math.abs(a[1].start-time)-Math.abs(b[1].start-time));
    if (pairs.length) return pairs[0].map((c,i) => ({id:c.media_id,start:i ? c.in : Math.max(c.in,c.out-1.2)}));
    return media.slice(0,2).map(m => ({id:m.id,start:0}));
  }

  function show(item) {
    const p = byId.get(item?.id);
    active = p;
    fields.replaceChildren();
    fields.hidden = !p;
    if (!p) return;
    const editor = window.bundledEditor, project = editor.getProject();
    owner = project?._project_id;
    const media = (project?.media || []).filter(m => ['video','image'].includes(m.type));
    const defaults = project ? suggest(project,media) : [];
    if (p.component) {
      const raw = document.createElement('button');
      raw.type = 'button'; raw.className = 'button subtle';
      raw.textContent = '加入' + p.component + '素材';
      raw.onclick = () => create(p,true);
      fields.append(raw);
      const note=document.createElement('p');
      note.textContent=p.matte ? '預覽中的白色區域會逐步顯示後鏡頭，可在下方選擇素材並套用。' : p.component==='透明光效'
        ? '透明光效可單獨疊在上層影片軌。'
        : '這是黑白動態遮罩。要看前後畫面的擦拭效果，可用下方的「產生並加入素材庫」。';
      fields.append(note);
    }
    const hint = document.createElement('p');
    hint.textContent = media.length ? '取用原始畫面，置中裁切至專案比例，產生 2.4 秒無聲轉場。' : '匯入影片或圖片後，即可用自己的畫面建立轉場。';
    fields.append(hint);
    if (media.length) {
      ['前鏡頭','後鏡頭',...(p.third ? ['第三鏡頭（選填）'] : [])].forEach((title,i) => {
        const row = document.createElement('div'); row.className = 'bank-source';
        const choice = document.createElement('select');
        choice.setAttribute('aria-label',title);
        if (i === 2) choice.add(new Option('使用前鏡頭局部', ''));
        for (const m of media) choice.add(new Option(m.name,m.id));
        if (defaults[i]) choice.value = defaults[i].id;
        const start = document.createElement('input'); start.type='number'; start.min='0'; start.step='0.01';
        start.value=Number(defaults[i]?.start || 0).toFixed(2); start.setAttribute('aria-label',title+'起點秒數');
        choice.onchange = () => { start.value = '0'; };
        const label=document.createElement('label');label.append(title,choice);
        const offset=document.createElement('label');offset.append('起點（秒）',start);
        row.append(label,offset);fields.append(row);
      });
      const button=document.createElement('button');
      button.type='button';button.className='button primary';button.textContent='產生並加入素材庫';
      if (p.matte) button.textContent='套用遮罩並加入素材庫';
      button.onclick=()=>create(p,false); fields.append(button);
      if (p.matte) {
        const place=document.createElement('button');place.type='button';place.className='button subtle';
        place.textContent='套用遮罩到播放頭上層';place.onclick=()=>create(p,false,true);fields.append(place);
      }
    }
    fields.disabled=busy;
  }

  async function create(p,component,place=false) {
    if (busy || active !== p) return;
    const status=$('ride-template-status');
    const sources = [];
    for (const row of fields.querySelectorAll('.bank-source')) {
      const id=row.querySelector('select').value, input=row.querySelector('input');
      if (!component && id && (!Number.isFinite(input.valueAsNumber) || input.valueAsNumber < 0)) {
        status.textContent='請輸入有效的素材起點';input.focus();return;
      }
      if(id) sources.push({id,start:input.valueAsNumber});
    }
    const position=place ? window.bundledEditor.playhead() : null;
    const projectId=owner;
    busy=true;fields.disabled=true;
    status.textContent='正在產生轉場素材…';
    try {
      const e=window.bundledEditor;
      await e.waitForEdits();
      if (!projectId || projectId !== e.getProject()?._project_id) throw Error('專案已切換，請重新選取轉場');
      const m=await e.makeTransition({key:p.key, component, sources, project_id:projectId,...(place ? {place_at:position} : {})});
      if(active===p)status.textContent=place ? '已加入播放頭上層，可按復原移除。' : '已加入「'+m.name+'」，可在素材庫的「全部」找到。';
    } catch(err) {if(active===p)status.textContent=err.message;}
    finally {busy=false;fields.disabled=false;}
  }
  window.transitionBank={list,show,has:id=>byId.has(id)};
})();
