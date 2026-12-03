/* Local, read-only interval inspection. Metrics guide review, not diagnoses. */
window.createContinuousReview = function ({getContext, request}) {
  const $ = id => document.getElementById(id);
  const start = $('continuous-start'), end = $('continuous-end');
  const run = $('continuous-run'), stop = $('continuous-stop');
  const status = $('continuous-status'), list = $('continuous-results');
  const player = $('screen-video');
  let token = 0, owner = null, running = false, stopPlayback = null;
  const sameOwner = value => { const c=getContext(); return !!value && c.projectId===value.projectId && c.media?.id===value.mediaId; };
  const setStatus = (message,error=false) => {status.textContent=message;status.classList.toggle('error',error)};
  const controls = () => {run.disabled=running||getContext().media?.type!=='video';stop.hidden=!running};
  function clearPlayback() {if(stopPlayback){player.removeEventListener('timeupdate',stopPlayback);stopPlayback=null}}
  function reset() {
    token++; running=false; owner=null; clearPlayback(); list.replaceChildren();
    const c=getContext(), m=c.media;
    if(m?.type==='video'){
      const mark=Number($('screen-in').value), a=Number.isFinite(mark)&&mark>=0&&mark<Number(m.duration)?mark:0;
      start.value=a.toFixed(2); end.value=Math.min(Number(m.duration),a+30).toFixed(2);
      setStatus('選擇要檢查的範圍。');
    } else {start.value='';end.value='';setStatus(m?'連續檢查目前支援影片。':'選取影片後可檢查。')}
    controls();
  }
  function playWindow(a,b){
    clearPlayback();
    try{
      player.currentTime=a;
      stopPlayback=()=>{if(player.currentTime>=b){player.pause();clearPlayback()}};
      player.addEventListener('timeupdate',stopPlayback);
      const p=player.play(); if(p&&p.catch)p.catch(()=>{clearPlayback();setStatus('無法播放，請等待素材預覽載入後再試。',true)});
    }catch(_){clearPlayback();setStatus('無法播放，請等待素材預覽載入後再試。',true)}
  }
  function number(v){return v==null||!Number.isFinite(Number(v))?'—':Number(v).toFixed(1)}
  function draw(result){
    list.replaceChildren();
    const intro=document.createElement('p');intro.className='field-hint';
    intro.textContent=`${result.spatial_scope==='portrait_center'?'9:16 原片中心':'完整原片'}：檢查 ${number(result.start)}–${number(result.end)} 秒，${result.sample_count} 張取樣，${result.sample_fps} 張／秒。數值僅供同段比較，不代表畫面一定失焦或晃動。`;list.append(intro);
    const notable=result.notable||{};
    for(const [key,title] of [['low_detail','細節較少時刻'],['high_motion','移動較大時刻']]){
      const events=Array.isArray(notable[key])?notable[key]:[];if(!events.length)continue;
      const label=document.createElement('p');label.className='field-hint';label.textContent=`${title}（相對本段，按時間查看）`;list.append(label);
      const buttons=document.createElement('div');buttons.className='analysis-candidate-actions';
      for(const event of events){const time=Number(event.time);if(!Number.isFinite(time)||time<Number(result.start)||time>=Number(result.end))continue;
        const button=document.createElement('button');button.type='button';button.className='button subtle';button.textContent=`${time.toFixed(2)} 秒`;button.addEventListener('click',()=>{if(sameOwner(owner))playWindow(Math.max(Number(result.start),time-.5),Math.min(Number(result.end),time+1))});buttons.append(button)}
      list.append(buttons);
    }
    const windows=Array.isArray(result.windows)?result.windows:[];
    for(const w of windows){
      if(!Number.isFinite(Number(w.start))||!Number.isFinite(Number(w.end))||Number(w.end)<=Number(w.start))continue;
      const row=document.createElement('article');row.className='analysis-candidate';
      const header=document.createElement('header'), label=document.createElement('span');label.textContent=`${number(w.start)}–${number(w.end)} 秒`;header.append(label);
      const details=document.createElement('p');details.textContent=`細節 ${number(w.edge_detail_median)} · 亮度 ${number(w.brightness_median)} · 估計位移 ${number(w.motion_p95)}（縮小畫面像素）`;
      const button=document.createElement('button');button.type='button';button.className='button subtle';button.textContent='播放這一段';
      button.addEventListener('click',()=>{if(sameOwner(owner))playWindow(Number(w.start),Number(w.end))});
      row.append(header,details,button);list.append(row);
    }
    const limits=document.createElement('p');limits.className='field-hint';limits.textContent='細節少可能是雪地或夜景；移動大可能是正常運鏡。此結果無法判定主體、精彩程度或每一影格的品質。';list.append(limits);
  }
  async function poll(id,expected,version){
    if(version!==token||!sameOwner(expected))return;
    try{
      const job=await request(`/api/media/analysis/${encodeURIComponent(id)}`);
      if(version!==token||!sameOwner(expected))return;
      if(job.media_id!==expected.mediaId||job.project_id!==expected.projectId)throw Error('分析結果與目前素材不一致。');
      if(job.status==='running'||job.status==='queued'){
        const n=Number(job.progress);setStatus(`正在本機檢查${Number.isFinite(n)?` · ${Math.max(0,Math.min(100,Math.round(n)))}%`:''}…`);
        setTimeout(()=>void poll(id,expected,version),1000);return;
      }
      running=false;controls();
      if(job.status!=='completed'||!job.result||!Array.isArray(job.result.windows))throw Error(job.error||'連續檢查未完成。');
      owner=expected;draw(job.result);setStatus('檢查完成，可播放各時間段確認。');
    }catch(e){if(version!==token||!sameOwner(expected))return;running=false;controls();setStatus(e.message,true)}
  }
  run.addEventListener('click',async()=>{
    const c=getContext(), m=c.media;if(running||m?.type!=='video')return;
    const a=Number(start.value),b=Number(end.value),duration=Number(m.duration);
    if(!start.value.trim()||!end.value.trim()||!Number.isFinite(a)||!Number.isFinite(b)||a<0||b-a<.5||b-a>30||b>duration+.001){setStatus('請輸入素材範圍內的起迄時間，長度介於 0.5 至 30 秒。',true);return}
    const expected={projectId:c.projectId,mediaId:m.id},version=++token;owner=expected;running=true;list.replaceChildren();controls();setStatus('正在啟動本機檢查…');
    try{
      const job=await request('/api/media/analyze-continuous',{media_id:m.id,start:a,end:b,sample_fps:8,spatial_scope:$('continuous-scope').value,project_id:c.projectId,revision:c.revision});
      if(version!==token||!sameOwner(expected))return;
      if(!job.job_id)throw Error('未取得檢查工作編號。');
      void poll(job.job_id,expected,version);
    }catch(e){if(version!==token||!sameOwner(expected))return;running=false;controls();setStatus(e.message,true)}
  });
  stop.addEventListener('click',()=>{token++;running=false;controls();setStatus('已停止等待；本機背景檢查可能仍在執行。')});
  controls(); return {reset};
};
