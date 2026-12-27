(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const stage = $('preview-stage'), image = $('preview-image'), audio = $('preview-audio');
  let video=$('preview-video');
  let reviewView = null;
  let project = null, selected = null, playhead = 0, playing = false, timer = null;
  let cuePreviewEnd = null;
  let capabilityChecked=false;
  const editorCapabilities={portrait_reframe:false,continuous_review:false,caption_binding:false,speech_captions:false,quality_check:false,media_tags:false,public_assets:false,beat_markers:false,output_rotation:false,text_animation:false,text_styles:false};
  function hasSavedReframe(){return !!project?.clips?.some(c=>Number(c.reframe_x||0)!==0||Number(c.reframe_y||0)!==0)}
  function updateCapabilityWarning(){const warning=$('feature-compat-warning');if(!capabilityChecked){warning.hidden=false;warning.textContent='正在檢查本機服務版本…';return}warning.hidden=editorCapabilities.portrait_reframe&&editorCapabilities.continuous_review&&editorCapabilities.caption_binding&&editorCapabilities.speech_captions&&editorCapabilities.quality_check&&editorCapabilities.media_tags;if(!warning.hidden)warning.textContent='本機服務尚未載入最新版功能。請重新啟動本機服務並重新整理頁面。'+(!editorCapabilities.portrait_reframe&&hasSavedReframe()?' 目前專案含新版畫面位移，為避免匯出失準，請先重啟再匯出。':'')}
  // Mask the project canvas after compositing, matching a centred 9:16 cover export.
  const cropGuide=document.createElement('div');cropGuide.className='portrait-crop-guide';cropGuide.hidden=true;cropGuide.setAttribute('aria-hidden','true');stage.append(cropGuide);
  const cropToggle=document.createElement('button');cropToggle.type='button';cropToggle.hidden=true;cropToggle.className='button subtle portrait-preview-toggle';cropToggle.textContent='9:16 裁切預覽';cropToggle.setAttribute('aria-pressed','false');cropToggle.title='顯示置中裁切後的畫面與字幕；匯出時請選 9:16 和填滿畫面';$('shared-preview').querySelector('.section-bar').append(cropToggle);
  let portraitPreview=false;
  function updateCropGuide(){if(!project)return;cropGuide.hidden=!portraitPreview;cropToggle.setAttribute('aria-pressed',String(portraitPreview));if(!portraitPreview)return;const w=Number(project.width),h=Number(project.height),cw=Math.min(1,h*9/(16*w)),ch=Math.min(1,w*16/(9*h));cropGuide.style.left=`${(1-cw)*50}%`;cropGuide.style.top=`${(1-ch)*50}%`;cropGuide.style.width=`${cw*100}%`;cropGuide.style.height=`${ch*100}%`}
  cropToggle.addEventListener('click',()=>{portraitPreview=!portraitPreview;updateCropGuide()});
  // Source screening keeps its native controls and shows a separate, local canvas.
  // This is a centre crop of the source, not the composed project's export.
  const sourceView=document.querySelector('.source-view'), sourceViewer=sourceView.querySelector('.source-viewer');
  const sourceToolbar=document.createElement('div');sourceToolbar.className='source-portrait-toolbar';sourceToolbar.hidden=true;
  const sourceToggle=document.createElement('button');sourceToggle.type='button';sourceToggle.className='button subtle';sourceToggle.textContent='原片 9:16 預覽';sourceToggle.setAttribute('aria-pressed','false');sourceToolbar.append(sourceToggle);
  const sourceHelp=document.createElement('span');sourceHelp.textContent='只看原片中心裁切，不改素材；實際匯出請看時間軸預覽。';sourceToolbar.append(sourceHelp);sourceView.insertBefore(sourceToolbar,sourceViewer);
  const sourcePreviews=document.createElement('div');sourcePreviews.className='source-previews';sourceView.insertBefore(sourcePreviews,sourceViewer);sourcePreviews.append(sourceViewer);
  const sourcePortrait=document.createElement('div');sourcePortrait.className='source-portrait-preview';sourcePortrait.hidden=true;
  const sourceCanvas=document.createElement('canvas');sourceCanvas.width=270;sourceCanvas.height=480;sourceCanvas.setAttribute('aria-label','原始素材中心直式裁切預覽');sourcePortrait.append(sourceCanvas);sourcePreviews.append(sourcePortrait);
  let sourcePortraitOn=false, sourcePortraitAnimation=0,sourcePortraitValid=false;
  function updateSourcePortrait(){cancelAnimationFrame(sourcePortraitAnimation);sourcePortraitAnimation=0;const v=$('screen-video'),img=$('screen-image'),media=v.style.display==='block'?v:img.style.display==='block'?img:null;sourcePortrait.hidden=!sourcePortraitOn||!media;sourceToggle.setAttribute('aria-pressed',String(sourcePortraitOn));if(sourcePortrait.hidden)return;const w=media===v?v.videoWidth:img.naturalWidth,h=media===v?v.videoHeight:img.naturalHeight;if(sourcePortraitValid&&w&&h&&(media!==v||v.readyState>=2)){const cw=Math.min(w,h*9/16),ch=Math.min(h,w*16/9);try{sourceCanvas.getContext('2d').drawImage(media,(w-cw)/2,(h-ch)/2,cw,ch,0,0,sourceCanvas.width,sourceCanvas.height)}catch(_){}}if(media===v&&!v.paused&&!v.ended)sourcePortraitAnimation=requestAnimationFrame(updateSourcePortrait)}
  sourceToggle.addEventListener('click',()=>{sourcePortraitOn=!sourcePortraitOn;updateSourcePortrait()});
  for(const event of ['seeked','play','pause','ended'])$('screen-video').addEventListener(event,updateSourcePortrait);
  $('screen-video').addEventListener('loadeddata',()=>{sourcePortraitValid=true;updateSourcePortrait()});
  $('screen-image').addEventListener('load',()=>{sourcePortraitValid=true;updateSourcePortrait()});
  let filter = 'all', pixelsPerSecond = 18, lastTick = 0, currentVideo = '', currentAudio = '', currentVideoClip = '', currentAudioClip = '', pendingActions = 0, dragging = false, waitingForPreview = false;
  // A project name being typed is a local draft until a successful server save.
  // Do not replace it during unrelated project updates or incoming MCP edits.
  let nameDirty = false, nameSave = null;
  const proxies = new Map(), lutCache = new Map(), loadedFonts = new Map();
  const proxyGpuStorageKey='editor-preview-proxy-gpu';
  let proxyGpuPreference=false;
  try{proxyGpuPreference=localStorage.getItem(proxyGpuStorageKey)==='true'}catch(_){}
  function saveProxyGpuPreference(value){proxyGpuPreference=!!value;try{localStorage.setItem(proxyGpuStorageKey,String(proxyGpuPreference));return true}catch(_){return false}}
  let fonts = [{id:'msjh',label:'微軟正黑體'}], usedFontIds = [], lutPresets = [], lutRenderer = null;
  const lutCanvas = $('preview-lut');
  // The outgoing layer is a separate media element: browser preview composites
  // both frames instead of fading through black during a dissolve.
  const dissolveVideo=document.createElement('video'), dissolveImage=document.createElement('img'), dissolveCanvas=document.createElement('canvas');
  dissolveVideo.playsInline=true;dissolveVideo.style.display='none';dissolveImage.style.display='none';
  stage.prepend(dissolveVideo,dissolveImage,dissolveCanvas);
  let dissolveSource='',dissolveClip='',dissolvePrevious=null;
  let dissolveLutRenderer=null;try{dissolveLutRenderer=window.createLutPreview(dissolveCanvas)}catch(_){}
  try { lutRenderer = window.createLutPreview(lutCanvas); } catch (_) { lutRenderer = null; }
  function loadFont(id){ if(loadedFonts.has(id)) return; loadedFonts.set(id,'loading'); if(typeof FontFace==='undefined'){loadedFonts.set(id,'failed');return} try{const face=new FontFace(`LocalFont_${id}`, `url(/api/font/${encodeURIComponent(id)})`);face.load().then(f=>{document.fonts.add(f);loadedFonts.set(id,'ready');renderPreview()}).catch(()=>{loadedFonts.set(id,'failed')})}catch(_){loadedFonts.set(id,'failed')} }
  function drawColor(renderer,source,clip){
    const strength=Number(clip.lut_intensity??1);
    const usesLut=clip.lut_path&&strength>0;
    const master=reviewView?.grade?.() ?? {...defaultMaster,...project?.global_grade};
    const hasMasterLut=!!(master.lut_path && master.lut_intensity);
    const masterOn=toneCurves.active(master.curves)||hasMasterLut||master.value!==1||master.chroma!==0||master.brightness!==0||master.contrast!==1||master.saturation!==1;
    if(!usesLut&&!masterOn)return false;
    let masterCube=null;
    if(hasMasterLut){
      const cacheKey='master|'+project._project_id+'|'+master.lut_path;
      if(!lutCache.has(cacheKey)){
        lutCache.set(cacheKey,{status:'loading'});
        const query=new URLSearchParams({project:project._project_id, path:master.lut_path});
        api('/api/master-lut?'+query).then(cube=>{lutCache.set(cacheKey,{status:'ready',cube});renderPreview();})
          .catch(()=>{
            if(project?._project_id===query.get('project') && project.global_grade?.lut_path===query.get('path')){
              lutCache.set(cacheKey,{status:'failed'});
            }else{lutCache.delete(cacheKey);}
            renderPreview();
          });
      }
      if(lutCache.get(cacheKey)?.status==='failed')return '全片 LUT 預覽失敗（請檢查 LUT 路徑）';
      masterCube=lutCache.get(cacheKey)?.cube;
      if(!masterCube)return '正在載入全片濾鏡…';
    }
    if(!renderer)return '調色預覽不可用（匯出仍會套用）';
    const key=usesLut?requestLut(clip):'';
    const entry=usesLut?lutCache.get(key):null;
    if(usesLut&&entry?.status==='failed')return 'LUT 預覽失敗（請檢查 LUT 路徑）';
    if(usesLut&&entry?.status!=='ready')return '正在載入 LUT 預覽…';
    if(source.tagName==='VIDEO'?source.readyState<2:!source.complete||!source.naturalWidth)return false;
    try{return renderer.draw(source,entry?.cube??null,key,usesLut?strength:0,clip,master,masterCube)}
    catch(_){return '調色預覽不可用（匯出仍會套用）'}
  }
  function requestLut(clip){const key=`${clip.id}|${clip.lut_path}`;if(lutCache.has(key))return key;lutCache.set(key,{status:'loading'});api(`/api/lut/${encodeURIComponent(clip.id)}`).then(data=>{lutCache.set(key,{status:'ready',cube:data});renderPreview()}).catch(e=>{lutCache.set(key,{status:'failed',error:e.message});renderPreview()});return key}

  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const isDarkText = color => {const rgb=(color||'#ffffff').replace('#','').match(/[0-9a-f]{2}/gi)?.map(v=>parseInt(v,16))||[255,255,255];return rgb[0]*.2126+rgb[1]*.7152+rgb[2]*.0722<128};
  const fmt = s => { s = Math.max(0,Number(s)||0); const m=Math.floor(s/60), sec=(s%60).toFixed(1).padStart(4,'0'); return `${String(m).padStart(2,'0')}:${sec}`; };
  const mFor = id => project?.media.find(m => m.id === id);
  function curveSegmentDuration(a,b){const dt=b.time-a.time,k=(b.speed-a.speed)/dt;return Math.abs(k)<1e-10?dt/a.speed:Math.log(b.speed/a.speed)/k}
  function curveOffset(points,elapsed){let acc=0;for(let i=1;i<points.length;i++){const a=points[i-1],b=points[i],d=curveSegmentDuration(a,b),k=(b.speed-a.speed)/(b.time-a.time);if(elapsed<=acc+d){const t=Math.max(0,elapsed-acc);return a.time+(Math.abs(k)<1e-10?t*a.speed:a.speed*Math.expm1(k*t)/k)}acc+=d}return points.at(-1).time}
  const durationOf = c => c.playback_mode==='freeze' ? Number(c.freeze_duration??2) : c.speed_curve?.length ? c.speed_curve.slice(1).reduce((v,b,i)=>v+curveSegmentDuration(c.speed_curve[i],b),0) : Math.max(0,(c.out-c.in)/(Number(c.speed)||1));
  const sourceAt = (c,elapsed) => c.playback_mode==='freeze' ? c.in : c.playback_mode==='reverse' ? Math.max(c.in,c.out-elapsed*(Number(c.speed)||1)-.04) : c.speed_curve?.length ? c.in+curveOffset(c.speed_curve,elapsed) : c.in+elapsed*(Number(c.speed)||1);
  function rateAt(c,elapsed){const pts=c.speed_curve||[];if(!pts.length)return Number(c.speed)||1;const t=sourceAt(c,elapsed)-c.in;for(let i=1;i<pts.length;i++){const a=pts[i-1],b=pts[i];if(t<=b.time)return a.speed+(b.speed-a.speed)*(t-a.time)/(b.time-a.time)}return pts.at(-1).speed}
  function keyframeAt(clip,time){const ks=clip?.keyframes||[];if(!ks.length)return{x:0,y:0,opacity:1};if(time<=ks[0].time)return ks[0];for(let i=1;i<ks.length;i++){if(time<=ks[i].time){const a=ks[i-1],b=ks[i],t=(time-a.time)/(b.time-a.time);return{x:a.x+(b.x-a.x)*t,y:a.y+(b.y-a.y)*t,zoom:(a.zoom??1)+((b.zoom??1)-(a.zoom??1))*t,opacity:a.opacity+(b.opacity-a.opacity)*t}}}return ks.at(-1)}
  function previewFrameAt(clip,time){const k=keyframeAt(clip,time);return {...k,x:Number(k.x||0)+(editorCapabilities.portrait_reframe?Number(clip?.reframe_x||0):0),y:Number(k.y||0)+(editorCapabilities.portrait_reframe?Number(clip?.reframe_y||0):0)}}
  const fadeFactor = (elapsed, duration, fadeIn, fadeOut) => Math.min(1, fadeIn > 0 ? Math.max(0, elapsed / fadeIn) : 1, fadeOut > 0 ? Math.max(0, (duration - elapsed) / fadeOut) : 1);
  const soloSelect=$('preview-audio-solo');
  let soloOwner=null;
  function allowsPreviewTrack(track){return !soloSelect?.value||Number(soloSelect.value)===(track??0)}
  function renderSoloTracks(){
    if(!soloSelect)return;
    const same=soloOwner===project?._project_id;
    const wanted=same?soloSelect.value:'';
    soloOwner=project?._project_id;
    const tracks=new Map();
    for(const clip of project?.clips??[]){
      const media=mFor(clip.media_id);
      if(!media?.has_audio||clip.volume===0||clip.playback_mode==='freeze')continue;
      const names=tracks.get(clip.track)||new Set();
      names.add(media.name);tracks.set(clip.track,names);
    }
    soloSelect.replaceChildren(new Option('全部音軌',''));
    for(const [track,names] of [...tracks].sort(([a],[b])=>a-b)){
      soloSelect.add(new Option('軌 '+track+' · '+(names.size===1?[...names][0]:names.size+' 個素材'),track));
    }
    if(wanted&&tracks.has(Number(wanted)))soloSelect.value=wanted;
    soloSelect.disabled=tracks.size===0;
  }
  if(soloSelect)soloSelect.onchange=()=>renderPreview();
  const audioFeatures=window.createAudioFeatures ? window.createAudioFeatures({getProject:()=>project,sourceAt,rateAt,durationOf,fadeFactor,allowsTrack:allowsPreviewTrack,onWaveReady:()=>{if(project&&!dragging)renderTimeline()}}) : {drawWaveform(){},synchronize(){},pauseAll(){},reset(){},attachSeparation(){}};
  const allDuration = () => Math.max(0, Number(project?.duration)||0, ...(project?.clips||[]).map(c=>c.start+durationOf(c)), ...(project?.texts||[]).filter(t=>!t.binding_hidden).map(t=>t.start+t.duration));
  const notify = (message, error=false) => { $('notice').textContent=message;$('workspace-notice').textContent=message; $('notice').classList.toggle('error',error);$('workspace-notice').classList.toggle('error',error); clearTimeout(notify.timer); notify.timer=setTimeout(()=>{$('notice').textContent='';$('workspace-notice').textContent=''},6500); };
  async function api(path, body) {
    const guarded=body !== undefined && ['/api/project-workspace','/api/action','/api/import','/api/transition-assets','/api/ride-templates/import','/api/projects','/api/project-file','/api/pick-project-file','/api/subtitles','/api/export','/api/audio/separate','/api/audio/add-stem','/api/media/import-folder','/api/media/screen','/api/media/analyze','/api/media/analysis/save','/api/checkpoints','/api/studio','/api/public-assets/download','/api/transcription','/api/transcription/apply','/api/quality-check'].includes(path) && project?{project_id:project._project_id,revision:project._revision,...body}:body;
    const opts=body === undefined ? {} : {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(guarded)};
    const response=await fetch(path,opts); let data={}; try{data=await response.json()}catch(_){throw Error('無法讀取伺服器回應')}
    if(response.status===409){try{const fresh=await fetch('/api/project');if(fresh.ok){project=await fresh.json();selected=null;pause();render()}}catch(_){}throw Error(path==='/api/public-assets/download'&&typeof data.error==='string'?data.error:'專案已由其他操作更新，已重新載入，請再試一次。')}
    if(!response.ok || data.error) throw Error(typeof data.error==='string'?data.error:(data.detail||'操作失敗'));
    return data;
  }
  function saveStatus(message, error=false){const label=$('save-state');label.textContent=message;label.classList.toggle('error',error);}
  // Mutations must use the revision returned by the preceding mutation. Keep
  // inspector inputs mounted while requests are in flight so typing is not lost.
  let actionQueue=Promise.resolve(true), queuedActions=0, actionFailures=0, lastActionError='';
  function act(body) {
    const owner=project?._project_id; pendingActions++; queuedActions++;
    const run=async()=>{try{
      if(project?._project_id!==owner)throw Error('專案已切換，修改未儲存');
      const result=await api('/api/action',{...body,_source:'ui'});project=result.project;lastActionError='';render();saveStatus(nameDirty?'名稱尚未儲存':'已自動儲存');return true;
    }catch(e){actionFailures++;lastActionError=e.message;notify(e.message,true);render();return false}
    finally{pendingActions--;queuedActions--;if(!queuedActions&&project)renderInspector()}};
    const result=actionQueue.then(run,run);actionQueue=result;return result;
  }
  const gifSheetButton = $('gif-sheet-open');
  let gifSheetMaker;
  function updateGifSheetButton() {
    if (!gifSheetButton) return;
    const media = project?._project_id === screenProjectId ? mFor(screenMediaId) : null;
    gifSheetButton.hidden = !editorCapabilities.gif_sheet_creation || media?.type !== 'image';
  }
  if (gifSheetButton) {
    const sourceImage = $('screen-image');
    for (const event of ['load', 'error']) sourceImage.addEventListener(event, () => gifSheetMaker?.refresh());
    gifSheetButton.onclick = async () => {
      const media = mFor(screenMediaId);
      if (!media || media.type !== 'image') return;
      if (screenDirty && !await saveScreen()) return;
      const version = {project_id: project._project_id, revision: project._revision};
      try {
        if (!gifSheetMaker) {
          const {createGifSheetMaker} = await import('/gif-sheet-maker.js?v=1');
          gifSheetMaker = createGifSheetMaker({act, error: () => lastActionError, notify});
        }
        if (screenMediaId === media.id && project?._project_id === version.project_id)
          gifSheetMaker.open(media, version, sourceImage);
      } catch (failure) {
        notify(failure.message, true);
      }
    };
  }
  function inspectorHasFocus(){const root=$('inspector-content'),active=document.activeElement;return !!(active&&typeof root.contains==='function'&&root.contains(active)&&active.matches?.('input, select, textarea'))}
  const gifFrameEditor = window.createGifFrameEditor?.({
    api, act, project: () => project, error: () => lastActionError, pause,
    sourceTime: clip => sourceAt(clip, Math.max(0, Math.min(durationOf(clip), playhead - clip.start))),
  });
  function blurInspector(){if(inspectorHasFocus())document.activeElement.blur()}

  function render() { if(!project)return; qualityTools?.refresh(); eventReview.refresh(); if(!nameDirty)$('project-name').value=project.name; $('project-format').textContent=`${project.width} × ${project.height} · ${project.fps} FPS`; $('undo').disabled=!project._can_undo; $('redo').disabled=!project._can_redo; stage.style.aspectRatio=`${project.width} / ${project.height}`; updateCropGuide(); renderLibrary(); renderTimeline(); renderSoloTracks(); renderInspector(); renderColorClips(); textTrack.render(); renderPreview(); if(analysisOwner&&!analysisUnsaved&&!analysisRunning&&!analysisSaveBusy&&analysisOwner.projectId===project._project_id){const saved=mFor(analysisOwner.mediaId)?.analysis||null;if(saved!==analysisResult){analysisResult=saved;analysisFresh=saved?'checking':null;if(saved)void checkAnalysisFreshness(analysisOwner,saved,analysisToken)}renderAnalysis()}if(checkpointCompared&&(checkpointCompared.projectId!==project._project_id||checkpointCompared.revision!==project._revision))invalidateCheckpointComparison('專案已有新修改，請重新比較。'); }
  async function commitProjectName(announce=false){
    if(!project){notify('無法連線本機服務，尚未儲存',true);return false}
    if(nameSave){const ok=await nameSave;if(!ok)return false;return nameDirty?commitProjectName(announce):true}
    const input=$('project-name'), name=input.value.trim();
    if(!name || name.length>100){nameDirty=true;saveStatus('名稱未儲存',true);notify(!name?'請輸入專案名稱':'專案名稱最多 100 字',true);input.focus();return false}
    if(!nameDirty && name===project.name){saveStatus('已自動儲存');if(announce)notify('專案已儲存');return true}
    if(name===project.name){nameDirty=false;input.value=project.name;saveStatus('已自動儲存');if(announce)notify('專案已儲存');return true}
    const expectedProject=project._project_id;
    saveStatus('正在儲存名稱…');pendingActions++;
    nameSave=(async()=>{try{
      const result=await api('/api/action',{action:'settings',name});
      if(project._project_id!==expectedProject || result.project._project_id!==expectedProject)throw Error('專案已切換，名稱未儲存');
      project=result.project;
      if(input.value.trim()===name){nameDirty=false;input.value=project.name}
      render();saveStatus(nameDirty?'名稱尚未儲存':'已自動儲存');return true;
    }catch(e){nameDirty=true;saveStatus('名稱未儲存',true);notify(e.message,true);return false}finally{pendingActions--}})();
    const ok=await nameSave;nameSave=null;
    if(ok&&nameDirty)return commitProjectName(announce);
    if(ok&&announce)notify('專案已儲存');
    return ok;
  }
  const thumbCache=new Map();let thumbActive=0,screenMediaId=null,screenGeneration=0,screenDirty=false,screenProjectId=null,screenSaving=null,screenVersion=0,activeWorkspace='edit';
  let analysisOwner=null,analysisJobId=null,analysisResult=null,analysisUnsaved=false,analysisRunning=false,analysisToken=0,analysisSaveBusy=false,analysisFresh=null;
  let continuousReview=null;
  const eventReview = window.createFootageEventPanel({
    api,
    getProject: () => project,
    prepare: async () => {
      if (queuedActions && !await actionQueue) return false;
      return !screenDirty || await saveScreen();
    },
    accept: fresh => {
      if (fresh._project_id === project?._project_id && fresh._revision >= project._revision) {
        project = fresh;
        render();
      }
    },
  });
  let checkpointProjectId=null,checkpointCompared=null,checkpointDeleteTarget=null,checkpointCatalog=[],checkpointBusy=false,checkpointSequence=0;
  const screenData=m=>({verdict:'unmarked',rating:0,source_in:0,source_out:Number(m.duration)||0,note:'',tags:[],...m.screening});
  function requestThumb(m){
    if(m.type==='audio'||thumbCache.has(m.id))return;
    thumbCache.set(m.id,{status:'queued'});pumpThumbs();
  }
  function pumpThumbs(){
    for(const [id,item] of thumbCache){if(thumbActive>=3)break;if(item.status!=='queued')continue;item.status='loading';thumbActive++;
      (async()=>{for(let attempts=0;attempts<100;attempts++){
        const r=await fetch(`/api/media/${encodeURIComponent(id)}/thumbnail`);
        if(r.status===202){await new Promise(resolve=>setTimeout(resolve,2000));continue}
        if(!r.ok||!(r.headers.get('content-type')||'').startsWith('image/'))throw Error('thumbnail');
        item.url=URL.createObjectURL(await r.blob());item.status='ready';return;
      }throw Error('thumbnail timeout')})().catch(()=>{item.status='failed'}).finally(()=>{thumbActive--;if(project)renderLibrary();pumpThumbs()});
    }
  }
  function mediaTimestamp(media){
    for(const value of [media.captured_at,media.modified_at]){
      if(!value)continue;
      // EXIF dates use colons in the date portion; video dates usually use ISO.
      const normalized=String(value).trim().replace(/^(\d{4}):(\d{2}):(\d{2})[ T]/,'$1-$2-$3T');
      const timestamp=Date.parse(normalized);
      if(Number.isFinite(timestamp))return timestamp;
    }
    return null;
  }
  function mediaTags(m){const tags=screenData(m).tags;return Array.isArray(tags)?tags.filter(t=>typeof t==='string'):[]}
  function effectiveMediaTags(m){return [...new Set([...mediaTags(m),...(m.editorial?[m.editorial.status,...m.editorial.tags]:[])])];}
  function parseMediaTags(value){const seen=new Set(),out=[];for(const part of value.split(/\r?\n/)){const t=part.trim();if(!t)continue;if(/[\x00-\x1f\x7f]/.test(t)||Array.from(t).length>40)throw Error('每個分類須為 1 至 40 字，且不能包含控制字元。');const key=t.toLocaleLowerCase();if(!seen.has(key)){seen.add(key);out.push(t)}}if(out.length>20)throw Error('每個素材最多 20 個分類標籤。');return out}
  function refreshTagChoices(){const select=$('library-tags'),selected=select.value;const unique=new Map();for(const m of project.media)for(const tag of effectiveMediaTags(m)){const key=tag.toLocaleLowerCase();if(!unique.has(key))unique.set(key,tag)}const options=[...unique.values()].sort((a,b)=>a.localeCompare(b,'zh-Hant'));const signature=JSON.stringify(options);if(select.dataset.tagsSignature===signature)return;select.dataset.tagsSignature=signature;select.replaceChildren();for(const [value,label] of [['__all','全部分類'],['__none','未分類'],...options.map(t=>['tag:'+t,t])]){const option=document.createElement('option');option.value=value;option.textContent=label;select.append(option)}select.value=[...select.options].some(o=>o.value===selected)?selected:'__all'}
  function renderLibrary(){
    if(filter==='transition' && window.transitionBank){window.transitionBank.list($('library-search').value.trim().toLowerCase());return}
    refreshTagChoices();const list=$('library-list'), q=$('library-search').value.trim().toLocaleLowerCase(), verdict=$('library-verdict').value, sort=$('library-sort').value, tag=$('library-tags').value;
    const items=project.media.filter(m=>{const tags=effectiveMediaTags(m);return (filter==='all'||m.type===filter)&&(!q||String(m.name).toLocaleLowerCase().includes(q)||tags.some(t=>t.toLocaleLowerCase().includes(q)))&&(verdict==='all'||screenData(m).verdict===verdict)&&(tag==='__all'||(tag==='__none'?!tags.length:tags.some(t=>t.toLocaleLowerCase()===tag.slice(4).toLocaleLowerCase()))) });
    if(sort==='name')items.sort((a,b)=>a.name.localeCompare(b.name,'zh-Hant'));
    if(sort==='duration')items.sort((a,b)=>(Number(b.duration)||0)-(Number(a.duration)||0));
    if(sort==='rating')items.sort((a,b)=>screenData(b).rating-screenData(a).rating);
    if(sort==='captured')items.sort((a,b)=>(mediaTimestamp(b)??-Infinity)-(mediaTimestamp(a)??-Infinity));
    $('library-count').textContent=`${items.length} / ${project.media.length} 個素材`;list.replaceChildren();
    if(!items.length){list.innerHTML='<div class="empty-library"><strong>沒有符合的素材</strong>匯入本機素材或調整搜尋條件。</div>';return}
    for(const m of items){requestThumb(m);const card=document.createElement('div');card.className=`media-card${m.id===screenMediaId&&activeWorkspace==='media'?' selected':''}`;const info=screenData(m),thumb=thumbCache.get(m.id),mark=info.verdict==='favorite'?'喜愛':info.verdict==='reject'?'略過':'未標記';
      const tags=effectiveMediaTags(m);
      const preview=thumb?.status==='ready'?`<img src="${esc(thumb.url)}" alt="">`:(m.type==='audio'?'♫':'▶');
      card.innerHTML=`<button type="button" class="media-thumb media-review" aria-label="檢視 ${esc(m.name)}">${preview}</button><div class="media-info"><button type="button" class="media-name media-review-name" title="${esc(m.name)}">${esc(m.name)}</button><div class="media-detail">${m.type==='video'?'影片':m.type==='audio'?'音訊':'圖片'} · ${fmt(m.duration)}</div><div class="media-detail">${mark}${info.rating?` · ${'★'.repeat(info.rating)}`:''}</div>${tags.length?`<div class="media-detail media-tags">${esc(tags.join(' · '))}</div>`:''}</div><button type="button" class="media-add" aria-label="加入 ${esc(m.name)} 至時間軸" title="加入時間軸">＋</button>`;
      card.querySelector('.media-review').onclick=()=>openScreen(m);card.querySelector('.media-review-name').onclick=()=>openScreen(m);card.querySelector('.media-add').onclick=()=>addMedia(m);list.append(card)
    }
  }
  async function addMedia(m){if(screenDirty&&!await saveScreen())return; m=mFor(m.id);if(!m)return;const start=m.type==='audio'?playhead:Math.max(0,...project.clips.filter(c=>mFor(c.media_id)?.type!=='audio').map(c=>c.start+durationOf(c)));const info=screenData(m);const bounds=m.type==='image'?{}:{in:info.source_in,out:info.source_out};if(await act({action:'add_clip',media_id:m.id,start,...bounds})){notify('已加入時間軸');$('screen-state').textContent='已加入時間軸';}}
  function screenChanged(){screenDirty=true;screenVersion++;$('screen-state').textContent='修改尚未儲存'}
  function stopSource(){screenGeneration++;$('screen-video').pause();$('screen-audio').pause();cancelAnimationFrame(sourcePortraitAnimation);sourcePortraitAnimation=0}
  function clearScreen(){eventReview.close();stopSource();resetAnalysis(null);screenDirty=false;screenMediaId=null;screenProjectId=null;continuousReview?.reset();$('screen-content').hidden=true;$('screen-empty').hidden=false;$('screen-name').textContent='素材篩選';$('screen-state').textContent='選取素材開始';$('screen-error').textContent=''}
  function syncScreenFields(){if(!screenMediaId||screenDirty)return;const m=mFor(screenMediaId);if(!m){clearScreen();return}const info=screenData(m);$('screen-name').textContent=m.name;$('screen-in').value=info.source_in;$('screen-out').value=info.source_out;$('screen-verdict').value=info.verdict;$('screen-rating').value=info.rating;$('screen-tags').value=mediaTags(m).join('\n');$('screen-note').value=info.note||''}
  async function switchWorkspace(next){
    if(next===activeWorkspace)return true;
    blurInspector();
    if(queuedActions&&!await actionQueue)return false;
    if(screenDirty&&!await saveScreen())return false;
    pause();stopSource();activeWorkspace=next;
    if(next==='color'){$('color-upper').append($('shared-preview'),$('shared-inspector'));$('color-workspace').append($('shared-timeline'))}
    else{$('edit-upper').append($('shared-preview'),$('shared-inspector'));$('edit-workspace').append($('shared-timeline'))}
    $('edit-workspace').hidden=next!=='edit';$('media-workspace').hidden=next!=='media';$('color-workspace').hidden=next!=='color';
    (next==='media'?$('media-workspace'):$('edit-upper')).prepend($('shared-library'));
    for(const name of ['media','edit','color']){$(`workspace-${name}`).classList.toggle('active',name===next);$(`workspace-${name}`).setAttribute('aria-pressed',String(name===next))}
    $('inspector-heading').textContent=next==='color'?'調色與特效':'屬性';
    if(project){renderLibrary();renderColorClips();renderInspector();if(next!=='media'){renderTimeline();renderPreview();requestAnimationFrame(()=>{if(activeWorkspace===next)renderPreview()})}}return true;
  }
  $('workspace-media').onclick=()=>switchWorkspace('media');$('workspace-edit').onclick=()=>switchWorkspace('edit');$('workspace-color').onclick=()=>switchWorkspace('color');
  async function openScreen(m){
    if(analysisRunning&&analysisOwner&&m.id!==analysisOwner.mediaId){setAnalysisStatus('請等本機分析完成，或按「放棄等待」後再切換素材。',true);notify('請等本機分析完成或放棄等待',true);return}
    if(analysisSaveBusy&&analysisOwner&&m.id!==analysisOwner.mediaId){setAnalysisStatus('候選正在儲存，完成後即可切換素材。',true);return}
    if(analysisUnsaved&&analysisOwner&&m.id!==analysisOwner.mediaId){setAnalysisStatus('請先儲存或放棄本次候選，再切換素材。',true);notify('請先儲存或放棄未儲存的候選',true);return}
    if(screenDirty&&m.id!==screenMediaId&&!await saveScreen())return;
    if(!await switchWorkspace('media'))return;
    m=mFor(m.id);if(!m)return;
    if(m.id===screenMediaId&&screenDirty)return;
    if(!analysisOwner||analysisOwner.mediaId!==m.id||analysisOwner.projectId!==project._project_id)resetAnalysis(m);
    const gen=++screenGeneration;screenMediaId=m.id;screenProjectId=project._project_id;screenDirty=false;const info=screenData(m),v=$('screen-video'),a=$('screen-audio'),img=$('screen-image');
    sourcePortraitValid=false;sourceCanvas.getContext('2d').clearRect(0,0,sourceCanvas.width,sourceCanvas.height);v.pause();a.pause();v.removeAttribute('src');a.removeAttribute('src');img.removeAttribute('src');v.style.display=m.type==='video'?'block':'none';a.style.display=m.type==='audio'?'block':'none';img.style.display=m.type==='image'?'block':'none';sourceToggle.disabled=m.type==='audio';updateSourcePortrait();
    $('screen-empty').hidden=true;$('screen-content').hidden=false;$('screen-state').textContent='已儲存';$('screen-name').textContent=m.name;$('screen-in').value=info.source_in;$('screen-out').value=info.source_out;$('screen-verdict').value=info.verdict;$('screen-rating').value=info.rating;$('screen-tags').value=mediaTags(m).join('\n');$('screen-note').value=info.note||'';$('screen-error').textContent='';$('screen-preview-status').textContent='';continuousReview?.reset();eventReview.open(m,project._project_id);renderLibrary();
    for(const id of ['screen-in','screen-out','screen-set-in','screen-set-out'])$(id).disabled=m.type==='image';
    updateGifSheetButton();
    if(m.type==='image'){img.src=`/api/media/${encodeURIComponent(m.id)}`;return}
    let url=`/api/media/${encodeURIComponent(m.id)}`;
    if(window.ridePreviewSource(m)==='preparing'){
      $('screen-preview-status').textContent=previewStatus(m,'preparing');
      try {
        let result=await api('/api/proxy',{media_id:m.id,gpu_processing:proxyGpuPreference});
        while(result.status==='running'){
          await new Promise(resolve=>setTimeout(resolve,1000));
          if(gen!==screenGeneration)return;
          result=await api('/api/proxy/'+encodeURIComponent(m.id));
        }
        if(gen!==screenGeneration)return;
        if(result.status!=='ready')throw Error(result.error||'無法建立預覽');
        url='/api/preview/'+encodeURIComponent(m.id);
        $('screen-preview-status').textContent=previewStatus(m,'proxy');
      } catch(e) {
        if(gen!==screenGeneration)return;
        const fallback=window.ridePreviewSource(m,'failed');
        $('screen-preview-status').textContent=previewStatus(m,fallback);
        if(fallback==='unavailable')return;
      }
    }
    if(gen!==screenGeneration)return;const player=m.type==='audio'?a:v;player.src=url;player.load();
  }
  for(const id of ['library-search','library-verdict','library-sort','library-tags'])$(id).addEventListener(id==='library-search'?'input':'change',()=>{if(project)renderLibrary()});
  for(const id of ['screen-in','screen-out','screen-verdict','screen-rating','screen-note','screen-tags'])$(id).addEventListener(id==='screen-verdict'||id==='screen-rating'?'change':'input',screenChanged);
  for(const [id,target] of [['screen-set-in','screen-in'],['screen-set-out','screen-out']])$(id).onclick=()=>{const m=mFor(screenMediaId),player=m?.type==='audio'?$('screen-audio'):$('screen-video');$(target).value=Number(player.currentTime||0).toFixed(2);screenChanged()};
  async function saveScreen(){
    if(screenSaving)return await screenSaving;
    if(!screenMediaId)return true;
    if(!capabilityChecked){$('screen-error').textContent='正在確認本機服務版本，請稍後再儲存。';return false}
    if(project?._project_id!==screenProjectId){$('screen-error').textContent='專案已切換，這些修改尚未儲存；可還原修改後再繼續。';return false}
    const m=mFor(screenMediaId);if(!m){$('screen-error').textContent='找不到素材，這些修改尚未儲存。';return false}
    if(!editorCapabilities.media_tags&&mediaTags(m).length){$('screen-error').textContent='此素材已有分類標籤；請先重新啟動新版服務，以免舊版儲存時遺失分類。';return false}
    const start=Number($('screen-in').value),end=Number($('screen-out').value);if(m.type!=='image'&&(!$('screen-in').value.trim()||!$('screen-out').value.trim()||!Number.isFinite(start)||!Number.isFinite(end)||start<0||end-start<.05||end>m.duration)){ $('screen-error').textContent='請確認入點、出點在素材長度內，且入出點至少相隔 0.05 秒。';return false}
    const changes={verdict:$('screen-verdict').value,rating:Number($('screen-rating').value),note:$('screen-note').value},version=screenVersion;if(editorCapabilities.media_tags){try{changes.tags=parseMediaTags($('screen-tags').value)}catch(e){$('screen-error').textContent=e.message;return false}}if(m.type!=='image'){changes.source_in=start;changes.source_out=end} $('screen-save').disabled=true;$('screen-reset').disabled=true;pendingActions++;
    screenSaving=(async()=>{try{const result=await api('/api/media/screen',{media_id:m.id,changes});project=result.project;screenDirty=version!==screenVersion;if(!screenDirty)syncScreenFields();$('screen-state').textContent=screenDirty?'修改尚未儲存':'已儲存';$('screen-error').textContent=screenDirty?'儲存期間有新的修改，請再次儲存。':'';render();return !screenDirty}catch(e){$('screen-error').textContent=e.message;$('screen-state').textContent='修改尚未儲存';return false}finally{pendingActions--;$('screen-save').disabled=false;$('screen-reset').disabled=false}})();
    const saved=await screenSaving;screenSaving=null;return saved;
  }
  $('screen-save').onclick=async()=>{if(await saveScreen())notify('素材標記已儲存')};
  $('screen-reset').onclick=()=>{const m=project?._project_id===screenProjectId?mFor(screenMediaId):null;screenDirty=false;if(m)void openScreen(m);else clearScreen()};
  $('screen-add').onclick=()=>{const m=mFor(screenMediaId);if(m)void addMedia(m)};
  // Analysis jobs are read-only until the explicit save operation. Keep their
  // results bound to both project and asset; stale polls can never update the
  // newly selected source or write candidates to a different project.
  function analysisMatches(owner){return !!owner&&owner.projectId===project?._project_id&&owner.projectId===screenProjectId&&owner.mediaId===screenMediaId&&!!mFor(owner.mediaId)}
  function setAnalysisStatus(message,error=false){$('analysis-status').textContent=message;$('analysis-status').classList.toggle('error',error)}
  function resetAnalysis(m){
    analysisToken++;analysisRunning=false;analysisSaveBusy=false;analysisJobId=null;analysisUnsaved=false;analysisResult=m?.analysis||null;
    analysisOwner=m?{projectId:project?._project_id,mediaId:m.id}:null;
    analysisFresh=analysisResult?'checking':null;$('analysis-descriptions').checked=false;renderAnalysis();
    if(analysisResult)void checkAnalysisFreshness(analysisOwner,analysisResult,analysisToken);
  }
  async function checkAnalysisFreshness(owner,result,token){
    try{const details=await api(`/api/media/${encodeURIComponent(owner.mediaId)}/details`);if(token!==analysisToken||!analysisMatches(owner)||analysisResult!==result||analysisUnsaved)return;analysisFresh=details.analysis_fresh===true?'fresh':'stale'}
    catch(_){if(token!==analysisToken||!analysisMatches(owner)||analysisResult!==result||analysisUnsaved)return;analysisFresh='stale'}
    renderAnalysis();
  }
  function renderAnalysis(){
    const m=analysisOwner&&analysisOwner.projectId===project?._project_id?mFor(analysisOwner.mediaId):null;
    const videoSource=m?.type==='video';
    $('analysis-start').disabled=!videoSource||analysisRunning||analysisSaveBusy||analysisUnsaved;
    $('analysis-save').disabled=!analysisUnsaved||analysisRunning||analysisSaveBusy||!analysisJobId;
    $('analysis-discard').hidden=(!analysisUnsaved&&!analysisRunning)||analysisSaveBusy;
    $('analysis-discard').textContent=analysisRunning?'放棄等待':'放棄本次結果';
    $('analysis-descriptions').disabled=!videoSource||analysisRunning||analysisSaveBusy;
    const list=$('analysis-list'),warning=$('analysis-warning');list.replaceChildren();warning.hidden=true;warning.textContent='';
    if(!videoSource){setAnalysisStatus(m?'本機候選分析目前支援影片。':'選取影片後可開始分析。');return}
    if(!analysisResult){if(!analysisRunning)setAnalysisStatus('尚無已儲存的分析；可分析這支影片。');return}
    const all=Array.isArray(analysisResult.candidates)?analysisResult.candidates:[];
    const candidates=all.filter(c=>Number.isFinite(Number(c.start))&&Number.isFinite(Number(c.end))&&Number(c.start)>=0&&Number(c.end)>Number(c.start)&&Number(c.end)<=Number(m.duration)+.01);
    const failed=Array.isArray(analysisResult.errors)?analysisResult.errors:[];
    if(!analysisRunning)setAnalysisStatus(analysisUnsaved?`已找到 ${candidates.length} 個候選；尚未儲存，離開素材前請儲存或放棄。`:`已儲存 ${candidates.length} 個候選${analysisResult.using_proxy?'（使用本機代理分析）':''}；來源檔變更後請重新分析。`);
    const warnings=[];
    if(!analysisUnsaved&&analysisFresh==='checking')warnings.push('正在確認素材是否與已儲存的分析一致…');
    if(!analysisUnsaved&&analysisFresh==='stale')warnings.push('素材已變更或無法確認，請重新分析。');
    if(failed.length)warnings.push(`成功 ${all.length} 個時間窗，失敗 ${failed.length} 個：${failed.slice(0,3).map(e=>String(e?.error||e)).join('；')}${failed.length>3?'（僅顯示前 3 筆）':''}`);
    if(analysisResult.vision_error)warnings.push(`本機視覺描述未完成：${String(analysisResult.vision_error)}`);
    if(analysisResult.descriptions_requested&&!analysisResult.vision_error&&!all.some(c=>c.description))warnings.push('已要求本機視覺描述，但模型沒有回傳任何描述。');
    if(warnings.length){warning.hidden=false;warning.textContent=warnings.join('\n')}
    if(!candidates.length){const empty=document.createElement('p');empty.className='field-hint';empty.textContent='沒有可用候選；可重新分析或檢查素材。';list.append(empty);return}
    const resultAtRender=analysisResult,ownerAtRender=analysisOwner;
    for(const c of candidates){
      const start=Number(c.start),end=Number(c.end),score=Number(c.score),row=document.createElement('article');row.className='analysis-candidate';
      row.innerHTML=`<header><span>${fmt(start)} – ${fmt(end)}</span>${Number.isFinite(score)?`<span>指標 ${Math.round(score)}/100</span>`:''}</header><p>${esc(c.reason||'依抽樣畫面指標挑選，請自行預覽確認。')}</p>${c.description?`<p class="analysis-description">本機模型：${esc(c.description)}</p>`:''}<div class="analysis-candidate-actions"><button type="button" class="button subtle analysis-preview">預覽這段</button><button type="button" class="button subtle analysis-use">選為入出點</button><button type="button" class="button subtle analysis-add">加入時間軸</button></div>`;
      row.querySelector('.analysis-preview').onclick=()=>{if(!analysisMatches(ownerAtRender)||analysisResult!==resultAtRender)return;const player=$('screen-video');try{player.currentTime=start;player.play().catch(()=>{})}catch(e){setAnalysisStatus('無法跳到候選畫面，請等待預覽載入。',true)}};
      row.querySelector('.analysis-use').onclick=()=>{if(!analysisMatches(ownerAtRender)||analysisResult!==resultAtRender)return;$('screen-in').value=start.toFixed(2);$('screen-out').value=end.toFixed(2);screenChanged();setAnalysisStatus('已選為目前入出點；請儲存標記。')};
      row.querySelector('.analysis-add').onclick=()=>{if(analysisResult===resultAtRender)void addAnalysisCandidate(start,end,ownerAtRender)};
      list.append(row);
    }
  }
  async function addAnalysisCandidate(sourceIn,sourceOut,owner){
    if(!analysisMatches(owner))return;if(screenDirty&&!await saveScreen())return;if(!analysisMatches(owner))return;
    const m=mFor(owner.mediaId),start=Math.max(0,...project.clips.filter(c=>mFor(c.media_id)?.type!=='audio').map(c=>c.start+durationOf(c)));
    if(await act({action:'add_clip',media_id:m.id,start,in:sourceIn,out:sourceOut})){notify('候選片段已加入時間軸');$('screen-state').textContent='候選片段已加入時間軸'}
  }
  async function pollAnalysis(jobId,owner,token){
    if(token!==analysisToken||!analysisMatches(owner))return;
    try{
      const job=await api(`/api/media/analysis/${encodeURIComponent(jobId)}`);
      if(token!==analysisToken||!analysisMatches(owner))return;
      if(job.media_id!==owner.mediaId||job.project_id!==owner.projectId)throw Error('分析結果不屬於目前素材，已停止顯示。');
      if(job.status==='running'||job.status==='queued'){
        const progress=Number(job.progress);setAnalysisStatus(`正在本機分析${Number.isFinite(progress)?` · ${Math.max(0,Math.min(100,Math.round(progress)))}%`:''}…`);
        setTimeout(()=>void pollAnalysis(jobId,owner,token),1200);return;
      }
      analysisRunning=false;
      if(job.status!=='completed'||!job.result||job.result.media_id!==owner.mediaId||!Array.isArray(job.result.candidates))throw Error(job.error||'分析未完成或結果格式不正確。');
      analysisResult=job.result;analysisFresh=null;analysisJobId=jobId;analysisUnsaved=true;renderAnalysis();
    }catch(e){if(token!==analysisToken||!analysisMatches(owner))return;analysisRunning=false;analysisResult=mFor(owner.mediaId)?.analysis||null;renderAnalysis();setAnalysisStatus(e.message,true)}
  }
  $('analysis-start').onclick=async()=>{
    const owner=analysisOwner;if(!analysisMatches(owner)||mFor(owner.mediaId)?.type!=='video'||analysisRunning||analysisSaveBusy||analysisUnsaved)return;
    if(screenDirty&&!await saveScreen())return;if(!analysisMatches(owner))return;
    const token=++analysisToken;analysisRunning=true;analysisResult=null;analysisJobId=null;renderAnalysis();setAnalysisStatus('正在啟動本機分析…');pendingActions++;
    try{
      const result=await api('/api/media/analyze',{media_id:owner.mediaId,include_descriptions:!!$('analysis-descriptions').checked});
      if(token!==analysisToken||!analysisMatches(owner))return;
      if(!result.job_id)throw Error('未取得分析工作編號。');
      analysisJobId=result.job_id;void pollAnalysis(result.job_id,owner,token);
    }catch(e){if(token===analysisToken&&analysisMatches(owner)){analysisRunning=false;analysisResult=mFor(owner.mediaId)?.analysis||null;renderAnalysis();setAnalysisStatus(e.message,true)}}finally{pendingActions--}
  };
  $('analysis-save').onclick=async()=>{
    const owner=analysisOwner,jobId=analysisJobId;if(!analysisMatches(owner)||!analysisUnsaved||analysisSaveBusy||!jobId)return;
    if(screenDirty&&!await saveScreen())return;if(!analysisMatches(owner))return;
    analysisSaveBusy=true;renderAnalysis();setAnalysisStatus('正在儲存候選…');pendingActions++;let failure='';
    try{
      const result=await api('/api/media/analysis/save',{media_id:owner.mediaId,job_id:jobId});
      if(!analysisMatches(owner))return;
      if(result.project?._project_id!==owner.projectId)throw Error('專案已切換，候選未更新。');
      project=result.project;analysisResult=result.media?.analysis||analysisResult;analysisUnsaved=false;analysisJobId=null;analysisFresh='checking';void checkAnalysisFreshness(owner,analysisResult,analysisToken);render();notify('候選片段已儲存');
    }catch(e){failure=e.message}finally{pendingActions--;analysisSaveBusy=false;if(analysisMatches(owner)){renderAnalysis();if(failure)setAnalysisStatus(failure,true)}else if(analysisOwner===owner&&failure){setAnalysisStatus('專案或素材已變更，候選尚未儲存；請放棄本次結果或回到原專案重試。',true)}}
  };
  $('analysis-discard').onclick=()=>{if((!analysisUnsaved&&!analysisRunning)||analysisSaveBusy)return;const wasRunning=analysisRunning,m=analysisOwner&&mFor(analysisOwner.mediaId);analysisToken++;analysisRunning=false;analysisJobId=null;analysisUnsaved=false;analysisResult=m?.analysis||null;analysisFresh=analysisResult?'checking':null;if(analysisResult)void checkAnalysisFreshness(analysisOwner,analysisResult,analysisToken);renderAnalysis();setAnalysisStatus(wasRunning?'已放棄等待；本機背景分析仍可能繼續執行。':'已放棄這次未儲存的候選。')};
  window.addEventListener('beforeunload',event=>{if(analysisUnsaved||analysisRunning||analysisSaveBusy||screenDirty||nameDirty||textTrack.hasDrafts()||projectWorkspaceUI.isSaving()){event.preventDefault();event.returnValue=''}});
  $('folder-open').onclick=()=>{$('folder-status').textContent='';$('folder-dialog').showModal()};
  $('folder-browse').onclick=async()=>{try{const r=await api('/api/pick-folder',{initial_path:$('folder-path').value.trim(),purpose:'media'});if(!r.cancelled&&r.path)$('folder-path').value=r.path}catch(e){$('folder-status').textContent=e.message}};
  $('folder-submit').onclick=async()=>{const path=$('folder-path').value.trim();if(!path){$('folder-status').textContent='請選擇資料夾';return}$('folder-submit').disabled=true;$('folder-browse').disabled=true;$('folder-status').textContent='正在讀取本機資料夾…';pendingActions++;
    try{const r=await api('/api/media/import-folder',{path});project=r.project;render();r.errors?.length?$('folder-status').textContent=`已匯入 ${r.imported} 個，略過 ${r.skipped?.length||0} 個；${r.errors.length} 個失敗：${r.errors.slice(0,3).map(x=>`${x.path}：${x.error}`).join('；')}${r.errors.length>3?'（僅顯示前 3 筆）':''}`:($('folder-dialog').close(),notify(`已匯入 ${r.imported} 個素材${r.skipped?.length?`，略過 ${r.skipped.length} 個`:''}`))}catch(e){$('folder-status').textContent=e.message}finally{pendingActions--;$('folder-submit').disabled=false;$('folder-browse').disabled=false}
  };
  function renderColorClips(){
    const list=$('color-clip-list');list.replaceChildren();if(!project)return;
    const clips=project.clips.filter(c=>['video','image'].includes(mFor(c.media_id)?.type)).slice().sort((a,b)=>a.start-b.start||((a.track??0)-(b.track??0)));
    if(!clips.length){const empty=document.createElement('p');empty.className='color-empty';empty.textContent='時間軸還沒有影片或圖片。請先到「剪輯」加入素材。';list.append(empty);return}
    for(const c of clips){const media=mFor(c.media_id),button=document.createElement('button');button.type='button';button.className='color-clip'+(selected?.kind==='clip'&&selected.id===c.id?' selected':'');button.setAttribute('aria-pressed',String(selected?.kind==='clip'&&selected.id===c.id));button.innerHTML=`<strong>${esc(media.name)}</strong><span>${fmt(c.start)} · ${fmt(durationOf(c))}</span>`;button.onclick=()=>{pause();selected={kind:'clip',id:c.id};playhead=Math.max(0,Math.min(allDuration(),c.start+Math.min(.05,durationOf(c)/2)));renderTimeline();renderColorClips();renderInspector();renderPreview()};list.append(button)}
  }
  function renderTimeline(){const duration=allDuration();$('timeline-duration').textContent=fmt(duration);$('timeline-canvas').style.width=`${Math.max(800,(duration+10)*pixelsPerSecond)}px`;const ruler=$('ruler');ruler.replaceChildren();const step=pixelsPerSecond>=36?5:10;for(let t=0;t<=Math.max(duration+10,800/pixelsPerSecond);t+=step){const mark=document.createElement('div');mark.className='ruler-mark';mark.style.left=`${t*pixelsPerSecond}px`;mark.textContent=fmt(t);ruler.append(mark)}beatTools.render();for(const id of ['video-track','audio-track','text-track'])$(id).replaceChildren();for(const c of project.clips){const m=mFor(c.media_id);if(!m)continue;const track=m.type==='audio'?'audio':'video';makeClip(track,c,`${m.type==='audio'?'♫':'▶'} ${m.name}`,durationOf(c),c.start,'clip')}for(const t of project.texts.filter(t=>!t.binding_hidden))makeClip('text',t,`T ${t.needs_review?'⚠ ':''}${t.text}`,t.duration,t.start,'text');$('zoom-label').textContent=`${Math.round(pixelsPerSecond/18*100)}%`;positionPlayhead()}
  function makeClip(track,item,label,duration,start,kind){const element=document.createElement('div');element.className=`clip ${track} ${selected?.kind===kind&&selected?.id===item.id?'selected':''}`;element.style.left=`${start*pixelsPerSecond}px`;element.style.width=`${Math.max(5,duration*pixelsPerSecond)}px`;element.title=`${label}\n開始 ${fmt(start)} · 長度 ${fmt(duration)}`;element.innerHTML=`<div class="clip-name">${esc(label)}</div><div class="clip-detail">${fmt(duration)}</div>`;element.addEventListener('pointerdown',e=>{if(e.button!==0)return;e.stopPropagation();dragging=true;blurInspector();selected={kind,id:item.id};renderInspector();if(kind==='text')textTrack.select(item.id,false);renderColorClips();document.querySelectorAll('.clip.selected').forEach(n=>n.classList.remove('selected'));element.classList.add('selected');const originX=e.clientX,original=start;let moved=false;element.setPointerCapture(e.pointerId);element.addEventListener('pointermove',move);element.addEventListener('pointerup',up,{once:true});element.addEventListener('pointercancel',()=>{dragging=false;renderTimeline()},{once:true});function move(ev){if(Math.abs(ev.clientX-originX)>3)moved=true;if(moved)element.style.left=`${nextStart(ev)*pixelsPerSecond}px`}function nextStart(ev){
      const desired=Math.max(0,Math.round((original+(ev.clientX-originX)/pixelsPerSecond)*100)/100);
      return kind==='clip'?beatTools.nearest(desired,duration):desired;
    }async function up(ev){dragging=false;element.removeEventListener('pointermove',move);if(moved){const next=nextStart(ev);await act(kind==='clip'?{action:'update_clip',clip_id:item.id,changes:{start:next}}:{action:'update_text',text_id:item.id,changes:{start:next}})}else{playhead=Math.max(0,Math.min(allDuration(),original));positionPlayhead();renderPreview()}}});$(`${track}-track`).append(element);if(kind==='clip')audioFeatures.drawWaveform(element,mFor(item.media_id),item)}
  function field(label,key,value,type='number',extra=''){return `<div class="field"><label for="prop-${key}">${label}</label><input id="prop-${key}" data-key="${key}" type="${type}" value="${esc(value)}" ${extra}></div>`}
  function lutPresetOptions(path){
    const options=[];
    const groups=new Map();
    for(const preset of lutPresets){
      const option=`<option value="${esc(preset.path)}" ${preset.path===path?'selected':''}>${esc(preset.name)}</option>`;
      if(!preset.group){
        options.push(option);
        continue;
      }
      if(!groups.has(preset.group))groups.set(preset.group,[]);
      groups.get(preset.group).push(option);
    }
    for(const [group,items] of groups)options.push(`<optgroup label="${esc(group)}">${items.join('')}</optgroup>`);
    return options.join('');
  }
  function renderColorInspector(root,item,media){
    if(!media||!['video','image'].includes(media.type)){
      root.innerHTML='<div class="inspector-empty"><span>◐</span><strong>選取影片或圖片</strong><p>音訊和文字沒有畫面調色控制。請選左側清單或時間軸中的影片或圖片。</p></div>';return;
    }
    const path=item.lut_path||'',opts=lutPresetOptions(path);
    root.innerHTML=`<div class="inspector-title">${esc(media.name)}</div><div class="field-heading">LUT 調色</div><div class="field"><label for="lut-preset">調色預設</label><select id="lut-preset"><option value="">無 LUT</option>${opts}<option value="__custom" ${path&&!lutPresets.some(p=>p.path===path)?'selected':''}>自訂 .cube</option></select></div>${field('本機 .cube 路徑','lut_path',path,'text','placeholder="輸入完整路徑，留空移除"')}${field('強度（0–1）','lut_intensity',item.lut_intensity??1,'number','min="0" max="1" step="0.05"')}<p class="field-hint">LUT 的 WebGL 預覽是 8 位元近似值；匯出使用原始 LUT。</p><div class="field-heading">基本調色</div><div class="field-row">${field('亮度（-1 至 1）','brightness',item.brightness??0,'number','min="-1" max="1" step="0.05"')}${field('對比（0–3）','contrast',item.contrast??1,'number','min="0" max="3" step="0.05"')}</div>${field('飽和度（0–3）','saturation',item.saturation??1,'number','min="0" max="3" step="0.05"')}<p class="field-hint">瀏覽器預覽為近似值，請以匯出結果確認。</p><div class="field-heading">畫面淡入／淡出黑場</div><div class="field-row">${field('淡入（秒）','video_fade_in',item.video_fade_in??0,'number','min="0" step="0.1"')}${field('淡出（秒）','video_fade_out',item.video_fade_out??0,'number','min="0" step="0.1"')}</div>${media.type==='video'?`<div class="field-heading">交叉溶接</div>${field('片頭溶接（秒）','transition_in',item.transition_in??0,'number','min="0" step="0.1"')}<p class="field-hint">需與同軌前一片段重疊至少所設定的秒數；聲音會同步交叉淡化。</p>`:''}<p class="field-hint">此頁提供現有畫面效果；模糊、發光和遮罩尚未提供。</p>`;
    root.querySelectorAll('[data-key]').forEach(input=>input.addEventListener('change',async()=>{const value=input.type==='number'?Number(input.value):input.value;if(input.type==='number'&&!Number.isFinite(value)){notify('請輸入有效數字',true);renderInspector();return}await act({action:'update_clip',clip_id:item.id,changes:{[input.dataset.key]:value}})}));
    const preset=root.querySelector('#lut-preset');if(preset)preset.addEventListener('change',async()=>{if(preset.value==='__custom'){root.querySelector('#prop-lut_path').focus();return}await act({action:'update_clip',clip_id:item.id,changes:{lut_path:preset.value}})});
  }
  const replaceDialog=$('replace-clip-dialog'), replaceMedia=$('replace-clip-media');
  const replaceStart=$('replace-clip-start'), replaceStatus=$('replace-clip-status');
  const replaceSubmit=$('replace-clip-submit'), replaceCancel=$('replace-clip-cancel');
  let replaceTarget=null;
  function showReplacementRange() {
    const target=mFor(replaceMedia.value);
    const latest=target && replaceTarget ? target.duration-replaceTarget.sourceLength : -1;
    replaceStart.disabled=!target;
    replaceSubmit.disabled=latest < -1e-7;
    replaceStart.max=String(Math.max(0, latest));
    replaceStatus.textContent=target && replaceSubmit.disabled ? '新素材長度不足以填滿原片段。' : '';
    if (!target) return;
    const suggested=target.type==='image' ? 0 : screenData(target).source_in;
    replaceStart.value=String(Math.max(0, Math.min(suggested, latest)));
  }
  function openReplaceClip(item, media) {
    pause();
    const sources=project.media.filter(m=>m.id!==media.id && m.type===media.type);
    replaceTarget={clip_id:item.id, sourceLength:item.out-item.in,
                   project_id:project._project_id, revision:project._revision};
    replaceMedia.replaceChildren(new Option('選擇素材庫項目',''),
      ...sources.map(m=>new Option(m.name+' · '+fmt(m.duration), m.id)));
    $('replace-clip-original').textContent=media.name+' · '+fmt(item.start)+' 起';
    $('replace-clip-length').textContent='需要 '+Number(replaceTarget.sourceLength.toFixed(3))+
      ' 秒原始素材。原剪點、速度、效果和字幕時序會保留。';
    showReplacementRange();
    replaceDialog.showModal();
  }
  replaceMedia.onchange=showReplacementRange;
  replaceCancel.onclick=()=>replaceDialog.close();
  replaceDialog.addEventListener('cancel',event=>{if (replaceCancel.disabled) event.preventDefault()});
  $('replace-clip-form').onsubmit=async event=>{
    event.preventDefault();
    if (!replaceTarget || replaceSubmit.disabled) return;
    const {clip_id,project_id,revision}=replaceTarget;
    const media_id=replaceMedia.value, source_start=replaceStart.valueAsNumber;
    replaceSubmit.disabled=replaceCancel.disabled=replaceMedia.disabled=replaceStart.disabled=true;
    replaceStatus.textContent='';
    try {
      if (await act({action:'replace_clip_media',clip_id,media_id,source_start,project_id,revision})) {
        replaceDialog.close();
        notify('素材已原位替換，可按復原');
      } else {
        replaceStatus.textContent=lastActionError;
      }
    } finally {
      replaceSubmit.disabled=replaceCancel.disabled=replaceMedia.disabled=replaceStart.disabled=false;
    }
  };
  function renderInspector(){
    updateCapabilityWarning();
    if(queuedActions||inspectorHasFocus())return;
    const root=$('inspector-content');
    if(!selected){root.innerHTML=activeWorkspace==='color'?'<div class="inspector-empty"><span>◐</span><strong>選取影片或圖片</strong><p>在左側或時間軸選擇片段，即可調整顏色與畫面效果。</p></div>':'<div class="inspector-empty"><span>↖</span><strong>選取片段</strong><p>點選時間軸上的素材，調整時間與內容。</p></div>';return}
    const item=selected.kind==='clip'?project.clips.find(c=>c.id===selected.id):project.texts.find(t=>t.id===selected.id);
    if(!item){selected=null;renderInspector();return}
    const media=selected.kind==='clip'?mFor(item.media_id):null;let html=`<div class="inspector-title">${esc(media?.name||'文字片段')}</div>`;
    if(activeWorkspace==='color'){renderColorInspector(root,item,media);return}
    if(selected.kind==='clip'){
      if (editorCapabilities.replace_clip_media && ['video','image'].includes(media?.type)) {
        if (project.media.some(m=>m.type===media.type && m.id!==media.id))
          html+='<button type="button" class="button subtle" id="replace-clip-open">替換素材</button>';
      }
      if (editorCapabilities.gif_frame_edit && gifFrameEditor && ['gif','apng'].includes(media?.codec)) {
        html+='<button type="button" class="button subtle" id="gif-frame-open">逐格編輯</button>';
      }
      html+=`<div class="field-row">${field('開始時間（秒）','start',item.start,'number','min="0" step="0.1"')}${field('旋轉角度','rotation',item.rotation||0,'number','min="0" max="270" step="90"')}</div><div class="field-row">${field('來源起點（秒）','in',item.in,'number','min="0" step="0.1"')}${field('來源終點（秒）','out',item.out,'number','min="0" step="0.1"')}</div>${field('音量（0–2）','volume',item.volume ?? 1,'number','min="0" max="2" step="0.1"')}<p class="field-hint">調整來源起終點即可裁切。音量超過 1 時預覽以 1 播放。</p>`;
      if(media?.type!=='image') html+=`${field('速度（0.25–4 倍）','speed',item.speed??1,'number','min="0.25" max="4" step="0.05"')}<div class="field-heading">音訊淡入淡出</div><div class="field-row">${field('淡入（秒）','audio_fade_in',item.audio_fade_in??0,'number','min="0" step="0.1"')}${field('淡出（秒）','audio_fade_out',item.audio_fade_out??0,'number','min="0" step="0.1"')}</div>`;
      if(media?.type!=='image') html+=`<div class="field-heading">平滑速度曲線</div><p class="field-hint">拖曳曲線節點：左右調整時間，上下調整速度。選擇預設後，請按「套用曲線」。</p><div class="curve-presets"><button type="button" class="button subtle" id="speed-curve-exit">轉場前加速</button><button type="button" class="button subtle" id="speed-curve-entry">轉場後減速</button><button type="button" class="button subtle" id="speed-curve-demo">慢 → 快 → 慢</button></div><svg id="speed-curve-graph" class="speed-curve-graph" viewBox="0 0 260 150" preserveAspectRatio="none" role="img" aria-label="速度曲線，橫軸是來源時間，縱軸是速度。可拖曳節點，或使用下方精確輸入。"></svg><p class="field-hint" id="speed-curve-status" aria-live="polite">來源片段最多 30 秒；速度 0.5–2 倍。音高會隨速度改變。</p><details class="curve-details"><summary>精確輸入與移除控制點</summary><div id="speed-curve-rows"></div></details><div class="curve-buttons"><button type="button" class="button subtle" id="speed-curve-add">新增控制點</button><button type="button" class="button subtle" id="speed-curve-apply">套用曲線</button><button type="button" class="button subtle" id="speed-curve-clear">清除曲線</button></div><p class="field-hint">時間以來源片段為準；首尾點固定在片段起點與終點。曲線用於片段變速，可與切點或交叉溶接搭配。</p>`;
      if(media?.type==='video'){
        const mode=item.playback_mode||'normal';
        html+=`<div class="field-heading">定格與倒放</div><div class="field"><label for="prop-playback_mode">播放模式</label><select id="prop-playback_mode" data-key="playback_mode"><option value="normal" ${mode==='normal'?'selected':''}>正常播放</option><option value="reverse" ${mode==='reverse'?'selected':''}>倒放</option><option value="freeze" ${mode==='freeze'?'selected':''}>定格來源起點</option></select></div>${mode==='freeze'?field('定格長度（秒）','freeze_duration',item.freeze_duration??2,'number','min="0.1" max="60" step="0.1"'):''}<p class="field-hint">定格無聲；倒放來源每段最多 30 秒，預覽無聲，匯出包含倒放音訊。</p>`;
      }
      if(media?.type!=='audio') html+=`<div class="field-heading">直式構圖</div><p class="field-hint">開啟上方 9:16 裁切預覽，調整片段畫面位置；字幕不跟著移動。正數向右或向下，0.1 代表畫布的 10%。匯出請選 9:16 與「填滿畫面」。位移影響所有輸出比例，過大可能露出黑邊。</p><div class="field-row">${field('水平位移（-0.5 至 0.5）','reframe_x',item.reframe_x??0,'number','min="-0.5" max="0.5" step="0.01"')}${field('垂直位移（-0.5 至 0.5）','reframe_y',item.reframe_y??0,'number','min="-0.5" max="0.5" step="0.01"')}</div><div class="field-heading">畫面與調色</div><div class="field-row">${field('亮度（-1 至 1）','brightness',item.brightness??0,'number','min="-1" max="1" step="0.05"')}${field('對比（0–3）','contrast',item.contrast??1,'number','min="0" max="3" step="0.05"')}</div>${field('飽和度（0–3）','saturation',item.saturation??1,'number','min="0" max="3" step="0.05"')}<div class="field-heading">畫面淡入／淡出黑場</div><div class="field-row">${field('淡入（秒）','video_fade_in',item.video_fade_in??0,'number','min="0" step="0.1"')}${field('淡出（秒）','video_fade_out',item.video_fade_out??0,'number','min="0" step="0.1"')}</div><p class="field-hint">亮度、對比及飽和度的瀏覽器預覽為近似值。畫面淡出至黑場，並非交叉轉場。</p>`;
      if(media?.type==='video') html+=`<div class="field-heading">交叉溶接</div>${field('片頭溶接（秒）','transition_in',item.transition_in??0,'number','min="0" step="0.1"')}<p class="field-hint">先將本片段拖到同軌前一片段上方，重疊至少所設定的秒數；聲音會同步交叉淡化。後方片段 LUT 在預覽時可能近似，匯出會完整套用。</p>`;
      if(media?.type!=='audio') html+=`<div class="field-heading">位置／透明度關鍵影格</div><p class="field-hint">時間為片段內秒數，位置 -1 至 1；數值會在線性插值。共有 ${(item.keyframes||[]).length} 個關鍵影格。</p><div class="field-row"><div class="field"><label for="kf-time">時間（秒）</label><input id="kf-time" type="number" min="0" step="0.1" value="${Math.max(0,Math.min(durationOf(item),playhead-item.start)).toFixed(2)}"></div><div class="field"><label for="kf-opacity">不透明度</label><input id="kf-opacity" type="number" min="0" max="1" step="0.05" value="1"></div></div><div class="field-row"><div class="field"><label for="kf-x">水平位移</label><input id="kf-x" type="number" min="-1" max="1" step="0.05" value="0"></div><div class="field"><label for="kf-y">垂直位移</label><input id="kf-y" type="number" min="-1" max="1" step="0.05" value="0"></div></div><button type="button" class="button subtle" id="kf-add">新增／更新關鍵影格</button> <button type="button" class="button subtle" id="kf-clear">清除關鍵影格</button><p class="field-hint">${(item.keyframes||[]).map(k=>`${k.time.toFixed(2)} 秒 (${k.x}, ${k.y}) 不透明度 ${k.opacity}`).join('<br>')}</p>`;
      if(media?.type==='video'||media?.type==='image'){
        const path=item.lut_path||'', opts=lutPresetOptions(path);
        html+=`<div class="field-heading">LUT 調色</div><div class="field"><label for="lut-preset">調色預設</label><select id="lut-preset"><option value="">無 LUT</option>${opts}<option value="__custom" ${path&&!lutPresets.some(p=>p.path===path)?'selected':''}>自訂 .cube</option></select></div>${field('本機 .cube 路徑','lut_path',path,'text','placeholder="輸入完整路徑，留空移除"')}${field('強度（0–1）','lut_intensity',item.lut_intensity??1,'number','min="0" max="1" step="0.05"')}<p class="field-hint">預覽由 GPU 計算，8 位元近似；匯出使用原始 LUT。</p>`;
      }
    } else {
      const attached=item.binding?.clip_id||'';const clipOptions=project.clips.map(c=>`<option value="${esc(c.id)}" ${c.id===attached?'selected':''}>${esc(mFor(c.media_id)?.name||c.id)} · ${fmt(c.start)}</option>`).join('');
      html+=`<div class="field-heading">字幕與片段連動</div><label for="subtitle-binding">綁定片段</label><select id="subtitle-binding" ${item.binding_hidden||!editorCapabilities.caption_binding?'disabled':''}><option value="">不綁定</option>${clipOptions}</select><p class="field-hint">字幕必須完整落在所選片段內。移動、裁切或分割片段時會跟著調整；刪除片段也會刪除綁定字幕，可復原。${item.binding_hidden?' 此字幕已被裁出；延長片段即可恢復。':''}</p>${item.needs_review?`<p class="field-hint">⚠ 辨識結果需要逐句校對。${(item.uncertain_words||[]).length?' 低信心字詞：'+esc(item.uncertain_words.map(w=>w.text).join('、')):''}</p><button id="subtitle-reviewed" type="button" class="button subtle">標記已校對</button>`:''}`;
      const fontId=item.font_id||'msjh';let options=fonts.map(f=>`<option value="${esc(f.id)}" ${f.id===fontId?'selected':''}>${esc(f.label)}</option>`).join('');
      html+=field('文字','text',item.text,'text');
      html+=`<div class="field"><label for="prop-font_id">字體</label><select id="prop-font_id" data-key="font_id">${options}</select></div><div class="field"><label for="style-preset">文字風格</label><select id="style-preset"><option value="">選擇風格</option><option value="clean">簡潔</option><option value="shadow">柔和陰影</option><option value="white_strong_shadow">白字・強黑影</option><option value="outline">黑色描邊</option><option value="box">深色底框</option></select></div><div class="field-row">${field('開始時間（秒）','start',item.start,'number','min="0" step="0.1"')}${field('持續時間（秒）','duration',item.duration,'number','min="0.1" step="0.1"')}</div><div class="field-row">${field('水平位置（0–1）','x',item.x,'number','min="0" max="1" step="0.05"')}${field('垂直位置（0–1）','y',item.y,'number','min="0" max="1" step="0.05"')}</div><div class="field-row">${field('字體大小','size',item.size,'number','min="8" step="1"')}${field('文字顏色','color',item.color,'color')}</div><div class="field-row">${field('描邊寬度','outline_width',item.outline_width??2,'number','min="0" max="20" step="1"')}${field('描邊顏色','outline_color',item.outline_color||'#000000','color')}</div><div class="field-row">${field('底框顏色','box_color',item.box_color||'#000000','color')}${field('底框不透明度（0–1）','box_opacity',item.box_opacity??0,'number','min="0" max="1" step="0.05"')}</div><div class="field-heading">文字陰影</div><label class="field-hint shadow-check"><input type="checkbox" id="prop-shadow_enabled" data-key="shadow_enabled" ${item.shadow_enabled?'checked':''}> 啟用柔和陰影</label><div class="field-row">${field('陰影顏色','shadow_color',item.shadow_color||'#000000','color')}${field('不透明度（0–1）','shadow_opacity',item.shadow_opacity??0.6,'number','min="0" max="1" step="0.05"')}</div><div class="field-row">${field('柔化程度','shadow_blur',item.shadow_blur??2,'number','min="0" max="20" step="0.5"')}${field('水平位移','shadow_offset_x',item.shadow_offset_x??2,'number','min="-30" max="30" step="0.5"')}</div>${field('垂直位移','shadow_offset_y',item.shadow_offset_y??2,'number','min="-30" max="30" step="0.5"')}<div class="field"><label for="prop-shadow_layers">陰影層數</label><select id="prop-shadow_layers" data-key="shadow_layers" data-number="true"><option value="1" ${(item.shadow_layers??1)===1?'selected':''}>單層（柔和）</option><option value="2" ${item.shadow_layers===2?'selected':''}>雙層（較明顯）</option></select></div><label class="field-hint shadow-check"><input type="checkbox" id="shadow-auto-contrast" checked> 依文字明暗選擇黑色或白色陰影（深色文字的白影較淡）</label><button type="button" class="button subtle" id="shadow-apply-all">將目前陰影設定套用至所有文字</button><p class="field-hint">此按鈕只套用陰影設定，不改變各段文字、顏色、描邊或底框；可一次復原。自動反差時深色字白影不透明度最高為 0.5。預覽柔化為近似效果。</p><button type="button" class="button subtle" id="shadow-white-all">白字・強黑影套用至所有文字</button><p class="field-hint">將所有文字改成白色並加上黑色陰影，同時清除描邊與底框；可一次復原。</p>`;
    }
    if(selected.kind==='clip'){const hidden=project.texts.filter(t=>t.binding_hidden&&t.binding?.clip_id===item.id);if(hidden.length)html+=`<div class="field-heading">已裁出的字幕（${hidden.length}）</div><p class="field-hint">延長此片段可恢復字幕，或點選查看並刪除。</p>${hidden.map(t=>`<button type="button" class="button subtle hidden-caption" data-text-id="${esc(t.id)}">${esc(t.text)}</button>`).join('')}`;}
    root.innerHTML=html;
    const replaceButton=root.querySelector('#replace-clip-open');
    if (replaceButton) replaceButton.onclick=()=>openReplaceClip(item,media);
    const frameEditorButton = root.querySelector('#gif-frame-open');
    if (frameEditorButton) frameEditorButton.onclick = () => gifFrameEditor.open(item);
    root.querySelectorAll('.hidden-caption').forEach(b=>b.addEventListener('click',()=>{selected={kind:'text',id:b.dataset.textId};renderInspector()}));
    const binding=root.querySelector('#subtitle-binding');if(binding)binding.addEventListener('change',async()=>{if(!await act({action:'update_text',text_id:item.id,changes:{bind_clip_id:binding.value||null}}))renderInspector()});
    const reviewed=root.querySelector('#subtitle-reviewed');if(reviewed)reviewed.addEventListener('click',()=>act({action:'update_text',text_id:item.id,changes:{needs_review:false}}));
    if(selected.kind==='clip'&&!editorCapabilities.portrait_reframe){const row=root.querySelector('#prop-reframe_x')?.closest('.field-row');const hint=row?.previousElementSibling,heading=hint?.previousElementSibling;for(const element of [heading,hint,row])if(element)element.hidden=true}
    if(selected.kind==='clip'&&media?.has_audio){const controls=document.createElement('div');controls.innerHTML=`<div class="field-heading">音訊處理</div>${field('降噪強度（0–1）','denoise',item.denoise??0,'number','min="0" max="1" step="0.05"')}<label class="field-hint"><input type="checkbox" data-key="normalize" ${item.normalize?'checked':''}> 音量標準化（目標約 -16 LUFS）</label><p class="field-hint">降噪和音量標準化於匯出時處理，預覽使用原音。</p>`;root.append(controls)}
    root.querySelectorAll('[data-key]').forEach(input=>input.addEventListener('change',async()=>{const numeric=input.type==='number'||input.dataset.number==='true';const value=input.type==='checkbox'?input.checked:numeric?Number(input.value):input.value;if(numeric&&(!input.value.trim()||!Number.isFinite(value))){notify('請輸入有效數字',true);if(document.activeElement===input)input.blur();renderInspector();return}const changes={[input.dataset.key]:value};const ok=await act(selected.kind==='clip'?{action:'update_clip',clip_id:item.id,changes}:{action:'update_text',text_id:item.id,changes});if(!ok&&document.activeElement===input){input.blur();renderInspector()}}));
    const preset=root.querySelector('#lut-preset');if(preset)preset.addEventListener('change',async()=>{if(preset.value==='__custom'){root.querySelector('#prop-lut_path').focus();return}await act({action:'update_clip',clip_id:item.id,changes:{lut_path:preset.value}})});
    const style=root.querySelector('#style-preset');if(style)style.addEventListener('change',async()=>{const dark=isDarkText(root.querySelector('#prop-color')?.value||item.color);const presets={clean:{outline_width:0,box_opacity:0,shadow_enabled:false},shadow:{outline_width:0,box_opacity:0,shadow_enabled:true,shadow_color:dark?'#ffffff':'#000000',shadow_opacity:dark ? .3 : .6,shadow_blur:2,shadow_offset_x:2,shadow_offset_y:2,shadow_layers:1},white_strong_shadow:{color:'#ffffff',outline_width:0,box_opacity:0,shadow_enabled:true,shadow_color:'#000000',shadow_opacity:.9,shadow_blur:3,shadow_offset_x:2,shadow_offset_y:2,shadow_layers:2},outline:{outline_width:2,outline_color:'#000000',box_opacity:0,shadow_enabled:false},box:{outline_width:0,box_color:'#000000',box_opacity:.65,shadow_enabled:false}};if(presets[style.value]){await act({action:'update_text',text_id:item.id,changes:presets[style.value]});if(document.activeElement===style)style.blur();renderInspector()}});
    const applyShadowAll=root.querySelector('#shadow-apply-all');if(applyShadowAll)applyShadowAll.addEventListener('click',async()=>{const v=key=>root.querySelector(`#prop-${key}`);const changes={shadow_enabled:v('shadow_enabled').checked,shadow_color:v('shadow_color').value,shadow_opacity:Number(v('shadow_opacity').value),shadow_blur:Number(v('shadow_blur').value),shadow_offset_x:Number(v('shadow_offset_x').value),shadow_offset_y:Number(v('shadow_offset_y').value),shadow_layers:Number(v('shadow_layers').value)},autoContrast=root.querySelector('#shadow-auto-contrast').checked && changes.shadow_enabled;if(!['shadow_opacity','shadow_blur','shadow_offset_x','shadow_offset_y','shadow_layers'].every(k=>Number.isFinite(changes[k]))){notify('請輸入有效的陰影數值',true);return}if(autoContrast&&isDarkText(v('color')?.value||item.color)){if(changes.shadow_opacity>.5){notify('自動反差時，深色文字的白色陰影不透明度最高為 0.5；請先調整。',true);return}changes.shadow_opacity*=2}applyShadowAll.disabled=true;const ok=await act({action:'update_texts_shadow',changes,auto_contrast:autoContrast});if(ok)notify('已將目前陰影設定套用至所有文字；可一次復原');applyShadowAll.disabled=false});
    const whiteShadowAll=root.querySelector('#shadow-white-all');if(whiteShadowAll)whiteShadowAll.addEventListener('click',async()=>{whiteShadowAll.disabled=true;const changes={shadow_enabled:true,shadow_color:'#000000',shadow_opacity:.9,shadow_blur:3,shadow_offset_x:2,shadow_offset_y:2,shadow_layers:2};const ok=await act({action:'update_texts_shadow',changes,auto_contrast:false,text_color:'#ffffff',clear_outline:true,clear_background:true});if(ok)notify('已將白字與強黑影套用至所有文字；可一次復原');whiteShadowAll.disabled=false});
    if(selected.kind==='clip'&&media?.has_audio){const originProject=project._project_id;audioFeatures.attachSeparation(root,item,media,api,notify,async(job_id,stem,clip)=>{if(project._project_id!==originProject)throw Error('專案已切換，請回到原專案後加入聲部');const result=await api('/api/audio/add-stem',{job_id,stem,clip_id:clip.id});project=result.project;render();notify('聲部已加入；原始音訊仍會播放，可依需要調整音量')})}
    const addKey=root.querySelector('#kf-add');if(addKey)addKey.addEventListener('click',async()=>{const k={time:Number(root.querySelector('#kf-time').value),x:Number(root.querySelector('#kf-x').value),y:Number(root.querySelector('#kf-y').value),opacity:Number(root.querySelector('#kf-opacity').value)};if(!Object.values(k).every(Number.isFinite)){notify('關鍵影格數值無效',true);return}const keys=(item.keyframes||[]).filter(v=>v.time!==k.time);keys.push(k);await act({action:'update_clip',clip_id:item.id,changes:{keyframes:keys}})});
    const clearKey=root.querySelector('#kf-clear');if(clearKey)clearKey.addEventListener('click',()=>act({action:'update_clip',clip_id:item.id,changes:{keyframes:[]}}));
    const curveRows=root.querySelector('#speed-curve-rows'),curveGraph=root.querySelector('#speed-curve-graph'),curveDemo=root.querySelector('#speed-curve-demo'),curveExit=root.querySelector('#speed-curve-exit'),curveEntry=root.querySelector('#speed-curve-entry'),curveAdd=root.querySelector('#speed-curve-add'),curveApply=root.querySelector('#speed-curve-apply'),curveClear=root.querySelector('#speed-curve-clear'),curveStatus=root.querySelector('#speed-curve-status');
    if(curveRows){
      const end=Number((item.out-item.in).toFixed(6));
      const readPoints=()=>[...curveRows.querySelectorAll('.speed-curve-point')].map(row=>({time:Number(row.querySelector('.curve-time').value),speed:Number(row.querySelector('.curve-speed').value)}));
      const drawGraph=points=>{if(curveGraph)curveGraph.innerHTML=window.SpeedCurveGraph.svgContent(points,end)};
      const showPoints=points=>{curveRows.innerHTML=points.map((p,i)=>`<div class="speed-curve-point field-row"><div class="field"><label for="curve-time-${i}">時間（秒）</label><input id="curve-time-${i}" class="curve-time" type="number" min="0" max="${end}" step="0.01" value="${p.time}" ${i===0||i===points.length-1?'readonly':''}></div><div class="field"><label for="curve-speed-${i}">速度（倍）</label><input id="curve-speed-${i}" class="curve-speed" type="number" min="0.5" max="2" step="0.05" value="${p.speed}"></div>${i>0&&i<points.length-1?`<button type="button" class="button subtle curve-remove" data-index="${i}" aria-label="移除第 ${i+1} 個速度控制點">×</button>`:''}</div>`).join('');curveRows.querySelectorAll('.curve-remove').forEach(btn=>btn.onclick=()=>{const list=readPoints();list.splice(Number(btn.dataset.index),1);showPoints(list);curveStatus.textContent='控制點已調整，按「套用曲線」儲存。'});curveRows.querySelectorAll('input').forEach(input=>input.addEventListener('input',()=>{drawGraph(readPoints());curveStatus.textContent='控制點已調整，按「套用曲線」儲存。'}));drawGraph(points)};
      showPoints(item.speed_curve?.length?item.speed_curve:[{time:0,speed:1},{time:end,speed:1}]);
      const choosePreset=name=>{showPoints(window.SpeedCurveGraph.preset(name,end));curveStatus.textContent='預設已載入，按「套用曲線」才會生效。'};
      curveDemo.addEventListener('click',()=>choosePreset('middle'));
      curveExit.addEventListener('click',()=>choosePreset('exit'));
      curveEntry.addEventListener('click',()=>choosePreset('entry'));
      curveAdd.addEventListener('click',()=>{const list=readPoints();if(list.length>=16){notify('速度曲線最多 16 個控制點',true);return}let best=-1,index=0;for(let i=1;i<list.length;i++){const gap=list[i].time-list[i-1].time;if(gap>best){best=gap;index=i}}if(best<=.02){notify('控制點間距太小',true);return}list.splice(index,0,{time:Number(((list[index-1].time+list[index].time)/2).toFixed(6)),speed:Number(((list[index-1].speed+list[index].speed)/2).toFixed(2))});showPoints(list)});
      if(curveGraph){let dragged=-1;curveGraph.addEventListener('pointerdown',event=>{const dot=event.target.closest('[data-index]');if(!dot)return;dragged=Number(dot.dataset.index);curveGraph.setPointerCapture(event.pointerId);event.preventDefault()});curveGraph.addEventListener('pointermove',event=>{if(dragged<0)return;const rect=curveGraph.getBoundingClientRect();if(!rect.width||!rect.height)return;const x=(event.clientX-rect.left)*260/rect.width,y=(event.clientY-rect.top)*150/rect.height;const list=window.SpeedCurveGraph.movePoint(readPoints(),dragged,x,y,end);showPoints(list);curveStatus.textContent='控制點已調整，按「套用曲線」儲存。'});const finish=()=>{dragged=-1};curveGraph.addEventListener('pointerup',finish);curveGraph.addEventListener('pointercancel',finish)}
      curveApply.addEventListener('click',async()=>{const list=readPoints();if(list.some((v,i)=>!Number.isFinite(v.time)||!Number.isFinite(v.speed)||v.speed<.5||v.speed>2||(i&&v.time<=list[i-1].time))){notify('請確認控制點時間依序遞增，速度介於 0.5–2 倍',true);return}await act({action:'update_clip',clip_id:item.id,changes:{speed_curve:list}})});
    }
    if(curveClear)curveClear.addEventListener('click',()=>act({action:'update_clip',clip_id:item.id,changes:{speed_curve:[]}}));
  }
  function positionPlayhead(){ $('playhead').style.left=`${playhead*pixelsPerSecond}px`;$('time-display').innerHTML=`${fmt(playhead)} <em>/</em> ${fmt(allDuration())}`; }
  let proxyGeneration = 0;
  const previewMode = media => window.ridePreviewSource(media, proxies.get(media?.id));
  const previewStatus = (media, mode) => {
    if (!media) return '—';
    if (mode === 'preparing') return '正在建立預覽代理檔…';
    if (mode === 'unavailable') return '預覽代理檔建立失敗';
    if (mode === 'fallback') return '代理檔建立失敗，使用原始素材預覽';
    if (mode === 'proxy') return '代理檔預覽 · ' + media.name;
    return media.name;
  };
  async function prepareProxy(id) {
    if (proxies.has(id)) return;
    const generation = proxyGeneration;
    proxies.set(id,'running');
    try {
      let result = await api('/api/proxy',{media_id:id,gpu_processing:proxyGpuPreference});
      while (generation === proxyGeneration && result.status === 'running') {
        await new Promise(resolve=>setTimeout(resolve,500));
        if (generation !== proxyGeneration) return;
        result = await api('/api/proxy/'+encodeURIComponent(id));
      }
      if (generation !== proxyGeneration) return;
      if (result.status !== 'ready') throw Error(result.error || '請重新準備預覽');
      proxies.set(id,'ready');
      renderPreview();
    } catch (e) {
      if (generation !== proxyGeneration) return;
      proxies.set(id,'failed');
      notify('本機預覽準備失敗：'+e.message,true);
      renderPreview();
    }
  }
  // Decode one upcoming shot at its trim point before handing it to the visible player.
  let spareVideo=document.createElement('video'), queued=null, lastPicture=null, held=null;
  const cutHold=document.createElement('canvas');
  cutHold.id='cut-hold';cutHold.style.display='none';lutCanvas.after(cutHold);
  function incomingAt(end){
    let best=null;
    for(const c of project.clips){
      if(c.start>end+.002 || c.start+durationOf(c)<=end+.002 || !hasPreviewPicture(mFor(c.media_id)))continue;
      if(!best || c.track>best.track || (c.track===best.track && c.start>best.start))best=c;
    }
    return best;
  }
  function warmNext(clip){
    if(!playing||!clip||waitingForPreview)return;
    const end=clip.start+durationOf(clip),remaining=end-playhead;
    if(remaining<=0)return;
    const next=incomingAt(end);
    if(!next || next.id===clip.id)return;
    const m=mFor(next.media_id);
    if(m.type!=='video')return;
    if(next.lut_path && (next.lut_intensity??1)>0)requestLut(next);
    const mode=previewMode(m);
    if(mode==='preparing'){prepareProxy(m.id);return;}
    if(mode==='unavailable'||remaining>1.25)return;
    const url='/api/'+(mode==='proxy'?'preview':'media')+'/'+encodeURIComponent(m.id);
    const time=sourceAt(next,Math.max(0,end-next.start));
    if(queued?.clip===next.id && queued.url===url && queued.time===time)return;
    const player=spareVideo;
    queued={clip:next.id,url,time};
    player.muted=true;player.playsInline=true;player.preload='auto';
    player.onloadedmetadata=()=>{if(player===spareVideo&&queued?.clip===next.id)player.currentTime=time;};
    player.src=url;player.load();
  }
  function promote(clip){
    if(queued?.clip!==clip?.id||spareVideo.readyState<2||spareVideo.seeking||
       Math.abs(spareVideo.currentTime-sourceAt(clip,playhead-clip.start))>.15)return;
    const old=video;
    old.pause();old.muted=true;old.removeAttribute('id');
    spareVideo.onloadedmetadata=null;
    spareVideo.id='preview-video';spareVideo.style.cssText=old.style.cssText;
    old.replaceWith(spareVideo);video=spareVideo;spareVideo=old;
    listenToPrimary(video);currentVideo=clip.media_id;currentVideoClip=clip.id;
    queued=null;
  }
  function beginCut(clip){
    if(!playing||!clip||!lastPicture||lastPicture.id===clip.id||held||clip.transition_in)return;
    if(lastPicture.el===lutCanvas){
      held={target:clip.id,el:lutCanvas,style:lutCanvas.style.cssText};
    }else{
      const src=lastPicture.el,w=src.videoWidth||src.naturalWidth,h=src.videoHeight||src.naturalHeight;
      if(!w||!h)return;
      const scale=Math.min(1,1280/Math.max(w,h));
      cutHold.width=Math.max(1,Math.round(w*scale));cutHold.height=Math.max(1,Math.round(h*scale));
      try{cutHold.getContext('2d').drawImage(src,0,0,cutHold.width,cutHold.height);}catch(_){return;}
      held={target:clip.id,el:cutHold,style:src.style.cssText};
    }
  }
  function releaseCut(){held=null;cutHold.style.display='none';}
  function showHeld(source){
    source.style.visibility='hidden';held.el.style.cssText=held.style;held.el.style.display='block';
    held.el.style.visibility='visible';
  }


  function setMedia(el,id,sourceTime,key,clipId,speed=1,mode='normal'){el.playbackRate=speed;const m=mFor(id);const proxyMode=key==='video'?previewMode(m):'original';if(proxyMode==='preparing'||proxyMode==='unavailable'){if(proxyMode==='preparing')prepareProxy(id);el.pause();return}const src='/api/'+(proxyMode==='proxy'?'preview':'media')+'/'+encodeURIComponent(id);if(key==='video'&&(currentVideo!==id||el.getAttribute('src')!==src)){currentVideo=id;currentVideoClip='';el.src=src;el.load()}if(key==='audio'&&currentAudio!==id){currentAudio=id;currentAudioClip='';el.src=src;el.load()}const lastClip=key==='video'?currentVideoClip:currentAudioClip;if(Number.isFinite(el.duration)&&(lastClip!==clipId||Math.abs(el.currentTime-sourceTime)>((mode==='normal'&&playing)?.45:.08))){try{el.currentTime=sourceTime;if(key==='video')currentVideoClip=clipId;else currentAudioClip=clipId}catch(_){}}if(playing&&!waitingForPreview&&mode==='normal'&&el.paused){el.play().catch(()=>{})}else if((!playing||waitingForPreview||mode!=='normal')&&!el.paused)el.pause()}
  function orient(el,rotation,frame={x:0,y:0}){const quarter=rotation%180!==0;el.style.position='absolute';el.style.left=`${50+(frame.x||0)*100}%`;el.style.top=`${50+(frame.y||0)*100}%`;el.style.width=quarter?`${stage.clientHeight}px`:'100%';el.style.height=quarter?`${stage.clientWidth}px`:'100%';el.style.transform=`translate(-50%, -50%) rotate(${rotation}deg) scale(${frame.zoom??1})`}
  function dissolveBackground(visual){
    dissolvePrevious=null;
    const d=Number(visual?.transition_in||0), elapsed=playhead-(visual?.start||0);
    if(!d || elapsed<0 || elapsed>=d){dissolveVideo.pause();dissolveVideo.style.display='none';dissolveImage.style.display='none';dissolveCanvas.style.display='none';return 1}
    const previous=project.clips.find(c=>c.id!==visual.id && c.track===visual.track && c.start<visual.start && c.start+durationOf(c)>=visual.start+d-1e-7 && mFor(c.media_id)?.type!=='audio');
    if(!previous){dissolveVideo.pause();dissolveVideo.style.display='none';dissolveImage.style.display='none';dissolveCanvas.style.display='none';return 1}
    dissolvePrevious=previous;
    const pm=mFor(previous.media_id), isVideo=pm.type==='video', bg=isVideo?dissolveVideo:dissolveImage;
    const mode=previewMode(pm);
    if(mode==='unavailable'){
      dissolveVideo.pause();dissolveVideo.style.display='none';dissolveImage.style.display='none';dissolveCanvas.style.display='none';return 1;
    }
    if(mode==='preparing'){
      prepareProxy(pm.id);waitingForPreview=true;dissolveVideo.pause();return 0;
    }
    const src='/api/'+(mode==='proxy'?'preview':'media')+'/'+encodeURIComponent(pm.id);
    if(dissolveSource!==src){dissolveSource=src;dissolveClip='';bg.src=src;if(isVideo)bg.load()}
    dissolveVideo.style.display=isVideo?'block':'none';dissolveImage.style.display=isVideo?'none':'block';dissolveVideo.style.visibility='visible';dissolveCanvas.style.display='none';
    const bgFrame=previewFrameAt(previous,playhead-previous.start);bg.style.objectFit='contain';orient(bg,previous.rotation||0,bgFrame);
    bg.style.filter=`brightness(${Math.max(0,1+(previous.brightness??0))}) contrast(${previous.contrast??1}) saturate(${previous.saturation??1})`;
    bg.style.opacity=String((bgFrame.opacity??1)*fadeFactor(playhead-previous.start,durationOf(previous),previous.video_fade_in??0,previous.video_fade_out??0));
    const ratio=Math.max(0,Math.min(1,elapsed/d));
    if(isVideo){
      const t=sourceAt(previous,playhead-previous.start);dissolveVideo.playbackRate=rateAt(previous,playhead-previous.start);dissolveVideo.preservesPitch=!previous.speed_curve?.length;
      if(Number.isFinite(dissolveVideo.duration)&&(dissolveClip!==previous.id||Math.abs(dissolveVideo.currentTime-t)>(playing?.45:.08))){try{dissolveVideo.currentTime=t;dissolveClip=previous.id}catch(_){}}
      dissolveVideo.muted=!allowsPreviewTrack(previous.track);dissolveVideo.volume=Math.min(1,(previous.playback_mode&&previous.playback_mode!=='normal'?0:(previous.volume??1))*(1-ratio)*fadeFactor(playhead-previous.start,durationOf(previous),previous.audio_fade_in??0,previous.audio_fade_out??0));
      if(playing&&!waitingForPreview&&(previous.playback_mode||'normal')==='normal'&&dissolveVideo.paused)dissolveVideo.play().catch(()=>{});else if((!playing||waitingForPreview||(previous.playback_mode||'normal')!=='normal')&&!dissolveVideo.paused)dissolveVideo.pause();
    }
    if(drawColor(dissolveLutRenderer,bg,previous)===true){
      orient(dissolveCanvas,previous.rotation||0,bgFrame);
      dissolveCanvas.style.opacity=bg.style.opacity;dissolveCanvas.style.display='block';bg.style.visibility='hidden';
    }
    return ratio;
  }
  function hasPreviewPicture(media) {
    // Older projects sometimes classified the embedded cover of an MP3 as video.
    if (media?.type === 'video' && media.has_audio && /\.mp3$/i.test(media.path)) return false;
    return media?.type === 'image' || media?.type === 'video';
  }
  function previewVisual() {
    return project.clips.filter(c => hasPreviewPicture(mFor(c.media_id)) &&
      playhead >= c.start && playhead < c.start + durationOf(c))
      .sort((a,b) => ((a.track??0)-(b.track??0)) || a.start-b.start).at(-1);
  }
  const textTrack = window.rideTextTrack.create({
    project: () => project,
    supported: () => editorCapabilities.text_animation,
    styleBatchSupported: () => editorCapabilities.text_styles,
    fonts: () => ({fonts, used:usedFontIds}),
    selected: () => selected?.kind === 'text' ? selected.id : null,
    format: fmt,
    apply: act,
    repaint: renderPreview,
    playCue(text) {
      pause();
      const end = Math.min(allDuration(), text.start + text.duration);
      if (text.start >= end) return;
      selected = {kind:'text', id:text.id};
      playhead = text.start;
      cuePreviewEnd = end;
      renderTimeline();
      togglePlay();
    },
    stopCue() {
      if (cuePreviewEnd !== null) pause();
      renderPreview();
    },
    isCaption: text => text.text_role ? text.text_role === 'caption' :
      (Boolean(text.binding) || 'needs_review' in text || text.y === undefined ||
       Math.abs((text.x ?? .5) - .5) < .08 &&
       (text.y >= .8 || Math.abs(text.y - .1) < 1e-7 &&
        (text.size ?? 48) === 48 && (text.outline_width ?? 2) === 2)),
    locate(text, sample = false) {
      pause();
      selected = {kind:'text', id:text.id};
      playhead = text.start + (sample ? Math.min(.35, text.duration*.24) : 0);
      renderTimeline();
      renderInspector();
      renderPreview();
    },
  });
  const textGestures = window.createTextGestures(stage, {
    enabled: () => activeWorkspace === 'edit' && !reviewView?.enabled && !playing,
    current: textTrack.activeText,
    change: textTrack.changeGeometry,
    select(id) {
      if ($('text-track-edit').contains(document.activeElement)) document.activeElement.blur();
      selected = {kind:'text', id};
      textTrack.selectOnCanvas(id);
      renderTimeline();
      renderInspector();
    },
  });
  let lastCaptions = [];
  let lastCaptionScale = -1;
  function updatePreviewCaptions(layer,time) {
    const active = project.texts.map(textTrack.previewText)
      .filter(t => !t.binding_hidden && time >= t.start && time < t.start + t.duration);
    const scale = stage.clientWidth / project.width;
    const unchanged = scale === lastCaptionScale && active.length === lastCaptions.length &&
      active.every((text, index) => text === lastCaptions[index]);
    if (!unchanged) {
      lastCaptions = active;
      lastCaptionScale = scale;
      layer.replaceChildren();
    }
    if (!unchanged) for (const txt of active) {
      const el=document.createElement('div');el.className='preview-text-item';el.dataset.captionId=txt.id;el.textContent=txt.text;el.style.top=`${txt.y*100}%`;el.style.left=`${txt.x*100}%`;el.style.transform=`translate(${-txt.x*100}%, ${-txt.y*100}%)`;el.style.color=txt.color;const fontId=txt.font_id||'msjh';loadFont(fontId);el.style.fontFamily=`'LocalFont_${fontId}', 'Microsoft JhengHei', sans-serif`;el.style.fontWeight='normal';const stroke=(txt.outline_width??2)*scale;const col=txt.outline_color||'#000000';el.style.webkitTextStroke=`${stroke*2}px ${col}a6`;el.style.paintOrder='stroke fill';const shadowColor=txt.shadow_color||'#000000',shadowRgb=shadowColor.match(/[0-9a-f]{2}/gi)?.map(v=>parseInt(v,16))||[0,0,0],shadowAlpha=Number(txt.shadow_opacity??.6);const sx=Number(txt.shadow_offset_x??2),sy=Number(txt.shadow_offset_y??2),blur=Number(txt.shadow_blur??2),zeroOffset=sx===0&&sy===0;const mainShadow=`${sx*scale}px ${sy*scale}px ${blur*scale}px rgba(${shadowRgb.join(',')},${shadowAlpha})`,nextX=sx+(zeroOffset?2:Math.sign(sx)*2),nextY=sy+(zeroOffset?2:Math.sign(sy)*2),farShadow=`${nextX*scale}px ${nextY*scale}px ${(blur+1.5)*scale}px rgba(${shadowRgb.join(',')},${shadowAlpha*.75})`;el.style.textShadow=txt.shadow_enabled?(Number(txt.shadow_layers??1)===2?`${mainShadow}, ${farShadow}`:mainShadow):'none';const color=txt.box_color||'#000000',alpha=Number(txt.box_opacity??0);const rgb=color.match(/[0-9a-f]{2}/gi)?.map(v=>parseInt(v,16))||[0,0,0];el.style.backgroundColor=`rgba(${rgb.join(',')},${alpha})`;el.style.padding=alpha?`${6*scale}px`:'0';el.style.fontSize=`${Math.max(1,txt.size*stage.clientWidth/project.width)}px`;layer.append(el)}
    active.forEach((text, index) => {
      const element = layer.children[index];
      if (!text.animation) {
        if (!unchanged) element.style.opacity = text.opacity ?? 1;
        return;
      }
      const frame = window.rideTextTrack.pose(text, time);
      element.style.left = (frame.x * 100) + '%';
      element.style.top = (frame.y * 100) + '%';
      const x = -50 + (50 - text.x * 100) * frame.scale;
      const y = -50 + (50 - text.y * 100) * frame.scale;
      element.style.transformOrigin = '50% 50%';
      element.style.transform = 'translate(' + x + '%, ' + y +
        '%) rotate(' + frame.angle + 'deg) scale(' + frame.scale + ')';
      element.style.opacity = frame.opacity;
      element.style.clipPath = window.rideTextTrack.clipPath(frame);
      element.dataset.captionScale = frame.scale;
    });
    textGestures.render();
  }
  function renderPreview(){if(!project)return;positionPlayhead();const visual=previewVisual();reviewView?.frame(visual);
    const m=visual&&mFor(visual.media_id);
    if(!playing||!visual||(held && held.target!==visual.id))releaseCut();
    if(!visual)lastPicture=null;
    beginCut(visual);
    if(m?.type==='video')promote(visual);
    $('preview-watermark').hidden=!m;let lutMessage='';const mode=previewMode(m);
    waitingForPreview=mode==='preparing'||mode==='unavailable';
    if(mode==='preparing')prepareProxy(m.id);
    warmNext(visual);
    const dissolveRatio=dissolveBackground(visual),visualFrame=previewFrameAt(visual,playhead-(visual?.start||0));$('preview-empty').style.display=m?'none':'flex';video.style.display=m?.type==='video'?'block':'none';image.style.display=m?.type==='image'?'block':'none';if(m?.type==='video'){setMedia(video,m.id,sourceAt(visual,playhead-visual.start),'video',visual.id,rateAt(visual,playhead-visual.start),visual.playback_mode||'normal');video.preservesPitch=!visual.speed_curve?.length;video.muted=!allowsPreviewTrack(visual.track);orient(video,visual.rotation||0,visualFrame);video.volume=Math.min(1,(visual.playback_mode&&visual.playback_mode!=='normal'?0:(visual.volume??1))*dissolveRatio*fadeFactor(playhead-visual.start,durationOf(visual),visual.audio_fade_in??0,visual.audio_fade_out??0))}else{video.pause();if(m?.type==='image'){const src=`/api/media/${encodeURIComponent(m.id)}`;if(image.getAttribute('src')!==src)image.src=src;orient(image,visual.rotation||0,visualFrame)}}lutCanvas.style.display='none';video.style.visibility='visible';image.style.visibility='visible';const vf=visual?fadeFactor(playhead-visual.start,durationOf(visual),visual.video_fade_in??0,visual.video_fade_out??0):1;const eq=visual?`brightness(${Math.max(0,1+(visual.brightness??0))}) contrast(${visual.contrast??1}) saturate(${visual.saturation??1})`:'none';for(const el of [video,image,lutCanvas]){el.style.opacity=String(vf*dissolveRatio*(visualFrame.opacity??1));el.style.filter=eq}
    if(m?.type==='video'||m?.type==='image'){
      const source=m.type==='video'?video:image;
      const waiting = !!held && (waitingForPreview || (m.type==='video'
        ? currentVideoClip!==visual.id || source.readyState<2 || source.seeking
        : !source.complete || !source.naturalWidth));
      const result=waiting?null:drawColor(lutRenderer,source,visual);
      if(result===true){orient(lutCanvas,visual.rotation||0,visualFrame);lutCanvas.style.filter='none';lutCanvas.style.display='block';source.style.visibility='hidden'}
      else if(typeof result==='string')lutMessage=result;
      const loading=typeof result==='string' && result.startsWith('正在載入');
      if(held && (waiting||loading) && !source.error)showHeld(source);
      else {
        releaseCut();
        if(result===true || (!loading && (m.type==='video'?source.readyState>=2&&!source.seeking:source.complete&&source.naturalWidth)))
          lastPicture={id:visual.id,el:result===true?lutCanvas:source};
      }
    }
    const renderStatus=$('review-render-status');
    if(renderStatus.textContent!==lutMessage)renderStatus.textContent=lutMessage;
    renderStatus.hidden=!lutMessage;
    audioFeatures.synchronize(playhead,playing,waitingForPreview,[visual?.id,dissolvePrevious?.id]);
    updatePreviewCaptions($('preview-text'), playhead);
    $('preview-meta').textContent=lutMessage || previewStatus(m,mode);}
  function pause(){playing=false;cuePreviewEnd=null;cancelAnimationFrame(timer);video.pause();audio.pause();dissolveVideo.pause();audioFeatures.pauseAll();$('play').textContent='▶';$('play').setAttribute('aria-label','播放')}
  function tick(now) {
    if (!playing) return;
    if (waitingForPreview) {
      lastTick = now;
      const visual = previewVisual();
      if (visual && previewMode(mFor(visual.media_id)) === 'unavailable') pause();
    } else {
      playhead += Math.min((now - lastTick) / 1000, .25);
      lastTick = now;
      const end = cuePreviewEnd ?? allDuration();
      if (playhead >= end) {
        playhead = cuePreviewEnd === null ? end : Math.max(0, end - .000001);
        pause();
      }
    }
    renderPreview();
    if (playing) timer = requestAnimationFrame(tick);
  }
  function togglePlay(){if(playing){pause();renderPreview();return}if(allDuration()<=0)return;if(playhead>=allDuration())playhead=0;playing=true;lastTick=performance.now();$('play').textContent='❚❚';$('play').setAttribute('aria-label','暫停');renderPreview();timer=requestAnimationFrame(tick)}
  function seek(e){if(cuePreviewEnd!==null)pause();const rect=$('timeline-canvas').getBoundingClientRect();playhead=Math.max(0,Math.min(allDuration(),(e.clientX-rect.left)/pixelsPerSecond));renderPreview()}
  $('ruler').addEventListener('pointerdown',seek);for(const track of document.querySelectorAll('.track'))track.addEventListener('pointerdown',seek);
  $('play').onclick=togglePlay;$('go-start').onclick=()=>{if(cuePreviewEnd!==null)pause();playhead=0;renderPreview()};$('go-end').onclick=()=>{pause();playhead=allDuration();renderPreview()};
  async function historyStep(action){if(await act({action})){selected=null;playhead=Math.min(playhead,allDuration());render();notify(action==='undo'?'已復原':'已重做')}}
  $('undo').onclick=()=>historyStep('undo');$('redo').onclick=()=>historyStep('redo');
  $('zoom-in').onclick=()=>{pixelsPerSecond=Math.min(80,pixelsPerSecond*1.25);renderTimeline()};$('zoom-out').onclick=()=>{pixelsPerSecond=Math.max(5,pixelsPerSecond/1.25);renderTimeline()};
  $('split').onclick=async()=>{if(selected?.kind!=='clip'){notify('請先選取要分割的片段',true);return}const clip=project.clips.find(c=>c.id===selected.id);if(!clip)return;
    const at=beatTools.nearest(playhead,0,clip.start+.05,clip.start+durationOf(clip)-.05);
    if(await act({action:'split',clip_id:selected.id,at})){selected=null;render();notify('已分割片段')}};
  $('delete').onclick=async()=>{if(!selected){notify('請先選取片段',true);return}if(await act(selected.kind==='clip'?{action:'delete_clip',clip_id:selected.id}:{action:'delete_text',text_id:selected.id})){selected=null;render();notify('已移除片段')}};
  $('add-text').onclick=async()=>{if(await act({action:'add_text',text:'輸入文字',start:playhead,duration:3,text_role:'overlay'})){const t=project.texts.at(-1);if(t){selected={kind:'text',id:t.id};textTrack.select(t.id,false)}render();notify('已加入文字，可在右側修改')}};
  for(const tab of document.querySelectorAll('.tab'))tab.onclick=()=>{filter=tab.dataset.type;document.querySelectorAll('.tab').forEach(t=>t.classList.toggle('active',t===tab));renderLibrary()};
  async function showProjects(){if(analysisRunning||analysisSaveBusy||analysisUnsaved){const message=analysisRunning?'請等分析完成或放棄等待，再切換專案。':analysisSaveBusy?'候選正在儲存，完成後即可切換專案。':'請先儲存或放棄本次候選，再切換專案。';setAnalysisStatus(message,true);notify(message,true);return}if(screenDirty&&!await saveScreen())return;if(!await commitProjectName())return;try{const result=await api('/api/projects');const list=$('projects-list');list.replaceChildren();for(const item of result.projects){const row=document.createElement('div');row.className='project-row';const label=document.createElement('span');label.textContent=item.name+(item.current?'（目前專案）':'');label.title=item.name;row.append(label);if(!item.current&&!item.error){const open=document.createElement('button');open.type='button';open.className='button subtle';open.textContent='開啟';open.addEventListener('click',()=>switchProject({action:'open',id:item.id}));row.append(open)}list.append(row)}$('projects-name').value='';$('projects-name').placeholder='留空時自動命名';$('projects-error').textContent='';$('projects-dialog').showModal()}catch(e){notify(e.message,true)}}
  function adoptProject(next){pause();queued=null;spareVideo.onloadedmetadata=null;spareVideo.removeAttribute("src");spareVideo.load();lastPicture=null;releaseCut();clearScreen();audioFeatures.reset();project=next;nameDirty=false;selected=null;playhead=0;proxyGeneration++;proxies.clear();lutCache.clear();currentVideo='';currentAudio='';video.removeAttribute('src');audio.removeAttribute('src');render()}
  async function switchProject(payload){$('projects-error').textContent='';if(textTrack.hasDrafts()){$('projects-error').textContent='請先儲存文字軌正在編輯的內容。';return}pendingActions++;try{const result=await api('/api/projects',payload);adoptProject(result.project);$('projects-dialog').close();notify('已切換專案')}catch(e){$('projects-error').textContent=e.message}finally{pendingActions--}}
  $('projects-open').onclick=showProjects;$('project-new').onclick=()=>switchProject({action:'new',name:$('projects-name').value.trim()||'未命名專案'});$('project-copy').onclick=()=>{const name=$('projects-name').value.trim()||`${project.name.slice(0,97)} 副本`;switchProject({action:'save_as',name})};
  async function useProjectFile(action,path){
    if(!path){$('projects-error').textContent='請選擇或輸入專案檔案路徑';return}
    $('projects-error').textContent='';pendingActions++;
    try{const result=await api('/api/project-file',{action,path});if(action==='import'){
      adoptProject(result.project);const missing=Array.isArray(result.missing_media)?result.missing_media:[];
      if(missing.length){$('projects-error').textContent=`已開啟專案，但找不到 ${missing.length} 個素材：${missing.join('、')}。請先恢復素材檔案。`;notify('已開啟專案，部分素材不存在',true)}
      else{$('projects-dialog').close();notify('已開啟專案檔，原有專案仍保留')}
    }else{$('projects-dialog').close();notify('專案檔已儲存')}
    }catch(e){$('projects-error').textContent=e.message}finally{pendingActions--}
  }
  async function chooseProjectFile(action){
    $('projects-error').textContent='';
    const buttons=['project-file-export','project-file-import','project-file-export-path','project-file-import-path'];buttons.forEach(id=>$(id).disabled=true);
    try{const picked=await api('/api/pick-project-file',{action});if(!picked.cancelled)await useProjectFile(action,picked.path)}
    catch(e){$('projects-error').textContent=`${e.message}；可展開「手動輸入專案檔路徑」`}
    finally{buttons.forEach(id=>$(id).disabled=false)}
  }
  $('project-file-export').onclick=()=>chooseProjectFile('export');$('project-file-import').onclick=()=>chooseProjectFile('import');
  $('project-file-export-path').onclick=()=>useProjectFile('export',$('project-file-path').value.trim());$('project-file-import-path').onclick=()=>useProjectFile('import',$('project-file-path').value.trim());
  // Checkpoints compare all changes, regardless of whether a person or an
  // agent made them. Restoring uses the exact revision that was compared.
  function checkpointStatus(message,error=false){$('checkpoint-status').textContent=message;$('checkpoint-status').classList.toggle('error',error)}
  function checkpointButtons(){
    $('checkpoint-create').disabled=checkpointBusy||!!checkpointDeleteTarget;$('checkpoint-select').disabled=checkpointBusy||!!checkpointDeleteTarget;
    $('checkpoint-compare').disabled=checkpointBusy||!!checkpointDeleteTarget||!$('checkpoint-select').value;
    $('checkpoint-restore').disabled=checkpointBusy||!!checkpointDeleteTarget||!checkpointCompared;
    $('checkpoint-delete').disabled=checkpointBusy||!!checkpointDeleteTarget||!$('checkpoint-select').value;
    $('checkpoint-confirm-restore').disabled=checkpointBusy||!checkpointCompared;
    $('checkpoint-cancel-restore').disabled=checkpointBusy;
    $('checkpoint-confirm-delete').disabled=checkpointBusy||!checkpointDeleteTarget;$('checkpoint-cancel-delete').disabled=checkpointBusy;
  }
  function invalidateCheckpointComparison(message=''){
    checkpointCompared=null;checkpointDeleteTarget=null;$('checkpoint-confirm').hidden=true;$('checkpoint-delete-confirm').hidden=true;$('checkpoint-results').replaceChildren();checkpointButtons();if(message)checkpointStatus(message,true);
  }
  async function loadCheckpointList(preferred=''){
    const owner=checkpointProjectId,result=await api('/api/checkpoints');
    if(owner!==checkpointProjectId||owner!==project?._project_id||result.project_id!==owner)throw Error('專案已切換，請重新開啟修改對照。');
    const select=$('checkpoint-select'),list=Array.isArray(result.checkpoints)?result.checkpoints:[];checkpointCatalog=list;select.replaceChildren();
    const valid=[];
    for(const entry of list){if(!entry||typeof entry.id!=='string')continue;const option=document.createElement('option');option.value=entry.id;const timestamp=entry.created_at?Date.parse(entry.created_at):NaN;const when=Number.isFinite(timestamp)?new Date(timestamp).toLocaleString('zh-TW'):'';option.textContent=`${String(entry.label||'檢查點').slice(0,100)}${when?` · ${when}`:''}${entry.error?'（無法讀取）':''}`;option.disabled=!!entry.error;select.append(option);if(!entry.error)valid.push(entry.id)}
    select.value=valid.includes(preferred)?preferred:(valid[0]||'');
    if(!list.length){const option=document.createElement('option');option.value='';option.textContent='尚無檢查點';select.append(option);select.value=''}
    checkpointButtons();return list.length;
  }
  async function showCheckpoints(){
    if(analysisRunning||analysisSaveBusy||analysisUnsaved){const message=analysisRunning?'請等分析完成或放棄等待，再開啟修改對照。':analysisSaveBusy?'候選正在儲存，完成後再開啟修改對照。':'請先儲存或放棄未儲存的候選。';setAnalysisStatus(message,true);notify(message,true);return}
    if(screenDirty&&!await saveScreen())return;if(!await commitProjectName())return;
    checkpointProjectId=project._project_id;checkpointSequence++;invalidateCheckpointComparison();$('checkpoint-name').value='';$('checkpoints-dialog').showModal();checkpointBusy=true;checkpointButtons();checkpointStatus('正在讀取檢查點…');
    try{const count=await loadCheckpointList();checkpointStatus(count?'選擇檢查點後查看修改對照。':'尚無檢查點，可先建立一個。')}catch(e){checkpointStatus(e.message,true)}finally{checkpointBusy=false;checkpointButtons()}
  }
  $('checkpoints-open').onclick=showCheckpoints;
  $('checkpoints-close').onclick=()=>{if(!checkpointBusy)$('checkpoints-dialog').close()};
  $('checkpoints-dialog').addEventListener('close',()=>{checkpointSequence++;checkpointProjectId=null;invalidateCheckpointComparison()});
  $('checkpoint-select').addEventListener('change',()=>invalidateCheckpointComparison('選擇已變更，請重新比較。'));
  $('checkpoint-create').onclick=async()=>{
    if(checkpointBusy||checkpointProjectId!==project?._project_id)return;
    const label=$('checkpoint-name').value.trim()||'檢查點',sequence=checkpointSequence;
    checkpointBusy=true;checkpointButtons();checkpointStatus('正在建立檢查點…');pendingActions++;
    try{const result=await api('/api/checkpoints',{action:'create',label});if(sequence!==checkpointSequence||checkpointProjectId!==project?._project_id)return;invalidateCheckpointComparison();await loadCheckpointList(result.checkpoint?.id||'');$('checkpoint-name').value='';checkpointStatus('檢查點已建立；可繼續剪輯後再比較。')}
    catch(e){if(sequence===checkpointSequence)checkpointStatus(e.message,true)}finally{pendingActions--;checkpointBusy=false;checkpointButtons()}
  };
  function checkpointValue(value){if(value===null||value===undefined)return '—';if(typeof value==='object')return String(value.summary||'內容已變更');return String(value).slice(0,200)}
  const checkpointFields={name:'名稱',width:'寬度',height:'高度',fps:'影格率',start:'開始時間',in:'來源入點',out:'來源出點',track:'軌道',text:'文字',duration:'長度',screening:'篩選標記',analysis:'素材分析',rotation:'旋轉',volume:'音量',speed:'速度',speed_curve:'速度曲線',keyframes:'關鍵影格'};
  function checkpointField(key){return checkpointFields[key]||String(key)}
  function appendCheckpointGroup(title,items){
    if(!items.length)return;const group=document.createElement('section'),heading=document.createElement('h3'),list=document.createElement('ul');group.className='checkpoint-group';heading.textContent=title;group.append(heading);
    for(const text of items){const li=document.createElement('li');li.textContent=text;list.append(li)}group.append(list);$('checkpoint-results').append(group);
  }
  function renderCheckpointDiff(changes){
    const root=$('checkpoint-results');root.replaceChildren();let total=0;
    const settings=Array.isArray(changes?.settings)?changes.settings:[];
    if(settings.length){total+=settings.length;appendCheckpointGroup('專案設定',settings.map(s=>`${checkpointField(s.field)}：${checkpointValue(s.before)} → ${checkpointValue(s.after)}`))}
    for(const [key,title] of [['media','素材'],['clips','時間軸片段'],['texts','文字']]){
      const section=changes?.[key]||{},items=[];
      for(const [kind,label] of [['added','新增'],['removed','移除'],['modified','修改']]){
        const rows=Array.isArray(section[kind])?section[kind]:[];const count=Number(section.counts?.[kind]);total+=Number.isFinite(count)?count:rows.length;
        for(const row of rows){if(!row||typeof row!=='object')continue;let name=String(row.label||row.id||'未命名');if(key==='clips'&&name===row.id){const clip=project?.clips.find(c=>c.id===row.id);name=clip?mFor(clip.media_id)?.name||name:name}name=name.slice(0,120);const fields=kind==='modified'&&Array.isArray(row.fields)&&row.fields.length?`（${row.fields.map(checkpointField).join('、')}）`:'';items.push(`${label}：${name}${fields}`)}
      }
      appendCheckpointGroup(title,items);
    }
    if(changes?.truncated)appendCheckpointGroup('顯示限制',['部分項目數量過多，只顯示前面的項目。']);
    if(!total)appendCheckpointGroup('目前沒有修改',['與此檢查點相比，專案內容沒有變化。']);
  }
  $('checkpoint-compare').onclick=async()=>{
    const id=$('checkpoint-select').value,owner=project?._project_id,revision=project?._revision,sequence=checkpointSequence;
    if(checkpointBusy||!id||owner!==checkpointProjectId)return;
    checkpointBusy=true;invalidateCheckpointComparison();checkpointButtons();checkpointStatus('正在比較目前專案…');pendingActions++;
    try{const result=await api('/api/checkpoints',{action:'compare',checkpoint_id:id});if(sequence!==checkpointSequence||owner!==project?._project_id||revision!==project?._revision||id!==$('checkpoint-select').value)throw Error('專案或檢查點已變更，請重新比較。');
      if(!result.changes||typeof result.changes!=='object')throw Error('無法讀取修改對照。');renderCheckpointDiff(result.changes);checkpointCompared={projectId:owner,revision,checkpointId:id};checkpointStatus('對照包含你與 AI 的所有修改。');
    }catch(e){invalidateCheckpointComparison();if(sequence===checkpointSequence)checkpointStatus(e.message,true)}finally{pendingActions--;checkpointBusy=false;checkpointButtons()}
  };
  $('checkpoint-restore').onclick=()=>{
    if(!checkpointCompared||checkpointBusy)return;
    if(checkpointCompared.projectId!==project?._project_id||checkpointCompared.revision!==project?._revision||checkpointCompared.checkpointId!==$('checkpoint-select').value){invalidateCheckpointComparison('專案已有新修改，請重新比較。');return}
    $('checkpoint-confirm').hidden=false;checkpointStatus('確認後將還原所有修改；這項還原可復原。');
  };
  $('checkpoint-cancel-restore').onclick=()=>{$('checkpoint-confirm').hidden=true;checkpointStatus('已取消還原；對照仍可查看。')};
  $('checkpoint-delete').onclick=()=>{
    const id=$('checkpoint-select').value,entry=checkpointCatalog.find(item=>item.id===id);
    if(checkpointBusy||checkpointDeleteTarget||!id||!entry||entry.error||checkpointProjectId!==project?._project_id)return;
    checkpointDeleteTarget={projectId:project._project_id,revision:project._revision,checkpointId:id};$('checkpoint-confirm').hidden=true;$('checkpoint-delete-target').textContent=String(entry.label||'檢查點').slice(0,100);$('checkpoint-delete-confirm').hidden=false;checkpointButtons();checkpointStatus('請確認是否刪除檢查點。');
  };
  $('checkpoint-cancel-delete').onclick=()=>{checkpointDeleteTarget=null;$('checkpoint-delete-confirm').hidden=true;checkpointButtons();checkpointStatus('已取消刪除。')};
  $('checkpoint-confirm-delete').onclick=async()=>{
    const target=checkpointDeleteTarget,sequence=checkpointSequence;
    if(!target||checkpointBusy||target.projectId!==project?._project_id||target.revision!==project?._revision||target.checkpointId!==$('checkpoint-select').value){invalidateCheckpointComparison('專案已有新修改，請重新選擇檢查點。');return}
    checkpointBusy=true;checkpointButtons();checkpointStatus('正在刪除檢查點…');pendingActions++;
    try{await api('/api/checkpoints',{action:'delete',checkpoint_id:target.checkpointId});if(sequence!==checkpointSequence)return;invalidateCheckpointComparison();
      try{await loadCheckpointList();checkpointStatus('檢查點已刪除；目前專案未變動。')}catch(e){checkpointStatus(`檢查點已刪除，但清單未能更新：${e.message}`,true)}
    }catch(e){checkpointDeleteTarget=null;$('checkpoint-delete-confirm').hidden=true;if(sequence===checkpointSequence)checkpointStatus(e.message,true)}finally{pendingActions--;checkpointBusy=false;checkpointButtons()}
  };
  $('checkpoint-confirm-restore').onclick=async()=>{
    const compared=checkpointCompared,sequence=checkpointSequence;
    if(!compared||checkpointBusy||compared.projectId!==project?._project_id||compared.revision!==project?._revision||compared.checkpointId!==$('checkpoint-select').value){invalidateCheckpointComparison('專案已有新修改，請重新比較。');return}
    checkpointBusy=true;checkpointButtons();checkpointStatus('正在還原檢查點…');pendingActions++;
    try{const result=await api('/api/checkpoints',{action:'restore',checkpoint_id:compared.checkpointId});if(sequence!==checkpointSequence)return;if(!result.project||result.project._project_id!==compared.projectId)throw Error('還原結果不屬於原專案。');
      adoptProject(result.project);checkpointProjectId=project._project_id;invalidateCheckpointComparison();const missing=Array.isArray(result.missing_media)?result.missing_media:[];
      checkpointStatus(missing.length?`已還原，但有 ${missing.length} 個素材找不到：${missing.map(String).join('、')}。還原可使用復原撤銷。`:'已還原檢查點；可使用復原撤銷。',missing.length>0);notify(missing.length?'已還原，但部分素材找不到':'已還原檢查點',missing.length>0);
    }catch(e){invalidateCheckpointComparison();if(sequence===checkpointSequence)checkpointStatus(`${e.message} 請重新比較後再試。`,true)}finally{pendingActions--;checkpointBusy=false;checkpointButtons()}
  };
  const beatTools=window.createBeatMarkers({
    getProject:()=>project, getTime:()=>playhead, getScale:()=>pixelsPerSecond,
    getDuration:()=>allDuration(), save:times=>act({action:'beat_markers',times}),
    seek:time=>{pause();playhead=time;renderPreview()}
  });
  {
    const dialog=$('reel-dialog');
    const bridge={
      project:()=>project,time:()=>playhead,api,notify,
      async ready(){
        pause();await actionQueue;
        if(!project||pendingActions||textTrack.hasDrafts()||screenDirty||!await commitProjectName())
          throw Error('請先完成正在編輯的內容。');
        switchWorkspace('edit');
      },
    async insertVoice(p,body){
      if(p!==project || pendingActions || textTrack.hasDrafts()) throw Error('專案已變更，請重開工具。');
      pendingActions++;
      try {
        const result=await api('/api/voice/apply',{...body,project_id:p._project_id,revision:p._revision});
        project=result.project;
        selected={kind:'clip',id:result.clip.id};
        playhead=result.clip.start;
        render();
        saveStatus('已自動儲存');
        notify('已加入旁白軌 '+result.clip.track+'，可在片段屬性調整或復原。');
      } finally {pendingActions--}
    },
    };
    const voice=window.createPersonalVoice({dialog,bridge,current:()=>project,
      time:s=>s.toFixed(2)+' 秒',report:(msg,bad=false)=>{
        $('reel-status').textContent=msg;
        $('reel-status').classList.toggle('error',bad);
      }});
    $('reel-open').onclick=async()=>{
      $('project-menu').open=false;
      try{await bridge.ready();dialog.showModal();await voice.open()}
      catch(e){notify(e.message,true)}
    };
    $('reel-close').onclick=()=>dialog.close();
    dialog.addEventListener('close',voice.leave);
  }
  const qualityTools=window.createQualityTools({getProject:()=>project,request:api,beforeStart:()=>actionQueue,seek:(time)=>{pause();switchWorkspace('edit');playhead=Math.max(0,Math.min(allDuration(),time));renderPreview();}});
  document.querySelector('.quality-check').hidden=true;
  window.createPublicAssetsUI({getProject:()=>project,request:api,applyProject:p=>{project=p;render()},notify,waitForEdits:()=>actionQueue,isSupported:()=>editorCapabilities.public_assets===true});
  window.createSpotdlUI({
    request:api,
    importTrack:async(filename,add_to_timeline)=>{
      if(!project)throw Error('請先等專案載入。');
      const owner=project._project_id;
      pause();
      const start=playhead;
      if(!await actionQueue||project?._project_id!==owner)throw Error('專案已切換或尚未儲存，請重新載入後再試。');
      pendingActions++;
      try{
        const result=await api('/api/spotdl/import',{filename,add_to_timeline,start,project_id:owner,revision:project._revision});
        if(project?._project_id!==owner)throw Error('專案已切換，請重新整理。');
        project=result.project;
        render();
        return result;
      }finally{pendingActions--}
    },
  });
  const asrUI=window.createLocalAsrUI({getProject:()=>project,request:api,applyProject:p=>{project=p;render()},notify,selectedClip:()=>selected?.kind==='clip'?project?.clips.find(c=>c.id===selected.id):null});if(asrUI?.button)asrUI.button.disabled=true;
  $('subtitle-open').onclick=()=>{$('subtitle-error').textContent='';$('subtitle-path').value='';$('subtitle-dialog').showModal()};
  $('subtitle-submit').onclick=async e=>{e.preventDefault();const action=$('subtitle-action').value,path=$('subtitle-path').value.trim();if(!path){$('subtitle-error').textContent='請輸入 SRT 檔案完整路徑';return}$('subtitle-error').textContent='';pendingActions++;try{const result=await api('/api/subtitles',{action,path});if(result.project){project=result.project;render()}$('subtitle-dialog').close();const count=result.count??result.imported??0;const overlaps=Array.isArray(result.overlaps)?result.overlaps.length:0;const cross=Array.isArray(result.existing_overlaps)?result.existing_overlaps.length:0;const detail=action==='import'?`${overlaps?`；匯入字幕內有 ${overlaps} 組重疊`:''}${cross?`；與既有文字有 ${result.existing_overlaps_truncated?'至少 ':''}${cross} 組重疊`:''}`:`${overlaps?`；有 ${overlaps} 組字幕時間重疊`:''}`;notify(`${action==='import'?'已匯入':'已匯出'} ${count} 條字幕${detail}`)}catch(err){$('subtitle-error').textContent=err.message}finally{pendingActions--}};
  $('import-open').onclick=()=>{$('import-dialog').showModal();$('import-path').focus()};$('import-submit').onclick=async e=>{e.preventDefault();const path=$('import-path').value.trim();if(!path){notify('請輸入本機檔案路徑',true);return}try{const result=await api('/api/import',{path});project=result.project;$('import-dialog').close();$('import-path').value='';render();notify('素材已匯入本機專案')}catch(err){notify(err.message,true)}};
  $('settings-open').onclick=()=>{if(!project)return;$('settings-width').value=project.width;$('settings-height').value=project.height;$('settings-fps').value=project.fps;$('settings-proxy-gpu').checked=proxyGpuPreference;$('settings-error').textContent='';$('settings-dialog').showModal()};
  $('settings-submit').onclick=async e=>{e.preventDefault();const width=Number($('settings-width').value),height=Number($('settings-height').value),fps=Number($('settings-fps').value);if(!Number.isInteger(width)||!Number.isInteger(height)||width<64||height<64||width>3840||height>3840||width%2||height%2||!Number.isInteger(fps)||fps<1||fps>60){$('settings-error').textContent='寬高須為 64–3840 的偶數，FPS 須為 1–60 的整數。';return}if(await act({action:'settings',width,height,fps})){const stored=saveProxyGpuPreference($('settings-proxy-gpu').checked);$('settings-dialog').close();notify(stored?'專案設定與預覽偏好已儲存':'專案設定已儲存，但瀏覽器無法保存預覽偏好',!stored)}else{$('settings-error').textContent='設定未儲存，請檢查輸入後再試。'}};
  $('export').onclick=async()=>{if(!editorCapabilities.portrait_reframe&&hasSavedReframe()){notify('此專案包含新版構圖位移，請先重啟本機服務並重新整理，避免匯出遺失位移。',true);return}if(!await commitProjectName())return;$('export-dialog').showModal();await window.exportOptions.open(project,{portrait:portraitPreview&&!project.output_rotation});if(editorCapabilities.quality_check)qualityTools?.open()};$('export-submit').onclick=async e=>{e.preventDefault();const status=$('export-status');status.classList.remove('error');try{const selection=window.exportOptions.payload();status.textContent='正在開始匯出…';qualityTools.showExportAudio(null);await api('/api/export',selection);$('export-submit').disabled=true;pollExport()}catch(err){status.textContent=err.message;status.classList.add('error')}};
  async function pollExport(){try{const job=await api('/api/export');const status=$('export-status');const processing=job.acceleration==='gpu_preferred'?'GPU 優先處理（依素材格式）':job.acceleration==='cpu_fallback'?'GPU 畫面處理不可用，已改用 CPU':job.acceleration==='cpu'?'CPU 畫面處理':'';if(job.status==='running'){status.textContent=job.phase==='checking_audio'?'影片已寫入，正在檢查實際輸出音訊…':`正在匯出${typeof job.progress==='number'?` · ${Math.round(job.progress)}%`:''}${processing?` · ${processing}`:''}…`;setTimeout(pollExport,1000)}else{$('export-submit').disabled=false;if(job.status==='completed'||job.status==='done'||job.status==='success'){status.textContent=`${job.over_limit?'超過交付容量，請縮小後再上傳':'匯出完成'}${job.delivery_bytes?' · '+(job.delivery_bytes/1e6).toFixed(2)+' MB ':''}${job.partial_export?` · 局部重算 ${job.render_range[0].toFixed(2)}–${job.render_range[1].toFixed(2)} 秒，沿用 ${job.reused_frames} 格及原音軌`:job.partial_fallback?' · 已改用完整匯出':''}：${job.path}${processing?`（${processing}）`:''}`;qualityTools.showExportAudio(job);notify(job.over_limit?'檔案超出交付容量，請重新調整':'影片已匯出',!!job.over_limit)}else{status.textContent=job.error||'匯出未完成';status.classList.add('error')}}}catch(e){$('export-submit').disabled=false;$('export-status').textContent=e.message;$('export-status').classList.add('error')}}
  $('project-name').maxLength=100;
  $('project-name').title='專案名稱（修改後按 Enter 或離開輸入框會自動儲存）';
  $('save-state').setAttribute('aria-live','polite');
  $('project-name').addEventListener('input',()=>{nameDirty=true;saveStatus('名稱尚未儲存')});
  $('project-name').addEventListener('change',()=>{void commitProjectName()});
  $('project-name').addEventListener('keydown',e=>{if(e.key==='Enter'){e.preventDefault();void commitProjectName(true);e.currentTarget.blur()}else if(e.key==='Escape'){e.preventDefault();nameDirty=false;e.currentTarget.value=project?.name||'';saveStatus('已自動儲存');e.currentTarget.blur()}});
  const projectWorkspaceUI = window.createProjectWorkspace({
    projectId: () => project?._project_id,
    request: async (path, body) => {
      if (body === undefined) return api(path);
      pendingActions++;
      try { return await api(path, body); }
      finally { pendingActions--; }
    },
    beforeSave: async () => {
      if (textTrack.hasDrafts()) {
        notify('文字軌有未儲存的修改，請先按「儲存這句」。', true);
        return false;
      }
      await actionQueue;
      return commitProjectName();
    },
    saveStatus, notify,
  });
  document.addEventListener('keydown',e=>{if(activeWorkspace==='media'||e.target.matches('input,textarea,select')||document.querySelector('dialog[open]'))return;if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='z'){e.preventDefault();if(e.shiftKey){if(!$('redo').disabled)$('redo').click()}else if(!$('undo').disabled)$('undo').click()}else if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='y'){e.preventDefault();if(!$('redo').disabled)$('redo').click()}else if(e.code==='Space'){e.preventDefault();togglePlay()}else if(activeWorkspace==='edit'&&e.key.toLowerCase()==='s'&&!e.ctrlKey&&!e.metaKey){e.preventDefault();$('split').click()}});
  const primaryPlayers=new WeakSet();
  function listenToPrimary(player){
    if(primaryPlayers.has(player))return;
    primaryPlayers.add(player);
    player.addEventListener('error',()=>{if(player===video&&player.error&&currentVideo)notify('瀏覽器無法預覽此影片格式；可嘗試使用 H.264 影片。',true);});
    for(const event of ['loadedmetadata','loadeddata','seeked']){
      player.addEventListener(event,()=>{if(player===video)renderPreview();});
    }
  }
  listenToPrimary(video);
  image.addEventListener('load',renderPreview);audio.addEventListener('loadedmetadata',renderPreview);
  window.addEventListener('resize',()=>{if(project)renderPreview()});
  async function importBundledAsset(endpoint, body, message) {
    const owner=project?._project_id;
    await actionQueue;
    if(!owner||project?._project_id!==owner)throw Error('專案已切換，請再試一次');
    pendingActions++;
    try {
      const result=await api(endpoint,body);
      if(project?._project_id!==owner)throw Error('專案已切換，請重新整理');
      project=result.project;
      render();
      notify(message);
      return result.media;
    } finally { pendingActions--; }
  }
  window.bundledEditor = {
    getProject:()=>project,
    playhead:()=>playhead,
    makeTransition:body=>importBundledAsset('/api/transition-assets',body,'轉場已加入專案素材庫'),
    waitForEdits:async()=>{
      const failures=actionFailures;
      blurInspector();
      let queue,ok;
      do{queue=actionQueue;ok=await queue}while(queue!==actionQueue);
      if(!ok||actionFailures!==failures||lastActionError)throw Error(`編輯尚未儲存${lastActionError?`：${lastActionError}`:''}，請先修正後再查看標註。`);
      if(nameSave&&!await nameSave)throw Error('專案名稱未儲存，請先修正後再查看標註。');
      if(nameDirty)throw Error('專案名稱尚未儲存，請先儲存後再查看標註。');
      if(screenSaving&&!await screenSaving)throw Error('素材標記未儲存，請先修正後再查看標註。');
      if(screenDirty)throw Error('素材標記尚未儲存，請先儲存後再查看標註。');
    },
    saveLutSource:async(source,remove,owner)=>{
      await window.bundledEditor.waitForEdits();
      pendingActions++;
      try{
        const result=await api('/api/action',{
          action:'lut_source', source, remove, project_id:owner._project_id, revision:owner._revision,
        });
        if(project?._project_id!==result.project._project_id)throw Error('專案已切換，請重新讀取標註。');
        if(result.project._revision>=project._revision){project=result.project;render()}
        return project;
      }finally{pendingActions--}
    },
    pausePreview:pause,
    importSound:path=>importBundledAsset('/api/import',{path},'音效已加入素材庫'),
    importTemplate:id=>importBundledAsset('/api/ride-templates/import',{id},'特效素材已加入素材庫')
  };
  continuousReview=window.createContinuousReview?.({getContext:()=>({projectId:project?._project_id,revision:project?._revision,media:screenProjectId===project?._project_id?mFor(screenMediaId):null}),request:api})||null;
  api('/api/capabilities').then(c=>{editorCapabilities.replace_clip_media=c?.replace_clip_media===true;editorCapabilities.gif_sheet_creation=c?.gif_sheet_creation===true;editorCapabilities.gif_frame_edit=c?.gif_frame_edit===true;updateGifSheetButton();eventReview.setEditorialSupported(c?.editorial_screening===true);editorCapabilities.portrait_reframe=c?.portrait_reframe===true;editorCapabilities.continuous_review=c?.continuous_review===true;editorCapabilities.caption_binding=c?.caption_binding===true;editorCapabilities.speech_captions=c?.speech_captions===true;editorCapabilities.quality_check=c?.quality_check===true;editorCapabilities.media_tags=c?.media_tags===true;editorCapabilities.public_assets=c?.public_assets===true;editorCapabilities.beat_markers=c?.beat_markers===true;editorCapabilities.output_rotation=c?.output_rotation===true;editorCapabilities.text_animation=c?.text_animation===true;editorCapabilities.text_styles=c?.text_styles===true}).catch(()=>{}).finally(()=>{capabilityChecked=true;beatTools.setSupported(editorCapabilities.beat_markers);if(project)renderTimeline();$('screen-tags').disabled=!editorCapabilities.media_tags;$('screen-tags-hint').textContent=editorCapabilities.media_tags?'每行填一個標籤，例如場景、人物、活動或畫面狀態；依實際檢查結果標記。':'本機服務尚未支援分類標籤，重新啟動新版服務後即可使用。';document.querySelector('.quality-check').hidden=!editorCapabilities.quality_check;if(asrUI?.button)asrUI.button.disabled=!editorCapabilities.speech_captions;cropToggle.hidden=!editorCapabilities.portrait_reframe;sourceToolbar.hidden=!editorCapabilities.portrait_reframe;$('continuous-review').hidden=!editorCapabilities.continuous_review;updateCapabilityWarning();textTrack.render();if(project){renderInspector();renderPreview()}});
  api('/api/fonts').then(x=>{
    if (Array.isArray(x.fonts) && x.fonts.length) fonts = x.fonts;
    if (Array.isArray(x.used_font_ids)) usedFontIds = x.used_font_ids;
    if (project) renderInspector();
    textTrack.render();
  }).catch(()=>{});
  api('/api/luts').then(x=>{if(Array.isArray(x.presets)){lutPresets=x.presets;if(project){renderInspector();renderPreview()}}}).catch(()=>{});
  reviewView = window.createReviewView({
    project:()=>project, time:()=>playhead, duration:allDuration, presets:()=>lutPresets,
    pause, repaint:renderPreview, seek:t=>{pause();playhead=t;renderPreview();},
    save:changes=>act({action:'global_grade',changes}),
    canRotate:()=>editorCapabilities.output_rotation===true,
    saveRotation:output_rotation=>act({action:'settings',output_rotation}),
  });
  api('/api/project').then(p=>{
    project=p;
    const params=new URLSearchParams(location.search), at=Number(params.get('preview'));
    if(params.has('preview') && Number.isFinite(at) && (!params.has('project')||params.get('project')===p._project_id)){
      playhead=Math.max(0,Math.min(at,allDuration()));
    }
    render();
  }).catch(e=>notify(`無法連線本機服務：${e.message}`,true));
  // Load the workbench only on the first request. Preview-only tabs never need it.
  $('studio-open').onclick=async()=>{
    const button=$('studio-open');
    button.disabled=true;
    try{
      if(!window.createStudio)await new Promise((resolve,reject)=>{
        const script=document.createElement('script');
        script.src='/studio.js?v=1';script.onload=resolve;script.onerror=reject;
        document.head.append(script)
      });
      window.createStudio({project:()=>project,current:()=>selected?.kind==='clip'?selected.id:null,
    time:()=>playhead, durationOf, api, pause, showCheckpoints, ready:async()=>{await actionQueue;return commitProjectName()},
    send:async body=>{if(!await act(body))throw Error(lastActionError||'未套用')},
    jump:(time,id)=>{pause();switchWorkspace('edit');playhead=Math.max(0,Math.min(allDuration(),time));if(id)selected={kind:'clip',id};render();renderPreview()}});
      button.disabled=false;
      button.click()
    }catch(e){notify('製作台暫時無法開啟，請重試',true)}
    finally{button.disabled=false}
  };
  function canSyncProject() {
    return !!project && !pendingActions && !dragging && !textGestures.isDragging() &&
      !screenDirty && !analysisUnsaved && !nameDirty && !textTrack.hasDrafts() &&
      !document.activeElement?.matches('input,textarea,select') && !document.querySelector('dialog[open]');
  }
  function projectSyncPath(previous) {
    if (!previous?._editor_instance) return '/api/project';
    const params = new URLSearchParams({if_project:previous._project_id,
      if_revision:String(previous._revision),if_instance:previous._editor_instance});
    return '/api/project?' + params;
  }
  let projectSyncBusy = false;
  async function syncActiveProject() {
    if (projectSyncBusy || !canSyncProject()) return;
    projectSyncBusy = true;
    const previous = project;
    try {
      let fresh = await api(projectSyncPath(previous));
      if (project !== previous || !canSyncProject()) return;
      if (fresh._unchanged === true) {
        if (fresh._editor_instance === previous._editor_instance &&
            fresh._project_id === previous._project_id && fresh._revision === previous._revision) return;
        fresh = await api('/api/project');
        if (project !== previous || !canSyncProject() || fresh._unchanged === true) return;
      }
      if (JSON.stringify(fresh) === JSON.stringify(previous)) return;
      if (fresh._project_id !== previous._project_id) adoptProject(fresh);
      else { project = fresh; syncScreenFields(); render(); }
      notify('已同步 AI 對專案的修改');
    } catch (_) {} finally { projectSyncBusy = false; }
  }
  setInterval(syncActiveProject,2500);
})();
