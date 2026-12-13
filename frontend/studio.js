(() => {
'use strict';
window.createStudio = ctx => {
  const {project,api,send,durationOf}=ctx, $=id=>document.getElementById(id);
  const dialog=document.createElement('dialog');
  dialog.id='ride-studio';
  dialog.setAttribute('aria-label','製作台');
  dialog.innerHTML='<header><strong>製作台</strong><span></span><button type="button" aria-label="關閉">×</button></header><nav></nav><section></section><footer role="status"></footer>';
  document.body.append(dialog);
  const area=dialog.querySelector('section'),nav=dialog.querySelector('nav'),msg=dialog.querySelector('footer');
  let token=0,owner,rev,busy=false,urls=[],focus=null,point=null,compare='',tab=0;
  const p=()=>project(),meta=()=>p().studio||{}, media=id=>p().media.find(m=>m.id===id);
  const visual=()=>p().clips.filter(c=>media(c.media_id)?.type!=='audio').sort((a,b)=>a.start-b.start);
  const name=c=>meta().shots?.[c.id]?.name||media(c.media_id)?.name||c.id;
  const guard=()=>({project_id:owner,revision:rev});
  function assertLive(){
    if(!dialog.open||p()?._project_id!==owner||p()._revision!==rev)throw Error('專案已更新，請重新開啟製作台');
  }
  const request=(op,fields={})=>api('/api/studio',{...guard(),op,...fields});
  const op=(what,fields={})=>({action:'studio',op:what,...fields});
  const layers=items=>op('layers',{items});
  function clearMedia(){
    for(const v of area.querySelectorAll('video'))v.pause();
    urls.forEach(url=>URL.revokeObjectURL(url));urls=[];
  }
  const error=e=>{msg.textContent=e.message;msg.className='bad'};
  function el(parent,tag,text='',cls=''){
    const n=document.createElement(tag);n.textContent=text;n.className=cls;parent.append(n);return n
  }
  const row=(parent=area)=>el(parent,'div','','sr');
  const hint=(text,parent=area)=>el(parent,'p',text);
  const head=text=>el(area,'h3',text);
  function button(parent,text,fn,cls=''){
    const n=el(parent,'button',text,cls);n.type='button';
    n.onclick=async()=>{
      if(busy)return;
      try{assertLive();busy=true;dialog.setAttribute('aria-busy','true');await fn()}
      catch(e){error(e)}finally{busy=false;dialog.removeAttribute('aria-busy')}
    };return n;
  }
  function field(parent,title,value='',choices=null,type='text'){
    const label=el(parent,'label',title),i=el(label,choices?'select':'input');
    if(choices)for(const [k,t] of choices)i.add(new Option(t,k));
    else {i.type=type;i.maxLength=2000;if(type==='number')i.step='any'}
    i.value=value;return i
  }
  function active(){
    const c=visual().find(c=>c.id===focus)||visual().find(c=>c.start<=ctx.time()&&c.start+durationOf(c)>ctx.time())||visual()[0];
    if(!c)throw Error('請先將畫面加入時間軸');
    focus=c.id;return c
  }
  function selectShot(){
    const c=active(),sel=field(area,'目前鏡頭',c.id,visual().map(v=>[v.id,v.start.toFixed(2)+'s · '+name(v)]));
    sel.onchange=()=>{if(!busy){focus=sel.value;show(tab)}};return c;
  }
  async function apply(body,at){
    assertLive();await send({...body,...guard()});
    if(owner!==p()._project_id)return;
    rev=p()._revision;if(at!=null)point=at;
    if(dialog.open){await show(tab);msg.className='';msg.textContent='已儲存 · 版本 '+rev+'　可從時間軸復原'}
  }
  const snapshots=async()=>{const res=await api('/api/checkpoints');assertLive();return res.checkpoints.map(c=>[c.id,c.label+' · '+String(c.created_at).slice(0,19)])};
  async function preflight(t){
    const r=await request('check');if(t!==token)return;
    head('片尾與交付');
    hint(r.dimensions.join(' × ')+'　'+p().fps+' fps　全片 '+r.end+'s　末鏡 '+(r.last??'—')+'s　'+(r.marked?'已有定稿標記':'尚未標記定稿'));
    const line=row();
    const music=field(line,'主配樂來源',meta().music||'',[['','自動 · 優先歌詞綁定與片長'],...r.tracks.map(c=>[c.id,c.name+' · '+c.end+'s'])]);
    button(line,'指定配樂',()=>apply(op('music',{id:music.value})));
    for(const a of r.tracks)hint((a.id===r.main?'主配樂　':'音訊　')+'軌 '+a.track+'　'+a.name+'　終點 '+a.end+'s　淡出 '+a.fade+'s');
    head('需要複核');
    if(!r.warnings.length)hint('未發現時間軸異常');
    for(const w of r.warnings)el(area,'p','• '+w,'warn');
    hint('文字範圍是估算。請另看主體遮擋、動作連貫性，單聽配樂與混音。黑格與重複畫面可在匯出視窗做品質檢查。');
    const bar=row();
    button(bar,'看片尾',()=>{point=r.end;return show(2)});
    button(bar,'標記目前內容為定稿',()=>apply(op('final')));
    button(bar,'匯出與品質檢查',()=>{dialog.close();$('export').click()},'go')
  }
  function board(){
    head('分鏡表');hint('與時間軸共用鏡頭。鎖定保護片段本身，字幕及全片調色仍可編輯。');
    for(const c of visual()){
      const s=meta().shots?.[c.id]||{},r=row();r.classList.add('shot');
      button(r,c.start.toFixed(2)+'s',()=>{dialog.close();ctx.jump(c.start,c.id)});
      const title=field(r,'鏡頭',s.name||media(c.media_id)?.name||''),state=field(r,'狀態',s.status||'草稿',['草稿','待複核','已確認','鎖定'].map(k=>[k,k]));
      button(r,'儲存',()=>apply(op('shots',{id:c.id,value:{name:title.value,status:state.value}})));
      button(r,'看剪點',()=>{point=c.start;focus=c.id;return show(2)})
    }
  }
  async function versions(t){
    const list=await snapshots();if(t!==token)return;
    head('修改前後對照');
    if(point==null){
      const latest=(await request('status')).history.find(e=>e.point!=null);
      if(t!==token)return;
      if(latest)point=latest.point;
    }
    const r=row(),time=field(r,'中心秒數',Number((point??ctx.time()).toFixed(3)),null,'number');
    if(!list.some(x=>x[0]===compare))compare='';
    const which=field(r,'對照版本',compare,[['','只看目前'],...list]);which.onchange=()=>compare=which.value;
    const rate=field(r,'速度','1',[['1','原速'],['0.5','半速']]);
    const bar=row(),pair=el(area,'div','','pair');
    const videos=()=>Array.from(pair.querySelectorAll('video'));
    rate.onchange=()=>videos().forEach(v=>v.playbackRate=Number(rate.value));
    button(bar,'產生前後各 3 秒預覽',async()=>{
      point=Number(time.value);clearMedia();pair.replaceChildren();
      for(const key of which.value?[which.value,'']:['']){
        assertLive();msg.textContent='正在本機產生'+(key?'修改前':'目前')+'預覽…';
        const response=await fetch('/api/studio',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({...guard(),op:'preview',checkpoint:key,time:point})});
        if(!response.ok)throw Error((await response.json()).error);
        const blob=await response.blob();if(t!==token||!dialog.open)return;
        const url=URL.createObjectURL(blob);urls.push(url);
        const col=el(pair,'div');hint(key?'檢查點':'目前',col);
        const v=el(col,'video');v.controls=v.loop=true;v.muted=!!key;v.src=url;v.playbackRate=Number(rate.value);
      }
      msg.textContent='低解析預覽 · 對照版預設靜音，單獨播放可開聲音';
    },'go');
    button(bar,'一起重播',()=>Promise.all(videos().map(v=>{v.currentTime=0;v.playbackRate=Number(rate.value);return v.play()})));
    button(bar,'切換直式裁切參考',()=>pair.classList.toggle('vertical'));
    head('共用素材的版本');
    const edit=row(),label=field(edit,'新檢查點名稱','修改前 '+new Date().toLocaleTimeString());
    button(edit,'建立檢查點',async()=>{const r=await api('/api/checkpoints',{...guard(),action:'create',label:label.value});compare=r.checkpoint.id;await show(2)});
    button(edit,'完整比較與還原',()=>{dialog.close();return ctx.showCheckpoints()});
    if(visual().length&&list.length){const c=selectShot();button(area,'從上方對照版本還原此鏡',()=>{
      if(!which.value)throw Error('先選擇對照版本');
      return apply(op('restore',{id:c.id,checkpoint:which.value}),c.start)
    })}
    hint('單鏡還原沿用相同片段 ID，連動綁定字幕。已刪除的鏡頭請改用完整比較。')
  }
  function roles(){
    head('角色參考卡');const cards=meta().roles||{},items=Object.keys(cards);
    const pick=field(area,'已存角色','',[['','新增角色'],...items.map(k=>[k,k])]);
    const fields={},refs=[['','尚未指定'],...p().media.filter(m=>m.type==='image').map(m=>[m.id,m.name])];
    const r=row();
    for(const [key,label] of Object.entries({name:'角色名稱',body:'頭身、肩寬與體態',hair:'髮型與服裝',style:'畫風與臉部細節',avoid:'避免出現',front:'正面',side:'側面',back:'背面'}))
      fields[key]=field(r,label,'',['front','side','back'].includes(key)?refs:null);
    const views=row(),output=el(area,'textarea');output.readOnly=true;output.rows=3;
    function refresh(){
      views.replaceChildren();
      for(const k of ['front','side','back'])if(fields[k].value){const img=el(views,'img');img.alt=fields[k].parentElement.firstChild.nodeValue;img.src='/api/media/'+encodeURIComponent(fields[k].value)}
      output.value=Object.entries(fields).filter(([,f])=>f.value).map(([k,f])=>f.parentElement.firstChild.nodeValue+' '+(f.selectedOptions?.[0]?.text||f.value)).join('，')
    }
    r.oninput=refresh;pick.onchange=()=>{for(const k in fields)fields[k].value=cards[pick.value]?.[k]||'';refresh()};
    if(items.length){pick.value=items[0];pick.onchange()}
    const bar=row();button(bar,'儲存角色',()=>apply(op('roles',{id:fields.name.value.trim(),value:Object.fromEntries(Object.entries(fields).map(([k,f])=>[k,f.value]))})),'go');
    button(bar,'複製角色描述',async()=>{await navigator.clipboard.writeText(output.value);msg.textContent='已複製文字，未傳送圖片'});
    hint('參考圖連結專案內的圖片。跨專案可複製角色描述。')
  }
  function motion(){
    head('圖層運鏡');const c=selectShot(),r=row();
    const preset=field(r,'運鏡','push',[['push','緩慢推近'],['pan','向右跟拍'],['pull','拉遠'],['rise','浮入'],['parallax','同起點多軌視差']]);
    const scale=field(r,'推拉倍率',1.15,null,'number');
    hint('每軌以四個關鍵格緩入緩出。視差只套用同時起始的畫面，保留其他軌。已有關鍵格的鏡頭會停止套用。');
    button(area,'套用運鏡',()=>{
      const group=preset.value==='parallax'?visual().filter(v=>Math.abs(v.start-c.start)<.001).sort((a,b)=>a.track-b.track):[c];
      if(preset.value==='parallax'&&group.length<2)throw Error('請先疊放兩個起點相同的畫面');
      if(group.some(v=>v.keyframes?.length))throw Error('請先確認並清除原有關鍵格');
      const factor=Number(scale.value);if(factor<1||factor>2)throw Error('倍率限 1 到 2');
      return apply(layers(group.map((v,i)=>({action:'update_clip',clip_id:v.id,changes:{keyframes:[0,.25,.75,1].map(f=>{
        const k=f*f*(3-2*f),mode=preset.value;
        return {time:f*durationOf(v),zoom:mode==='rise'?1:mode==='pan'||mode==='parallax'?factor:1+(factor-1)*(mode==='pull'?1-k:k),
          x:mode==='pan'?(.5-k)*(factor-1):mode==='parallax'?(.5-k)*(factor-1)*(i+1)/group.length:0,y:mode==='rise'?.1*(1-k):0,opacity:mode==='rise'?k:1}
      })}}))),c.start)
    },'go');
    button(area,'到時間軸編輯此鏡',()=>{dialog.close();ctx.jump(c.start,c.id)});
  }
  function templates(){
    head('可編輯場景');const r=row();
    const type=field(r,'版型','chat',[['chat','右下私訊'],['album','四格相簿'],['map','旅途路線']]);
    const start=field(r,'起點秒數',ctx.time().toFixed(2),null,'number'),duration=field(r,'長度秒數',4,null,'number');
    const opts=row();let build;
    type.onchange=()=>{
      opts.replaceChildren();
      if(type.value==='album'){
        const images=p().media.filter(m=>m.type==='image').map(m=>[m.id,m.name]);
        const fields=[0,1,2,3].map(i=>field(opts,'照片 '+(i+1),images[i]?.[0]||'',images));
        build=(s,d)=>{
          const tracks=new Set(visual().filter(v=>v.start<s+d&&v.start+durationOf(v)>s).map(v=>v.track));
          const base=Math.max(0,...tracks)+1;
          if(base>6||fields.some(f=>!f.value))throw Error('需四張圖片與上方四個空軌');
          return fields.map((f,i)=>({action:'add_clip',media_id:f.value,start:s+i*d*.08,in:0,out:d-i*d*.08,track:base+i,keyframes:[{time:0,x:i%2?.25:-.25,y:i<2?-.25:.25,zoom:.46,opacity:1}]}))
        }
      }else{
        const chat=type.value==='chat',a=field(opts,chat?'朋友名稱':'出發地',''),b=field(opts,chat?'訊息':'目的地',''),date=field(opts,'日期','');
        const avatar=chat?field(opts,'頭像','',[['','不使用'],...p().media.filter(m=>m.type==='image').map(m=>[m.id,m.name])]):null;
        build=(s,d)=>{
          const title=(text,x,y,f,size,box,color)=>({action:'add_text',text,start:s+f*d,duration:d*(1-f),x,y,size:Math.max(10,Math.round(p().height*size)),outline_width:0,box_opacity:.92,box_color:box,color});
          if(!a.value.trim()||!b.value.trim())throw Error('請填寫兩個主要欄位');
          const items=chat?[title(a.value,.9,.68,0,.034,'#42394e','#ffffff'),title(b.value,.9,.78,.18,.041,'#ffe5ee','#37223c')]:
            [title(a.value+'   ───→   '+b.value,.5,.53,.12,.045,'#17334b','#fff6dd')];
          if(avatar?.value){
            const track=1+Math.max(0,...visual().filter(v=>v.start<s+d&&v.start+durationOf(v)>s).map(v=>v.track));
            if(track>9)throw Error('沒有可用的上方圖層');
            items.push({action:'add_clip',media_id:avatar.value,start:s,in:0,out:d,track,keyframes:[{time:0,x:.45,y:.17,zoom:.1,opacity:1}]})
          }
          if(date.value)items.push(title(date.value,chat?.9:.5,chat?.59:.4,0,.026,'#3c4550','#ffffff'));
          return items
        }
      }
    };
    type.onchange();
    hint('私訊與路線建立獨立文字層，名字只需修改一處。相簿會分軌依次出現，請用區間預覽確認完整合成。');
    button(area,'加入時間軸',()=>{const s=Number(start.value),d=Number(duration.value);if(d<.5||d>60)throw Error('場景長度限 0.5 至 60 秒');return apply(layers(build(s,d)),s)},'go')
  }
  async function color(t){
    const {presets}=await api('/api/luts');if(token!==t)return;
    const saved=JSON.parse(localStorage.getItem('ride-looks')||'{}');
    const find=key=>presets.find(v=>v.path?.split(/[\\/]/).pop()===key)?.path;
    head('調色樣式');
    const r=row(),key=field(r,'樣式','',[['','春光海岸'],...Object.keys(saved).map(k=>[k,k])]);
    const box=el(area,'div','','choices');
    hint('全片套用主調色。只勾選需要套用單鏡 LUT 的實拍片段，動畫與 GIF 預設不選。');
    const clips=visual().filter(c=>media(c.media_id)?.type==='video'&&!/\.gif$/i.test(media(c.media_id)?.name));
    const checks=clips.map(c=>{const label=el(box,'label'),i=el(label,'input');i.type='checkbox';label.append(name(c));return i});
    button(area,'套用樣式',()=>{
      const chosen=clips.filter((_,i)=>checks[i].checked);
      const look=key.value?saved[key.value]:{master:{lut_path:find('DAEDAL_03_Pastel_Bloom.cube'),lut_intensity:.36,saturation:1.035,curves:{L:[[0,0],[.026,0],[.115,.134],[.28,.322],[.49,.551],[.68,.724],[.86,.882],[.97,.975],[1,1]]}},single:{lut_path:find('Action4_Nature_Pro.cube'),lut_intensity:.38}};
      if(!key.value&&(!look.master.lut_path||(chosen.length&&!look.single.lut_path)))throw Error('缺少春光海岸所需的 LUT');
      return apply(layers([{action:'global_grade',changes:look.master},...chosen.map(c=>({action:'update_clip',clip_id:c.id,changes:look.single}))]))
    },'go');
    const line=row(),label=field(line,'另存新樣式'),src=field(line,'單鏡來源','',[['','僅全片'],...clips.map(c=>[c.id,name(c)])]);
    button(line,'存到本機瀏覽器',()=>{
      const title=label.value.trim(),c=clips.find(v=>v.id===src.value);
      if(!title||title in saved||title==='春光海岸')throw Error('請使用未用過的樣式名稱');
      saved[title]={master:p().global_grade||{curves:{},lut_path:'',lut_intensity:0,saturation:1},single:c?{lut_path:c.lut_path,lut_intensity:c.lut_intensity,brightness:c.brightness,contrast:c.contrast,saturation:c.saturation}:{}};
      localStorage.setItem('ride-looks',JSON.stringify(saved));return show(6)
    })
  }
  async function status(t){
    head('服務與操作紀錄');
    try{
      const [r,mode]=await Promise.all([request('status'),api('/api/control-mode')]);if(t!==token)return;
      hint('控制模式 '+String(mode.mode).toUpperCase()+'　MCP 執行環境'+(mode.mcp_available?'可用':'未就緒')+'　·　不代表 AI 已連線');
      hint('服務已連線　版本 '+r.revision+'　匯出 '+r.export);
      hint('專案 '+owner+'　·　介面與 API 依呼叫來源分類，無法辨識操作者。僅顯示本次服務啟動後的時間軸操作。');
      for(const e of r.history){
        const line=row();el(line,'span',e.at+'　'+e.source+'　'+e.action+'　·　'+e.revision);
        if(e.point!=null)button(line,'看 '+e.point.toFixed(2)+'s',()=>{point=e.point;return show(2)})
      }
    }catch(e){hint('此時無法取得服務狀態 · '+e.message)}
    button(area,'重試唯讀連線',()=>show(7))
  }
  const labels=['交付檢查','分鏡','版本與預覽','角色','運鏡','場景','調色','連線'];
  async function show(i){
    const t=++token;tab=i;clearMedia();area.replaceChildren();msg.textContent='';msg.className='';
    [...nav.children].forEach((v,j)=>v.setAttribute('aria-pressed',String(j===i)));
    try{await [preflight,board,versions,roles,motion,templates,color,status][i](t)}
    catch(e){if(t===token)error(e)}
  }
  labels.forEach((l,i)=>button(nav,l,()=>show(i)));
  dialog.querySelector('header button').onclick=()=>dialog.close();
  dialog.onclose=()=>{token++;clearMedia()};
  $('studio-open').onclick=async()=>{
    if(!p()){
      try{
        const res=await fetch('/api/health',{cache:'no-store',signal:AbortSignal.timeout(3000)});
        if(!res.ok)throw Error();
        alert('本機服務有回應，請稍候重新整理以核對專案。')
      }catch{alert('暫時無法取得服務狀態，請重試並檢查連接埠或服務是否正在重載。')}
      return
    }
    if(!await ctx.ready())return;
    ctx.pause();owner=p()._project_id;rev=p()._revision;focus=ctx.current();point=null;compare='';
    dialog.querySelector('header span').textContent=p().name;
    dialog.showModal();show(0);
  }
};
})();
