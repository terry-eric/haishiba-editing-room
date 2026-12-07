const defaultMaster = Object.freeze({brightness:0,contrast:1,saturation:1,hue:0,chroma:0,value:1,lut_path:'',lut_intensity:1,curves:{}});
function masterGains(g) {
  const h=g.hue/60, v=g.value, s=g.chroma;
  return [5,3,1].map(n=>{const k=(n+h)%6;return v*(1-s*Math.max(0,Math.min(k,4-k,1)));});
}
window.createReviewView = function (api) {
  const byId = id => document.getElementById(id);
  const params = new URLSearchParams(location.search);
  const enabled = params.get('view') === 'preview' || (!params.has('view') && params.has('preview'));
  const review = byId('review-view');
  function viewUrl(mode) {
    const url = new URL(location.href);
    url.searchParams.set('view', mode);
    url.searchParams.set('preview', api.time().toFixed(3));
    if (api.project()) url.searchParams.set('project', api.project()._project_id);
    return url;
  }
  byId('review-open').onclick = () => { location.assign(viewUrl('preview')); };
  if (!enabled) return { frame: clip => clip };

  document.body.classList.add('review-mode');
  review.hidden = false;
  byId('review-return').onclick = () => { location.assign(viewUrl('edit')); };
  const rotationControls = byId('review-output-direction');
  const rotation = byId('review-output-rotation');
  const angleEntry = byId('review-output-angle');
  let savingRotation = false, rotationDraft = null, lastFrame = '';
  const matchesProject = project => !params.has('project') || params.get('project') === project?._project_id;
  function showRotation(project) {
    const supported = api.canRotate();
    rotationControls.disabled = !supported || !project || !matchesProject(project) || savingRotation;
    const angle = supported ? rotationDraft ?? project?.output_rotation ?? 0 : 0;
    if (Number(rotation.value) !== angle) rotation.value = angle;
    if ((document.activeElement !== angleEntry || savingRotation) && Number(angleEntry.value) !== angle) {
      angleEntry.value = angle;
    }
    if (!project) return;
    const key = [project.width, project.height, angle].join('/');
    if (lastFrame === key) return;
    lastFrame = key;
    review.classList.toggle('review-output-rotated', angle !== 0);
    if (!angle) return;
    const radians = Math.abs(angle) * Math.PI / 180;
    const cosine = Math.abs(Math.cos(radians)), sine = Math.sin(radians);
    const ratio = project.width / project.height;
    const horizontal = cosine + sine / ratio, vertical = sine + cosine / ratio;
    review.style.setProperty('--output-angle', angle + 'deg');
    review.style.setProperty('--output-source-width', 'min(' + 100 / horizontal + 'cqw,' + 100 / vertical + 'cqh)');
    review.style.setProperty('--output-source-height', 'min(' + 100 / (horizontal * ratio) + 'cqw,' + 100 / (vertical * ratio) + 'cqh)');
  }
  async function saveRotation(angle) {
    const project = api.project();
    if (!project || !matchesProject(project) || !api.canRotate() || savingRotation) return;
    rotationDraft = angle;
    savingRotation = true;
    api.pause();
    api.repaint();
    try {
      if (angle !== (project.output_rotation ?? 0)) await api.saveRotation(angle);
    } finally {
      rotationDraft = null;
      savingRotation = false;
      angleEntry.value = api.project()?.output_rotation ?? 0;
      api.repaint();
    }
  }
  rotation.oninput = () => {
    rotationDraft = rotation.valueAsNumber;
    api.pause();
    api.repaint();
  };
  rotation.onchange = () => saveRotation(rotation.valueAsNumber);
  rotation.onpointercancel = () => {
    rotationDraft = null;
    api.repaint();
  };
  angleEntry.onchange = () => {
    if (!angleEntry.value || !angleEntry.validity.valid) {
      angleEntry.value = api.project()?.output_rotation ?? 0;
      return;
    }
    return saveRotation(angleEntry.valueAsNumber);
  };
  for (const button of rotationControls.querySelectorAll('[data-angle]')) {
    button.onclick = () => saveRotation(Number(button.dataset.angle));
  }
  byId('review-player').prepend(byId('shared-preview'));
  const fields=byId('review-fields'), seek=byId('review-seek'), filter=byId('review-filter');
  const pad=byId('master-pad'), cursor=byId('master-cursor'), status=byId('review-status');
  const ranges=[...fields.querySelectorAll('input[type=range]')];
  let owner=null, draft=null, saving=false, lastCatalog=null, lastPath=null;
  function current(){return {...defaultMaster,...api.project()?.global_grade,...draft};}
  function trial(changes){api.pause(); draft={...draft,...changes}; api.repaint();}
  async function save(changes){
    if(!api.project() || saving)return;
    const savedOwner=owner;
    saving=true;fields.disabled=true;status.textContent='儲存中…';
    try{const ok=await api.save(changes);
      if(owner===savedOwner)status.textContent=ok?'全片調色已儲存':'調色未儲存，請再試一次';
    } finally { draft=null;saving=false;api.repaint(); }
  }
  const renderCurves=toneCurves.editor(fields.querySelector('.tone-curves'),{
    trial,save,cancel(){draft=null;api.repaint();}
  });
  seek.oninput=()=>api.seek(Number(seek.value));
  for(const input of ranges){
    input.onpointerdown=api.pause;
    input.oninput=()=>trial({[input.name]:Number(input.value)});
    input.onchange=()=>save({[input.name]:Number(input.value)});
    input.onpointercancel=()=>{draft=null;api.repaint();};
  }
  function position(e){
    const box=pad.getBoundingClientRect(), clamp=x=>Math.max(0,Math.min(1,x));
    return {chroma:clamp((e.clientX-box.left)/box.width),value:1-clamp((e.clientY-box.top)/box.height)};
  }
  pad.onpointerdown=e=>{if(saving||!e.isPrimary)return;e.preventDefault();pad.focus();pad.setPointerCapture(e.pointerId);trial(position(e));};
  pad.onpointermove=e=>{if(pad.hasPointerCapture(e.pointerId))trial(position(e));};
  pad.onpointerup=e=>{if(pad.hasPointerCapture(e.pointerId)){pad.releasePointerCapture(e.pointerId);const pos=position(e);trial(pos);save(pos);}};
  pad.onpointercancel=()=>{draft=null;api.repaint();};
  pad.onkeydown=e=>{
    const g=current(), step=e.shiftKey?.1:.01, p={chroma:g.chroma,value:g.value};
    if(e.key==='ArrowLeft')p.chroma-=step;else if(e.key==='ArrowRight')p.chroma+=step;
    else if(e.key==='ArrowDown')p.value-=step;else if(e.key==='ArrowUp')p.value+=step;else return;
    e.preventDefault();p.chroma=Math.max(0,Math.min(1,p.chroma));p.value=Math.max(0,Math.min(1,p.value));trial(p);save(p);
  };
  filter.onpointerdown=api.pause;
  filter.onchange=()=>{api.pause(); save({lut_path:filter.value});};
  byId('master-reset').onclick=()=>{api.pause();save({...defaultMaster});};
  let uiKey='';
  return { grade:current, frame(clip){
    const p=api.project();if(!p)return clip;
    if(owner!==p._project_id){owner=p._project_id;draft=null;status.textContent='';uiKey='';}
    review.style.setProperty('--film-ratio',p.width/p.height);
    showRotation(p);
    seek.max=api.duration();seek.value=api.time();
    const mismatched=params.has('project') && params.get('project')!==p._project_id;
    fields.disabled=saving||mismatched;
    if(mismatched)status.textContent='目前專案與預覽連結不同，請回剪輯室開啟目標專案。';
    const g=current(),catalog=api.presets();
    if(catalog!==lastCatalog||lastPath!==g.lut_path){
      const opts=[new Option('原色（無全片濾鏡）','')], groups=new Map();
      for(const x of [...catalog].sort((a,b)=>Number(!!b.personal)-Number(!!a.personal))){
        const label=x.group||x.author||'內建';
        if(!groups.has(label)){const group=document.createElement('optgroup');group.label=label;groups.set(label,group);opts.push(group);}
        groups.get(label).append(new Option(x.name,x.path));
      }
      if(g.lut_path&&!catalog.some(x=>x.path===g.lut_path))opts.push(new Option(g.lut_path.split(/[\\/]/).pop(),g.lut_path));
      filter.replaceChildren(...opts);filter.value=g.lut_path;lastCatalog=catalog;lastPath=g.lut_path;
    }
    renderCurves(g.curves);
    const key=JSON.stringify(g);
    if(key!==uiKey){
      for(const input of ranges){
        input.value=g[input.name];
        input.nextElementSibling.value=input.name==='hue'?Math.round(g.hue)+'°':Math.round(g[input.name]*100)+'%';
        if(input.name==='lut_intensity')input.disabled=!g.lut_path;
      }
      pad.style.setProperty('--hue',g.hue);
      cursor.style.left=g.chroma*100+'%';cursor.style.top=(1-g.value)*100+'%';
      byId('master-readout').textContent='彩度 '+Math.round(g.chroma*100)+'% · 明度 '+Math.round(g.value*100)+'%';
      uiKey=key;
    }
    return clip;
  }};
};
