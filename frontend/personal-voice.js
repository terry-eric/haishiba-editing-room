'use strict';
// Browser manages audition only. Synthesis and WAV storage stay on the editor host.
window.createPersonalVoice=({dialog,bridge,current,report,time})=>{

  const el=id=>document.getElementById('voice-'+id);
  const text=el('script'),play=el('player'),render=el('render'),add=el('add');
  let voiceId='';
  let token=0,timer,owner=null,job=null,spoken='',available=false,sending=false,position=0;
  const rate=()=>Number(el('speed').value);
  const level=()=>Number(el('volume').value)/100;
  const trimmed=()=>el('trim').checked && job.trim_end<job.duration;
  const applying=()=>sending || job?.status==='running';
  function sync() {
    const script=text.value.trim();
    const ready=job?.status==='ready' && !job.applied && spoken===script;
    text.disabled=applying();
    render.disabled=!available || applying() || !script;
    render.textContent=applying()?'處理中…':job?.status==='ready'?'重新合成':'合成試音';
    el('count').textContent=Array.from(text.value).length+' / 3,000 字';
    el('review').hidden=!ready;
    add.disabled=!ready || sending;
    if(!ready){play.pause();return}
    play.volume=level();
    play.playbackRate=rate();
    el('level').textContent=el('volume').value+'%';
    const length=(trimmed()?job.trim_end:job.duration)/rate();
    el('point').textContent='從 '+time(position)+' 開始，片長 '+length.toFixed(2)+' 秒，結束於 '+time(position+length)+'。';
    el('trim-label').hidden=job.duration<=job.trim_end;
    el('tail').textContent='縮短尾端靜音 '+(job.duration-job.trim_end).toFixed(2)+' 秒，保留原檔';
  }
  function show(tokenAtRequest) {
    if(tokenAtRequest!==token) return;
    sync();
    if(!job) {report('輸入文字後，按「合成試音」。');return}
    if(job.status==='running') {
      const phase={joining:'正在銜接各段語音',mastering:'正在調整整段音量'}[job.phase]||
        '正在合成第 '+job.part+' / '+job.parts+' 段';
      report(phase+'，可先關閉面板，稍後回來試聽。');
      timer=setTimeout(async()=>{
        try{
          const result=await bridge.api('/api/voice/status/'+job.job_id);
          if(tokenAtRequest!==token) return;
          job=result;show(tokenAtRequest);
        }catch(e){
          if(tokenAtRequest!==token) return;
          job=null;sync();report(e.message,true);
        }
      },1600);
    } else if(job.status==='ready' && !job.applied) {
      const url='/api/voice/preview/'+job.job_id;
      if(play.getAttribute('src')!==url) play.src=url;
      el('download').href=url;
      report(spoken===text.value.trim()?(job.parts>1?'已將 '+job.parts+' 段接成一個音檔，請試聽。':'已完成試音，加入前請先聽一次。'):'文稿有變動，請重新合成。');
    } else report(job.error||'已加入時間軸。',!!job.error);
  }
  play.addEventListener('loadedmetadata',sync);
  play.addEventListener('timeupdate',()=>{
    if(job?.status==='ready' && trimmed() && play.currentTime>=job.trim_end && !play.paused){
      play.pause();play.currentTime=0;
    }
  });
  text.oninput=()=>{
    sync();
    if(job?.status==='ready') report(spoken===text.value.trim()?'可以試聽這段旁白。':'文稿有變動，請重新合成。');
  };
  el('volume').oninput=el('speed').onchange=el('trim').onchange=sync;
  render.onclick=async()=>{
    if(!available || applying()) return;
    const t=token;
    try{
      const p=current(),script=text.value.trim();
      sending=true;sync();play.pause();report('正在核對模型與參考音檔…');
      const started=await bridge.api('/api/voice/start',{voice_id:voiceId,text:script,project_id:p._project_id,revision:p._revision});
      if(owner!==p._project_id) return;
      spoken=script;job=started;el('trim').checked=true;
    }catch(e){
      if(t===token) report(e.message,true);
      return;
    }finally{sending=false;sync()}
    if(t===token) show(t);
    else if(dialog.open && !document.getElementById('reel-narrator').hidden) show(token);
  };
  add.onclick=async()=>{
    if(add.disabled || spoken!==text.value.trim()) return;
    try {
      const p=current();
      sending=true;dialog.inert=true;sync();play.pause();
      await bridge.insertVoice(p,{job_id:job.job_id,start:position,volume:level(),speed:rate(),trim:trimmed()});
      job.applied=true;
      dialog.close();
    } catch(e){report(e.message,true)}
    finally{dialog.inert=false;sending=false;sync()}
  };
  dialog.addEventListener('cancel',e=>{if(dialog.inert)e.preventDefault()});
  function leave(){
    ++token;clearTimeout(timer);play.pause();
  }
  async function open(){
    const t=++token,p=current();
    if(owner!==p._project_id){
      owner=p._project_id;job=null;spoken='';text.value='';play.removeAttribute('src');play.load();
      el('speed').value='1';el('volume').value='100';
    }
    position=bridge.time();
    available=false;sync();
    el('profile').textContent='正在核對本機語音…';
    const profile=await bridge.api('/api/voice/profile');
    if(t!==token) return;
    if(voiceId!==profile.voice_id){
      job=null;spoken='';play.pause();play.removeAttribute('src');play.load();
    }
    voiceId=profile.voice_id;
    available=profile.available;
    sync();
    if(!available){el('profile').textContent='本人語音尚未就緒';report(profile.error,true);return}
    el('profile').textContent=profile.name+' · '+profile.model;
    show(t);
  }
  window.createVoiceStudio({bridge,dialog,refresh:async()=>{leave();await open()}});
  return {open,leave};
};
