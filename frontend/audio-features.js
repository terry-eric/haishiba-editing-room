/* Local waveform and synchronized preview audio. No media leaves localhost. */
window.createAudioFeatures = function({ getProject, sourceAt, rateAt, durationOf, fadeFactor, onWaveReady, allowsTrack = () => true }) {
  const waves = new Map();
  const tracks = new Map();
  const separationJobs = new Map();

  function requestWave(media) {
    if (!media?.has_audio || waves.has(media.id)) return;
    waves.set(media.id, { status:'running' });
    const poll = async () => {
      try {
        const res = await fetch(`/api/waveform/${encodeURIComponent(media.id)}`);
        const state = await res.json();
        if (!res.ok) throw Error(state.error || '波形取得失敗');
        waves.set(media.id, state);
        if (state.status === 'running') setTimeout(poll, 1200);
        else onWaveReady?.();
      } catch (err) { waves.set(media.id,{status:'failed',error:err.message}); onWaveReady?.(); }
    };
    poll();
  }

  function drawWaveform(element, media, clip) {
    if (!media?.has_audio) return;
    requestWave(media);
    const state=waves.get(media.id);
    if(state?.status !== 'ready' || !state.peaks?.length) return;
    const canvas=document.createElement('canvas');canvas.className='audio-waveform';
    canvas.style.cssText='position:absolute;inset:0;width:100%;height:100%;pointer-events:none;opacity:.42;z-index:0';
    const width=Math.max(1,Math.min(4096,Math.ceil(parseFloat(element.style.width)||100)));
    canvas.width=width;canvas.height=48;
    const ctx=canvas.getContext('2d');if(!ctx)return;
    ctx.strokeStyle='#c0ebd6';ctx.lineWidth=1;ctx.beginPath();
    const length=durationOf(clip), duration=state.duration||media.duration||1;
    for(let x=0;x<width;x++){
      const elapsed=(x/(Math.max(width-1,1)))*length;
      const source=typeof sourceAt==='function'?sourceAt(clip,elapsed):clip.in+elapsed*(clip.speed||1);
      const index=Math.max(0,Math.min(state.peaks.length-1,Math.floor(source/duration*state.peaks.length)));
      const height=Math.max(1,(state.peaks[index]||0)*22);
      ctx.moveTo(x+.5,24-height);ctx.lineTo(x+.5,24+height);
    }
    ctx.stroke();element.prepend(canvas);
  }

  function synchronize(time, playing, waiting, excluded = []) {
    const project=getProject();if(!project){pauseAll();return}
    const skip=new Set(excluded.filter(Boolean));
    const active=project.clips.filter(c=>{
      const m=project.media.find(x=>x.id===c.media_id);
      return m?.has_audio && !skip.has(c.id) && (!c.playback_mode || c.playback_mode==='normal') && time>=c.start && time<c.start+durationOf(c);
    });
    const ids=new Set(active.map(c=>c.id));
    for(const [id, el] of tracks) if(!ids.has(id)){el.pause();el.removeAttribute('src');el.load();tracks.delete(id)}
    for(const c of active){
      let el=tracks.get(c.id);
      if(!el){el=document.createElement('audio');el.preload='auto';el.src=`/api/media/${encodeURIComponent(c.media_id)}`;tracks.set(c.id,el)}
      const elapsed=time-c.start, length=durationOf(c);
      const desired=typeof sourceAt==='function'?sourceAt(c,elapsed):c.in+elapsed*(c.speed||1);
      // HTML audio cannot play a negative rate. Reverse/freeze preview is muted;
      // the export engine performs the actual audio transformation.
      const rate=typeof rateAt==='function'?rateAt(c,elapsed):(c.speed||1);
      if(!Number.isFinite(rate)||rate<=0){el.pause();continue}
      el.playbackRate=Math.max(.25,Math.min(4,rate));
      el.preservesPitch=!c.speed_curve?.length;
      if(Number.isFinite(el.duration)&&Math.abs(el.currentTime-desired)>(playing?.25:.08)){try{el.currentTime=desired}catch(_){}}
      const gain=fadeFactor(elapsed,length,c.audio_fade_in??0,c.audio_fade_out??0);
      el.volume=allowsTrack(c.track)?Math.min(1,Math.max(0,(c.volume??1)*gain)):0;
      if(playing&&!waiting&&el.paused)el.play().catch(()=>{});
      else if((!playing||waiting)&&!el.paused)el.pause();
    }
  }

  function pauseAll(){for(const el of tracks.values())el.pause()}
  function reset(){for(const el of tracks.values()){el.pause();el.removeAttribute('src');el.load()}tracks.clear();waves.clear()}

  function attachSeparation(root, clip, media, api, notify, importResult) {
    if (!media?.has_audio) return;
    const block=document.createElement('div');block.className='audio-separation';
    block.innerHTML='<div class="field-heading">本機人聲分離</div><p class="field-hint">以本機模型分離整段來源的人聲和伴奏；不會上傳素材。加入結果不會靜音原始音軌，可能需要將原始片段音量調為 0。</p><button type="button" class="button subtle" data-separate>開始分離</button><div class="field-hint" data-progress></div><div data-results></div>';
    root.append(block);
    const btn=block.querySelector('[data-separate]'), status=block.querySelector('[data-progress]'), results=block.querySelector('[data-results]');
    function paint(job){
      results.replaceChildren();
      if(!job){btn.disabled=false;status.textContent='';return}
      if(job.status==='running'){btn.disabled=true;status.textContent=`本機分離中 · ${job.progress??0}%`;return}
      btn.disabled=false;
      if(job.status!=='completed'){status.textContent=`分離失敗：${job.error||'未知錯誤'}`;return}
      status.textContent='分離完成，可將結果加入目前專案。';
      for(const [name,stem] of [['加入人聲','vocals'],['加入伴奏','accompaniment']]){
        const button=document.createElement('button');button.type='button';button.className='button subtle';button.textContent=name;
        button.addEventListener('click',async()=>{button.disabled=true;try{await importResult(job.job_id,stem,clip);button.textContent='已加入';}catch(e){button.disabled=false;notify(e.message,true)}});
        results.append(button);
      }
    }
    let entry=separationJobs.get(media.id);
    if(entry){entry.views.add({block,paint});paint(entry.state)}
    btn.addEventListener('click',async()=>{
      btn.disabled=true;results.replaceChildren();status.textContent='正在啟動本機聲音分離…';
      try {
        const job=await api('/api/audio/separate',{media_id:media.id});
        entry={state:job,views:new Set([{block,paint}])};separationJobs.set(media.id,entry);
        async function poll(){
          try {entry.state=await api(`/api/audio/separate/${encodeURIComponent(job.job_id)}`)}
          catch(e){entry.state={job_id:job.job_id,status:'failed',error:e.message}}
          for(const view of entry.views){if(view.block.isConnected)view.paint(entry.state);else entry.views.delete(view)}
          if(entry.state.status==='running')setTimeout(poll,1000);
        }
        poll();
      } catch(e) {btn.disabled=false;status.textContent=e.message}
    });
  }

  return {drawWaveform,synchronize,pauseAll,reset,attachSeparation};
};
