'use strict';
window.createVoiceStudio = ({bridge,dialog,refresh})=>{
  const box=document.createElement('dialog');
  box.id='voice-studio';box.setAttribute('aria-labelledby','vs-heading');
  box.innerHTML='<header><div><small>PERSONAL VOICE</small><h2 id="vs-heading">建立我的聲音</h2></div><button id="vs-close" aria-label="關閉">關閉</button></header>'+
    '<div id="vs-current"></div><div class="vs-bar"><select aria-label="我的音色" id="vs-select"></select><button id="vs-new">＋ 新增音色</button></div>'+
    '<div id="vs-setup" hidden><strong>第一次使用需要安裝語音環境</strong><p>請在 Windows x64 準備支援 CUDA 的 NVIDIA 顯示卡及 20 GB 空間。按下安裝後會自動下載專用 Python、套件與模型（數 GB）。錄音留在本機。</p><button id="vs-install">安裝語音環境</button></div>'+
    '<div id="vs-notice" role="status" aria-live="polite"></div><main id="vs-body"></main>'+
    '<div id="vs-bottom">錄音和權重保存在此剪輯室的本機資料夾。同一份剪輯室的使用者能存取這些音色。</div>';
  document.body.append(box);
  const $=id=>box.querySelector('#vs-'+id),body=$('body');
  const make=(tag,content,cls)=>{const n=document.createElement(tag);if(cls)n.className=cls;if(content!=null)n.textContent=content;return n};
  const button=(label,action,cls)=>{const b=make('button',label,cls);b.type='button';b.onclick=action;return b};
  const prompts=[
    '今天想跟你分享一個小技巧，讓剪影片的過程輕鬆一點。',
    '大家好，歡迎回來！這次我們要從最簡單的操作開始。',
    '按下這個按鈕，等畫面出現，就可以開始調整了。',
    '你有沒有遇過這種情況？明明錄好了，回去一聽卻太小聲。',
    '剛走出車站，就聞到巷口那家麵包店飄出來的香味。',
    '沿著河邊慢慢走，過了第二座橋，再往右轉就是入口。',
    '如果你只有十分鐘，我建議先從這個地方試試看。',
    '這裡有三個選項，我們先聽第一個，再比較另外兩個。',
    '想不到只改了這一個設定，整個畫面就清楚多了！',
    '把音量稍微調低一點，讓旁白和背景音樂聽起來更舒服。',
    '原本打算明天再出發，沒想到下午的天氣突然放晴了。',
    '星期六上午九點，我們在圖書館門口集合，一起搭公車。',
    '用耳機聽的時候，記得也留意句子結尾的呼吸聲。',
    '我把前後兩段放在一起，你聽得出來差別在哪裡嗎？',
    '這支影片從準備到完成，大概花了兩個半小時。',
    '只要先確認好順序，接下來的步驟就很簡單了。',
    '現在看到的是原本的版本，我們一起來看看修改後的效果。',
    '晚上六點半，天空慢慢變成粉紅色，路燈也亮了起來。',
    '這次不用急著做決定，先試用幾天，再看哪個比較合適。',
    '我最喜歡的地方，是它可以把剛才的操作全部復原。',
    '以前我以為設備越貴越好，後來才發現光線更重要。',
    '先將手機固定在桌邊，鏡頭稍微往下，對準手上的零件。',
    '從零到一百，先把滑桿移到中間，看看畫面的變化。',
    '你平常習慣怎麼整理照片？我會先按照日期分成幾個資料夾。',
    '把兩顆螺絲鬆開之後，輕輕拿起上蓋，別拉到裡面的線。',
    '剛開始不用一次做完，分成幾個小段落反而比較自然。',
    '我們沿著海岸線騎了三十公里，在一間小店停下來吃午餐。',
    '打開窗戶，聽見外面的雨聲，才想起衣服還沒收。',
    '好，現在來到最關鍵的一步，請注意右上角的數字。',
    '這不是第一次遇到這個問題，所以我把處理過程記了下來。',
    '調整完成後，從頭播放一次，確認聲音和畫面都有對齊。',
    '這個角度剛好可以看到山頂，還有遠方一排小小的房子。',
    '這段路看起來很近，實際上走起來要二十多分鐘。',
    '遇到看不懂的地方，可以先暫停，再把前面那段看一次。',
    '一開始我也不太確定，直到看到結果才放心了。',
    '如果把順序換一下，會不會更容易理解呢？',
    '今天的測試到這裡，下一次我們再來挑戰更長的影片。',
    '剛才的例子很適合第一次使用這個工具的朋友。',
    '記得先把設定存起來，下次打開就可以直接接著做。',
    '謝謝你看到最後，我們下次再見！'
  ];
  let data,id='',live=null,stream=null,recorder=null,clock,limit,frame,session=0,timer,revision=0,busy=false;
  let pending=null,replace='',jobId='',ctx=null,recording=false,editing=false;
  const api=bridge.api,root='/api/voice-studio/';
  const current=()=>data?.profiles.find(p=>p.id===id);
  const running=()=>data?.job?.status==='running';
  const message=(text='',error=false)=>{$('notice').textContent=text;$('notice').classList.toggle('bad',error)};
  const controls=()=>{for(const el of [$('select'),$('new'),$('install')]) el.disabled=busy||recording||!!pending||editing||!!jobId||running()&&el===$('install')};
  function stopAudio(){for(const a of box.querySelectorAll('audio'))a.pause()}
  function discard(){
    if(pending)URL.revokeObjectURL(pending.url);
    pending=null;replace='';editing=false;controls();
  }
  function release(){
    clearInterval(clock);clearTimeout(limit);cancelAnimationFrame(frame);
    stream?.getTracks().forEach(t=>t.stop());stream=null;
    if(ctx){ctx.close().catch(()=>{});ctx=null}
  }
  function close(){
    if((recording||pending||editing)&&!confirm('還有未儲存的錄音或文字，要放棄並關閉嗎？')) return;
    if(busy)return;
    box.close();
  }
  $('close').onclick=close;
  box.addEventListener('cancel',e=>{e.preventDefault();close()});
  box.addEventListener('close',()=>{
    ++session;clearTimeout(timer);jobId='';stopAudio();
    if(recorder?.state==='recording')recorder.stop();
    recording=false;recorder=null;release();discard();
    body.replaceChildren();
  });
  window.addEventListener('pagehide',release);
  const showName=key=>key==='legacy'?'舊版音色':data.profiles.find(p=>p.id===key)?.name||'尚未套用';
  async function action(op,extra={},after){
    if(busy)return;
    busy=true;controls();message('正在儲存…');
    try{
      const p=current();
      data=await api(root+'action',{op,id,revision:p?.revision, ...extra});
      if(op==='new')id=data.id;
      if(op==='record'||op==='edit')discard();
      if(op==='activate'){await after?.();return}
      message();draw();watch();
    }catch(e){message(e.message,true)}
    finally{busy=false;controls()}
  }
  async function watch(){
    clearTimeout(timer);
    if(!box.open || !running())return;
    const stamp=session;
    timer=setTimeout(async()=>{
      try{
        const fresh=await api(root+'state');
        if(stamp!==session||!box.open)return;
        if(!busy){
          data=fresh;
          if(!recording && !pending && !editing && !jobId && (data.job?.owner===id||data.job?.owner==='setup')) draw();
          controls();
        }
      }catch(e){message('暫時讀不到進度，正在重試。',true)}
      if(stamp===session)watch();
    },2200);
  }
  $('new').onclick=()=>{id='';message();draw()};
  $('select').onchange=()=>{id=$('select').value;stopAudio();message();draw()};
  $('install').onclick=()=>{
    if(confirm('將在本機建立獨立環境並從 NuGet、PyTorch、PyPI、GitHub、Hugging Face 下載模型和套件。請預留 20 GB 空間。現在安裝嗎？'))action('setup',{confirm:true});
  };
  function draw(){
    stopAudio();body.replaceChildren();controls();
    $('current').textContent='使用中  ·  '+showName(data.active);
    $('select').replaceChildren(new Option('建立新音色',''));
    if(data.legacy)$('select').add(new Option('舊版音色 · 原有音色','legacy'));
    for(const p of data.profiles)$('select').add(new Option(p.name+(p.trained?' · 可用':' · '+p.clips.length+' 段'),p.id));
    $('select').value=id;
    $('setup').hidden=data.runtime;
    const j=data.job,p=current();
    if(j?.owner==='setup'&&running()){
      $('setup').hidden=true;
      body.append(make('h3','正在安裝語音環境'),make('p',j.phase+'。請保持剪輯室服務運作，完成後會自動更新。'));return;
    }
    if(j?.status==='failed'&&(j.owner===id||j.owner==='setup'))message(j.error,true);
    if(!id){
      const field=make('input');field.placeholder='例如 旅行旁白';field.maxLength=32;field.id='vs-name';
      const label=make('label','替新音色取名');label.htmlFor=field.id;
      const start=button('建立並開始錄音',()=>action('new',{name:field.value.trim()}),'primary');start.id='vs-create';
      body.append(make('h3','錄下你平常說話的聲音'),make('p','先逐句錄音和校對，再由本機 GPU 訓練。完成後可以試聽，滿意再切換。只錄自己的聲音，請在安靜的地方使用固定的麥克風。'),label,field,start);
      return;
    }
    if(id==='legacy'||p?.trained){audition();return}
    if(!p)return;
    if(running()&&j.owner===id){
      const smoke=j.phase==='smoke',bar=make('progress');bar.max=j.steps;bar.value=j.current;
      const cancel=button('取消訓練',()=>{if(confirm('停止這次訓練？已確認的錄音會保留。'))action('cancel',{id:j.id})});
      body.append(make('h3',smoke?'正在試跑 2 步':'正在訓練音色'),bar,make('p',j.current+' / '+j.steps+' 步 · '+(smoke?'試跑通過後會自動訓練 200 步。':'完成後即可試聽。')+' 可以先關閉面板，請保留剪輯室服務。'),cancel);
      return;
    }
    if(j?.owner===id&&j.status==='cancelled')message('已取消，保留原錄音。');
    recordPanel(p);
  }
  function recordPanel(p){
    const seconds=p.clips.reduce((n,c)=>n+c.seconds,0);
    body.innerHTML='<div class="vs-bar"><h3>錄音與校對</h3><strong id="vs-count"></strong></div>'+
     '<p>建議先錄 40 句，每句約 5–10 秒。按自己的語氣念，句子可以改，每次只留一人說話。</p>'+
     '<label for="vs-transcript">逐字稿</label><textarea id="vs-transcript" rows="2" maxlength="150"></textarea>'+
     '<div class="vs-bar"><button id="vs-rec" class="primary">開始錄音</button><meter id="vs-meter" min="0" max="1" value="0" aria-label="麥克風音量"></meter><span id="vs-duration">最多 30 秒</span></div>'+
     '<div id="vs-review" hidden><audio id="vs-player" controls></audio><label class="vs-check"><input type="checkbox" id="vs-ok"> 我已回聽，確認這是我的聲音，逐字稿和錄音一致。</label>'+
     '<div class="vs-bar"><button id="vs-again">放棄這次錄音</button><button id="vs-save" class="primary">儲存並錄下一句</button></div></div>'+
     '<div id="vs-list"></div><div id="vs-start"><p>★ 為試聽時使用的參考音。挑一段清楚自然的錄音。訓練會使用本機 GPU，完成後這份錄音清單將保留為定稿。</p>'+
     '<label class="vs-check"><input id="vs-consent" type="checkbox"> 我確認所有錄音都是本人，並同意在本機訓練。</label>'+
     '<button id="vs-train" class="primary">試跑並訓練 200 步</button></div>';
    $('count').textContent=p.clips.length+' 段 · '+Math.round(seconds)+' 秒';
    const field=$('transcript');
    field.value=prompts.find(s=>!p.clips.some(c=>c.text===s))||'';
    $('rec').onclick=()=>record();
    $('transcript').oninput=()=>{if(pending)$('ok').checked=false};
    $('again').onclick=()=>{const old=field.value;discard();draw();$('transcript').value=old;message()};
    $('save').onclick=()=>{
      if(!pending||!$('ok').checked)return message('請先回聽並核對逐字稿。',true);
      action('record',{text:field.value,replace,pcm:pending.pcm,reviewed:true});
    };
    const train=$('train');
    train.disabled=running()||!p.clips.length||!data.runtime;
    train.onclick=()=>{
      if(!$('consent').checked)return message('請先確認錄音和訓練意願。',true);
      const warning=seconds<240?'目前錄音較少，音色和發音可能不穩。':'';
      if(confirm(warning+'將以 '+p.clips.length+' 段本人錄音試跑 2 步，再訓練 200 步。確定開始？'))action('train',{confirm:true});
    };
    const list=$('list');
    if(p.clips.length)list.append(make('h4','已確認的錄音'));
    for(const [n,c] of p.clips.entries()){
      const row=make('div',null,'vs-saved');
      const title=make('span',(n+1)+' · '+c.text);
      const audio=make('audio');audio.controls=true;audio.preload='metadata';audio.src=root+'audio/'+id+'/'+c.id;
      audio.onplay=()=>box.querySelectorAll('audio').forEach(a=>{if(a!==audio)a.pause()});
      const options=make('div',null,'vs-tools');
      options.append(button(p.reference===c.id?'★ 參考音':'選為參考音',()=>action('reference',{clip:c.id})),
       button('修稿',()=>{const s=prompt('請輸入與這段錄音完全相同的文字',c.text);if(s?.trim())action('edit',{clip:c.id,text:s})}),
       button('重錄',()=>{replace=c.id;field.value=c.text;editing=true;controls();list.hidden=$('start').hidden=true;
        $('rec').textContent='開始重錄';const cancel=button('取消重錄',()=>{if(!recording){discard();draw();message()}});cancel.id='vs-retake-cancel';$('rec').after(cancel);field.focus();message('確認新錄音後才取代原段落。')}),
       button('移除',()=>{if(confirm('移除第 '+(n+1)+' 段本機錄音？'))action('remove',{clip:c.id})}));
      row.append(title,audio,options);list.append(row);
    }
  }

  async function record(){
    if(recording){if(recorder?.state==='recording')recorder.stop();return}
    if(busy||!$('transcript').value.trim())return message('請先填寫要朗讀的句子。',true);
    const stamp=session;
    if(!navigator.mediaDevices?.getUserMedia||!window.MediaRecorder)return message('請在本機 Chrome 或 Edge 開啟剪輯室，並允許麥克風權限。',true);
    stopAudio();recording=true;controls();if($('retake-cancel'))$('retake-cancel').disabled=true;$('rec').disabled=true;$('start').hidden=$('list').hidden=true;
    message('正在等候麥克風權限…');
    try{
      const input=await navigator.mediaDevices.getUserMedia({audio:{channelCount:1,echoCancellation:false,autoGainControl:false,noiseSuppression:false}});
      if(session!==stamp){input.getTracks().forEach(t=>t.stop());return}
      stream=input;
      ctx=new AudioContext();await ctx.resume();
      if(stamp!==session)return;
      const analyser=ctx.createAnalyser(),bucket=new Float32Array(1024);
      analyser.fftSize=1024;ctx.createMediaStreamSource(input).connect(analyser);
      const chunks=[],device=recorder=new MediaRecorder(input);
      device.ondataavailable=e=>{if(e.data.size)chunks.push(e.data)};
      device.onstop=async()=>{
        if(stamp!==session)return;
        release();$('rec').disabled=true;
        try{
          const decoded=new OfflineAudioContext(1,44100,44100);
          const wave=await decoded.decodeAudioData(await new Blob(chunks,{type:device.mimeType}).arrayBuffer());
          if(stamp!==session)return;
          const src=wave.getChannelData(0);
          if(src.length<44100)throw Error('錄音未滿一秒，請重新錄製。');
          const pcm=new Int16Array(Math.min(44100*30,src.length));
          let peak=0,clipped=0;
          for(let i=0;i<pcm.length;i++){
            pcm[i]=Math.round(Math.min(1,Math.max(-1,src[i]))*32767);
            peak=Math.max(peak,Math.abs(pcm[i]));if(Math.abs(pcm[i])>32759)clipped++;
          }
          if(peak<200)throw Error('沒有收到清楚的聲音，請檢查麥克風。');
          if(clipped>pcm.length*.002)throw Error('聲音過大，請稍微拉開麥克風距離再錄製。');
          const bytes=new Uint8Array(pcm.buffer);let bin='';
          for(let i=0;i<bytes.length;i+=16384)bin+=String.fromCharCode(...bytes.subarray(i,i+16384));
          const header=new ArrayBuffer(44),d=new DataView(header);
          for(const [pos,s] of [[0,'RIFF'],[8,'WAVEfmt '],[36,'data']])for(let i=0;i<s.length;i++)d.setUint8(pos+i,s.charCodeAt(i));
          for(const [pos,n] of [[4,36+bytes.length],[16,16],[24,44100],[28,88200],[40,bytes.length]])d.setUint32(pos,n,true);
          for(const [pos,n] of [[20,1],[22,1],[32,2],[34,16]])d.setUint16(pos,n,true);
          pending={url:URL.createObjectURL(new Blob([header,bytes],{type:'audio/wav'})),pcm:btoa(bin)};
          $('player').src=pending.url;$('review').hidden=false;$('rec').parentElement.hidden=true;
          if(replace)$('save').textContent='確認取代原錄音';
          message('錄好 '+(pcm.length/44100).toFixed(1)+' 秒，請回聽確認。');
        }catch(e){if(stamp===session)retry(e.message)}
        finally{if(stamp===session){recording=false;controls()}}
      };
      device.onerror=()=>{if(session===stamp){release();recording=false;controls();retry('錄音中斷，請重新錄製。')}};
      const start=performance.now();
      device.start();$('rec').disabled=false;$('rec').textContent='停止錄音';$('rec').classList.add('hot');
      const update=()=>{
        analyser.getFloatTimeDomainData(bucket);
        $('meter').value=Math.min(1,Math.max(...bucket.map(Math.abs))*2);
        frame=requestAnimationFrame(update);
      };
      update();clock=setInterval(()=>{$('duration').textContent=((performance.now()-start)/1000).toFixed(1)+' / 30 秒'},150);
      limit=setTimeout(()=>{if(device.state==='recording')device.stop()},29800);
      message('正在錄音，說完這一句就按停止。');
    }catch(e){
      if(stamp!==session)return;
      release();recording=false;controls();
      retry(e.name==='NotAllowedError'?'麥克風權限尚未開啟，請在網址列允許這個網站使用麥克風。':'無法啟動錄音，請確認有可用的麥克風。');
    }
  }
  function retry(text){
    if($('retake-cancel'))$('retake-cancel').disabled=false;
    $('rec').disabled=false;$('rec').classList.remove('hot');$('rec').textContent='重新錄音';
    $('meter').value=0;$('duration').textContent='最多 30 秒';
    if(!editing)$('start').hidden=$('list').hidden=false;
    message(text,true);
  }
  function audition(){
    body.innerHTML='<h3>試聽與套用</h3><p id="vs-model"></p><label for="vs-test">試聽文稿</label>'+
      '<textarea rows="2" maxlength="150" id="vs-test">今天想和你分享，怎麼把自己的聲音加進影片。</textarea>'+
      '<div class="vs-bar"><button id="vs-sample">合成試音</button><button id="vs-use" class="primary">套用這個音色</button></div>'+
      '<audio id="vs-audio" controls hidden></audio><p>套用後，新的本人旁白會使用這個音色。原有旁白和影片不會改動，可隨時切回其他音色。</p>';
    $('model').textContent=showName(id)+' · VoxCPM 1.5 LoRA · '+('200')+' 步';
    $('use').textContent=data.active===id?'回到本人旁白':'套用這個音色';
    $('use').onclick=async()=>{
      const finish=async()=>{
        const nested=dialog.open;
        box.close();
        if(nested){await refresh()}
        else{await document.getElementById('reel-open').onclick();if(dialog.open)dialog.querySelector('[data-reel=narrator]').click()}
      };
      if(data.active===id)await finish();
      else await action('activate',{previous:data.active},finish);
    };
    $('test').oninput=()=>{$('audio').pause();$('audio').hidden=true};
    $('sample').onclick=async()=>{
      const stamp=session;
      const p=bridge.project();
      if(!p)return message('請先開啟剪輯專案。',true);
      const lock=value=>{jobId=value?'waiting':'';controls();$('use').disabled=$('test').disabled=$('sample').disabled=value};
      try{
        lock(true);stopAudio();$('audio').hidden=true;message('正在用所選音色合成，尚未切換使用中的音色。');
        let j=await api('/api/voice/start',{text:$('test').value.trim(),voice_id:id,project_id:p._project_id,revision:p._revision});
        while(stamp===session&&j.status==='running'){
          await new Promise(r=>setTimeout(r,1700));
          if(stamp!==session)return;
          j=await api('/api/voice/status/'+j.job_id);
        }
        if(stamp!==session)return;
        if(j.status!=='ready')throw Error(j.error||'試音未完成。');
        $('audio').src='/api/voice/preview/'+j.job_id;$('audio').hidden=false;message('試音已完成，請按播放確認。');
      }catch(e){if(stamp===session)message(e.message,true)}
      finally{if(stamp===session)lock(false)}
    };
  }
  async function open(){
    if(box.open)return;
    document.getElementById('project-menu').open=false;
    if(!dialog.open) {
      try{await bridge.ready()}catch(e){return bridge.notify(e.message,true)}
    }
    document.getElementById('voice-player')?.pause();
    body.replaceChildren();$('setup').hidden=true;
    const stamp=++session;
    box.showModal();message('正在讀取音色…');
    try{
      data=await api(root+'state');
      if(stamp!==session)return;
      const last=data.job?.owner;
      id=last&&last!=='setup'&&data.profiles.some(p=>p.id===last)?last:
         data.profiles.find(p=>!p.trained)?.id||(data.profiles.length?data.active||data.profiles[0].id:'');
      message();draw();watch();
    }catch(e){message(e.message,true)}
  }
  const direct=button('建立我的聲音',open,'button subtle');direct.id='vs-open';
  document.getElementById('reel-open').after(direct);
  const link=button('建立我的聲音／切換音色',open,'button subtle');link.id='vs-manage';
  document.querySelector('#voice-profile').parentElement.after(link);
};
