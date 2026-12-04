(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const dialog=$('bundled-dialog'), list=$('bundled-list'), status=$('bundled-status');
  let assets=null, creditProjectId=null, sequence=0, copying=false;
  const emptyCredits='目前時間軸沒有可列出的素材標註。';
  const lutPanel=window.createProjectLutPanel({
    save:(source,remove,project)=>window.bundledEditor.saveLutSource(source,remove,project),
    updated:refreshCredits,
    report:message=>{status.textContent=message},
  });
  const text=(tag,value,cls='')=>{const el=document.createElement(tag);el.textContent=value;if(cls)el.className=cls;return el};
  function link(label,url){const a=text('a',label);try{const parsed=new URL(url);if(parsed.protocol==='https:'){a.href=parsed.href;a.target='_blank';a.rel='noopener noreferrer'}}catch(_){}return a}
  const normalize=path=>String(path||'').replaceAll('/','\\').toLowerCase();
  // Public catalogue metadata is untrusted. Render it only as text in the
  // attribution textarea and never interpret HTML from the source as markup.
  const publicText=(v,fallback='未提供')=>{
    if(typeof v!=='string')return fallback;
    const value=v.replace(/<[^>]*>/g,' ').replace(/[\x00-\x1f\x7f]+/g,' ').replace(/\s+/g,' ').trim();
    return value ? value.slice(0,1000) : fallback;
  };
  const publicUrl=v=>{
    if(typeof v!=='string')return '未提供';
    try{const u=new URL(v);return (u.protocol==='https:'||u.protocol==='http:')&&!u.username&&!u.password?u.href:'未提供'}catch(_){return '未提供'}
  };
  function publicCredits(project,media){
    const used=new Set((project.clips||[]).map(c=>c.media_id));
    const lines=[],seen=new Set();
    for(const id of used){
      const item=media.get(id),s=item?.public_source;
      if(!s||typeof s!=='object'||Array.isArray(s))continue;
      const title=publicText(s.title,publicText(item.name,'未提供素材名稱'));
      const creator=publicText(s.creator,'作者未提供');
      const source=publicUrl(s.source_page),license=publicText(s.license,'授權未提供'),licenseUrl=publicUrl(s.license_url);
      const credit=publicText(s.credit,'');
      const key=JSON.stringify([source,title,creator,license]);if(seen.has(key))continue;seen.add(key);
      const requirement=s.attribution_required===true?'來源標示需署名':s.attribution_required===false?'來源標示署名非必需':'署名要求未明';
      const parts=[`公有素材：${title} — ${creator}`,`來源：${source}`,`授權：${license}`,`授權條款：${licenseUrl}`,requirement];
      if(credit)parts.push(`來源提供的標註：${credit}`);
      parts.push('請逐項核對來源頁及授權條款，並依實際情況註明是否修改');
      lines.push(parts.join(' | '));
    }
    return lines;
  }
  function credits(p){
    if(!p||!assets)return '';
    const media=new Map((p.media||[]).map(m=>[m.id,m]));
    const usedSounds=new Set((p.clips||[]).map(c=>normalize(media.get(c.media_id)?.path)));
    const usedFonts=new Set((p.texts||[]).map(t=>t.font_id));
    const lines=[];
    for(const a of assets.sounds)if(usedSounds.has(normalize(a.path)))lines.push(`音效：${a.name} — ${a.author} | ${a.source_url} | ${a.license} ${a.license_url}（非強制署名）`);
    lines.push(...lutPanel.credits(p,assets.luts));
    for(const a of assets.fonts)if(usedFonts.has(a.id))lines.push(`字體：${a.name} — ${a.author} | ${a.source_url} | ${a.license} ${a.license_url}（影片非強制署名）`);
    lines.push(...publicCredits(p,media));
    return lines.join('\n');
  }
  function addSection(title,items,kind){
    const section=document.createElement('section');section.append(text('h3',title));
    if(!items.length)section.append(text('p','目前沒有可用項目。','field-hint'));
    for(const item of items){
      const row=document.createElement('article');row.className='bundled-item';
      row.append(text('strong',item.name),text('p',`${item.author} · ${item.license}`,'bundled-meta'));
      const links=document.createElement('p');links.className='bundled-links';links.append(link('素材來源',item.source_url),document.createTextNode(' · '),link('授權條款',item.license_url));row.append(links);
      row.append(text('p',item.attribution||'','field-hint'));
      if(kind==='sound'){
        const audio=document.createElement('audio');audio.controls=true;audio.preload='none';audio.src=item.preview_url;audio.setAttribute('aria-label',`試聽 ${item.name}`);row.append(audio);
        const button=text('button','加入素材庫','button subtle');button.type='button';button.onclick=async()=>{button.disabled=true;try{await window.bundledEditor.importSound(item.path);status.textContent=`已將「${item.name}」加入素材庫，可從素材庫加入時間軸。`}catch(e){status.textContent=e.message}finally{button.disabled=false}};row.append(button);
      } else row.append(text('p',kind==='font'?'在文字片段的字體選單選擇。':'在調色預設選單選擇。','field-hint'));
      section.append(row);
    }
    list.append(section);
  }
  function refreshCredits(project){
    lutPanel.render(project,assets.luts);
    const value=credits(project);
    creditProjectId=project._project_id;
    $('bundled-credits').value=value||emptyCredits;
    $('bundled-copy').disabled=!value;
  }
  async function latestProject(){await window.bundledEditor.waitForEdits();const response=await fetch('/api/project');if(!response.ok)throw Error('無法讀取最新專案，請稍後再試。');const project=await response.json();if(!project||typeof project._project_id!=='string'||!Array.isArray(project.media)||!Array.isArray(project.clips)||!Array.isArray(project.texts))throw Error('最新專案資料無法讀取，請稍後再試。');return project}
  function renderList(){if(!assets)return;list.querySelectorAll('audio').forEach(a=>a.pause());list.replaceChildren();const query=$('bundled-search').value.trim().toLocaleLowerCase(),kind=$('bundled-kind').value||'all';const matches=items=>items.filter(item=>[item.name,item.author,item.license,item.category].some(v=>String(v||'').toLocaleLowerCase().includes(query)));if(kind==='all'||kind==='sound')addSection('音效',matches(assets.sounds),'sound');if(kind==='all'||kind==='font')addSection('字體',matches(assets.fonts),'font');if(kind==='all'||kind==='lut')addSection('LUT',matches(assets.luts),'lut')}
  $('bundled-search').addEventListener('input',renderList);
  $('bundled-kind').addEventListener('change',renderList);
  async function openAssets(kind){
    const ticket=++sequence;
    assets=null;
    status.textContent='正在讀取本機素材…';
    list.replaceChildren();
    $('bundled-lut-usage').replaceChildren();
    $('bundled-credits').value='';
    $('bundled-copy').disabled=true;
    $('bundled-refresh').disabled=true;
    $('lut-source-add-baked').disabled=true;
    dialog.querySelector('.bundled-credit-panel').open=kind==='lut';
    dialog.showModal();
    try{
      const [response,project]=await Promise.all([fetch('/api/bundled-assets'),latestProject()]);
      const data=await response.json();
      if(!response.ok)throw Error(data.error||'讀取素材失敗');
      if(ticket!==sequence)return;
      assets=data;
      $('bundled-search').value='';
      $('bundled-kind').value=kind;
      renderList();
      refreshCredits(project);
      $('bundled-refresh').disabled=false;
      status.textContent='';
    }catch(e){
      if(ticket!==sequence)return;
      assets=null;
      creditProjectId=null;
      status.textContent=e.message;
    }
  }
  $('bundled-open').onclick=()=>openAssets('all');
  $('project-luts-open').onclick=()=>openAssets('lut');
  dialog.addEventListener('close',()=>{sequence++;lutPanel.closeEditor();dialog.querySelectorAll('audio').forEach(a=>a.pause())});
  $('bundled-close').onclick=()=>dialog.close();
  $('bundled-refresh').onclick=async()=>{
    if(copying||!assets)return;
    const ticket=sequence;copying=true;$('bundled-copy').disabled=true;$('bundled-refresh').disabled=true;
    try{const project=await latestProject();if(ticket!==sequence)return;refreshCredits(project);status.textContent='已重新整理標註，請確認內容。'}
    catch(e){if(ticket===sequence)status.textContent=`${e.message||'無法讀取最新專案。'} 標註未更新。`}
    finally{copying=false;if(ticket===sequence){$('bundled-refresh').disabled=false;$('bundled-copy').disabled=!$('bundled-credits').value||$('bundled-credits').value===emptyCredits}}
  };
  $('bundled-copy').onclick=async()=>{
    if(copying||!assets)return;
    const ticket=sequence,previous=$('bundled-credits').value,previousId=creditProjectId;
    copying=true;$('bundled-copy').disabled=true;
    try{
      let project;
      try{project=await latestProject()}catch(e){if(ticket===sequence)status.textContent=`${e.message||'無法確認最新專案。'} 未複製標註；請稍後重試。`;return}
      if(ticket!==sequence)return;
      const latest=credits(project);
      if(project._project_id!==previousId||latest!==previous){
        refreshCredits(project);status.textContent='專案的標註已更新，請確認內容後再按一次複製。';return;
      }
      if(!latest){refreshCredits(project);return}
      try{await navigator.clipboard.writeText(latest);if(ticket===sequence)status.textContent='已複製標註文字。'}
      catch(_){if(ticket===sequence){$('bundled-credits').select();status.textContent='無法自動複製，請手動複製已選取的文字。'}}
    }finally{copying=false;if(ticket===sequence)$('bundled-copy').disabled=!$('bundled-credits').value||$('bundled-credits').value===emptyCredits}
  };
})();
