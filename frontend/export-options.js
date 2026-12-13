/* Human-friendly local export controls; actual project changes are never made here. */
(() => {
  const $ = id => document.getElementById(id);
  const dialog = $('export-dialog');
  if (!dialog) return;
  const filename = $('export-filename'), directory = $('export-directory'), browse = $('export-browse');
  const format = $('export-format'), codec = $('export-codec'), resolution = $('export-resolution');
  const aspect = $('export-aspect'), fit = $('export-fit'), gpuProcessing = $('export-gpu-processing');
  const limitAudio = $('export-limit-audio');
  const bitrateField = $('export-bitrate');
  const status = $('export-status'), submit = $('export-submit');
  const formats = [
    ['mp4','MP4（最通用）'], ['mov','MOV（適合後製）'],
    ['mkv','MKV（彈性容器）'], ['webm','WebM（網頁用途）']
  ];
  let available = [], defaultCodec = 'raw_rgb', project = null, ready = false, generation = 0;
  let peakLimitSupported = false, limitAudioForCompressed = true;
  const rememberDirectory = () => { try { if (directory.value.trim()) localStorage.setItem('editor-export-directory', directory.value.trim()); } catch (_) {} };
  const lastDirectory = () => { try { return localStorage.getItem('editor-export-directory') || ''; } catch (_) { return ''; } };
  for (const [value, label] of formats) format.add(new Option(label, value));
  const even = x => Math.max(64, Math.round(x / 2) * 2);
  const delivery=$('delivery'),limit=$('delivery-limit'),note=$('delivery-note');
  const rotation=()=>{
    const existing=project?.output_rotation||0;
    if(delivery.value!=='ig')return existing;
    if(project.width>project.height)return Math.abs(existing)===90?existing:90;
    return Math.abs(existing)===180?existing:0;
  };
  function estimate(auto) {
    if(!ready)return false;
    const seconds=Number($('export-range-end').value||project.duration)-Number($('export-range-start').value||0);
    const mb=Number(limit.value);
    const budget=Math.min(24000,Math.floor(mb*8000*.95/seconds-192));
    if(auto&&mb&&seconds>0&&!bitrateField.disabled)bitrateField.value=String(Math.max(100,Math.min(100000,budget)));
    const kb=Number(bitrateField.value);
    const size=(kb+192)*seconds/8000;
    const valid=Number.isFinite(seconds)&&seconds>0&&(!mb||(size<=mb&&kb>=100&&!bitrateField.disabled));
    note.textContent=(delivery.value==='ig'?'全片含字幕 '+rotation()+'° · ':'')+
      (seconds>0&&!bitrateField.disabled&&kb?'估計 '+size.toFixed(2)+' MB（音訊預留 192 kbps）':'')+
      (!valid?' 請調整容量、範圍或編碼':'')+(mb?' · 交付前確認實際上限':'');
    note.style.color=valid?'':'#ffac88';
    return valid;
  }
  delivery.onchange=()=>{
    const key=delivery.value;
    const base=filename.dataset.auto===filename.value?filename.dataset.original:filename.value;filename.dataset.original=base;
    filename.value=base+(key?'-'+({ig:'IG-Reel',threads:'Threads',youtube:'YouTube',custom:'MP4'})[key]:'');
    filename.dataset.auto=filename.value;
    let saved=null;
    try{saved=localStorage.getItem('ride-cap-'+key)}catch{}
    limit.value=key?(saved??(key==='ig'?'100':'')):'';
    format.value=key?'mp4':'mov';aspect.value=key==='ig'?'9:16':'project';fit.value='contain';
    fillCodecs(true);fillResolutions();
    if(key){resolution.value='project';if([...codec.options].some(o=>o.value==='h264'))codec.value='h264'}
    updateResolutionNote();bitrateField.value=key?(key==='youtube'?'16000':'8000'):'';
    estimate(true);updateDestination();
    dialog.dispatchEvent(new Event('change'));
  };
  limit.oninput=()=>{
    if(delivery.value&&limit.checkValidity())try{localStorage.setItem('ride-cap-'+delivery.value,limit.value)}catch{}
    estimate(true);
  };
  for(const el of [$('export-range-start'),$('export-range-end')])el.addEventListener('input',()=>estimate(true));
  bitrateField.addEventListener('input',()=>estimate(false));
  for(const el of [format,codec,aspect])el.addEventListener('change',()=>queueMicrotask(()=>estimate(false)));

  function projectDimensions() {
    const w = Number(project?.width) || 720, h = Number(project?.height) || 1280;
    const angle = Math.abs(rotation());
    if (angle === 0 || angle === 180) return [w,h];
    if (angle === 90) return [h,w];
    const radians = angle * Math.PI / 180;
    const sine = Math.sin(radians), cosine = Math.abs(Math.cos(radians));
    const rw = 2 * Math.ceil((w * cosine + h * sine) / 2);
    const rh = 2 * Math.ceil((h * cosine + w * sine) / 2);
    const limit = Math.max(rw,rh);
    if (limit <= 3840) return [rw,rh];
    return [rw,rh].map(size => Math.max(64, 2 * Math.floor(size * 1920 / limit)));
  }
  function dimensionsForAspect() {
    if (!aspect.value || aspect.value === 'project') return projectDimensions();
    const [w,h] = aspect.value.split(':').map(Number);
    return [w,h];
  }
  function sizeFor(shortSide = Infinity) {
    const [w,h] = dimensionsForAspect();
    const factor = Math.min(shortSide / Math.min(w,h), 3840 / Math.max(w,h));
    return [Math.min(3840,even(w * factor)), Math.min(3840,even(h * factor))];
  }
  function fillResolutions(preserve = false) {
    const [w,h] = projectDimensions();
    const previous = preserve ? resolution.value : 'max';
    resolution.replaceChildren();
    const projectSize = aspect.value === 'project' ? [w,h] : sizeFor(Math.min(w,h));
    const projectLabel = aspect.value === 'project' ? '跟隨專案' : '依專案畫質';
    const choices = [['max', '最高解析度', sizeFor()], ['project', projectLabel, projectSize],
      ['720', '720p', sizeFor(720)], ['1080', '1080p', sizeFor(1080)], ['2160', '2160 級（4K）', sizeFor(2160)]];
    for (const [value, name, size] of choices) {
      const o = new Option(`${name}（${size[0]} × ${size[1]}）`, value);
      o.dataset.width = size[0]; o.dataset.height = size[1]; resolution.add(o);
    }
    resolution.value = previous || 'max'; updateResolutionNote();
  }
  function updateResolutionNote() {
    const option = resolution.selectedOptions[0];
    const [w,h] = projectDimensions();
    const bigger = option && (Number(option.dataset.width) > w || Number(option.dataset.height) > h);
    const ratio = aspect.value === 'project'
      ? (rotation() ? '全片旋轉（含字幕 ' + rotation() + '°）' : '跟隨專案')
      : aspect.value;
    $('export-resolution-note').textContent = `比例 ${ratio}。最高解析度長邊為 3840 像素，影格率 ${project?.fps || 30} FPS。${bigger ? '素材本身的解析度會影響細節。' : ''}`;
    updateCodecNote();
  }
  function fillCodecs(preferDefault = false) {
    const old = codec.value;
    codec.replaceChildren();
    const candidates = available.filter(c => Array.isArray(c.formats) && c.formats.includes(format.value));
    const labels = {h264:'H.264（通用・CPU）',hevc:'H.265（較省空間・CPU）',h264_nvenc:'H.264（NVIDIA 加速）',hevc_nvenc:'H.265（NVIDIA 加速）',vp9:'VP9（網頁・CPU）'};
    for (const c of candidates) codec.add(new Option(labels[c.id] || c.label, c.id));
    if (!preferDefault && candidates.some(c=>c.id===old)) codec.value=old;
    else {
      const preference = format.value === 'webm' ? ['vp9'] : ['h264_nvenc','h264','hevc_nvenc','hevc','vp9'];
      if (format.value === 'mov') preference.unshift(defaultCodec);
      codec.value = preference.find(id=>candidates.some(c=>c.id===id)) || candidates[0]?.id || '';
    }
    updateCodecNote();
  }
  function updateCodecNote() {
    const id = codec.value;
    const raw = id === 'raw_rgb';
    bitrateField.disabled = raw;
    limitAudio.disabled = !peakLimitSupported || raw || !id;
    limitAudio.checked = !limitAudio.disabled && limitAudioForCompressed;
    if (gpuProcessing) {
      gpuProcessing.disabled = raw;
      if (raw) gpuProcessing.checked = false;
    }
    if (ready) submit.disabled = !id;
    const option = resolution.selectedOptions[0];
    const gbPerMinute = (Number(option?.dataset.width) * Number(option?.dataset.height) * 3 * (project?.fps || 30) + 384000) * 60 / 1e9;
    $('export-codec-note').textContent = !id ? '此格式目前沒有可用的編碼器。' :
      raw ? `未壓縮 RGB 影像、PCM 音訊。約 ${gbPerMinute.toFixed(1)} GB／分鐘。` :
      id.startsWith('h264') ? 'H.264 相容性較佳，適合一般分享。' + (id.endsWith('_nvenc') ? ' 已使用 NVIDIA 加速。' : '') :
      id.startsWith('hevc') ? 'H.265 可節省空間，但部分裝置可能不支援。' + (id.endsWith('_nvenc') ? ' 已使用 NVIDIA 加速。' : '') :
      'VP9 適合網頁播放；編碼時間可能較長。';
  }
  function baseName() {
    const input = filename.value.trim();
    const known = input.match(/\.(mp4|mov|mkv|webm)$/i);
    if (known && known[1].toLowerCase() !== format.value) throw Error('影片名稱的副檔名與所選格式不同，請移除副檔名或改選相同格式。');
    return known ? input.slice(0, -known[0].length) : input;
  }
  function targetPath() {
    const folder = directory.value.trim(), name = baseName();
    if (!name) throw Error('請輸入影片名稱。');
    if (/[<>:"/\\|?*\x00-\x1f]/.test(name) || /[ .]$/.test(name) || /^(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?$/i.test(name)) throw Error('影片名稱包含 Windows 不允許的字元或保留名稱。');
    if (!folder) throw Error('請選擇儲存資料夾。');
    if (/^(?:\\\\|\/\/)/.test(folder)) throw Error('請選擇本機資料夾，不支援網路共享路徑。');
    if (!/^(?:[a-zA-Z]:[\\/]|\/)/.test(folder)) throw Error('請選擇或輸入完整的資料夾路徑。');
    const separator = folder.startsWith('/') ? '/' : '\\';
    return folder.replace(/[\\/]+$/, '') + separator + name + '.' + format.value;
  }
  function updateDestination() {
    try { $('export-destination').textContent = `將儲存至：${targetPath()}`; }
    catch (_) { $('export-destination').textContent = '請填寫影片名稱及儲存資料夾。'; }
  }
  async function jsonRequest(url, opts) {
    const r=await fetch(url, opts); let data; try { data=await r.json() } catch (_) { throw Error('本機服務回應無法讀取。') }
    if (!r.ok) throw Error(data?.error || '本機服務無法完成操作。');
    return data;
  }
  async function open(p, preview = {}) {
    const token = ++generation;
    project = p; ready = false;
    delete filename.dataset.auto;delivery.value=''; delivery.disabled=true;limit.value='';note.textContent='';
    const pre=$('delivery-check');pre.textContent='正在檢查時間軸…';
    fetch('/api/studio',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({project_id:p._project_id,revision:p._revision,op:'check'})})
      .then(r=>r.json()).then(res=>{if(token===generation)pre.textContent=res.error|| (res.warnings.length?'請複核 · '+res.warnings.slice(0,3).join(' ／ ')+'（詳見製作台）':'時間軸檢查完成，請另行播放驗收')})
      .catch(()=>{if(token===generation)pre.textContent='無法完成時間軸檢查'});
    filename.value = (p?.name || '我的影片').trim(); const initialName = filename.value; directory.value = lastDirectory();
    format.value = 'mov'; aspect.value = preview.portrait ? '9:16' : 'project'; fit.value = preview.portrait ? 'cover' : 'contain'; if(gpuProcessing)gpuProcessing.checked=false;
    // Advanced fields belong to this export, not the next dialog or project.
    // Leaving a hidden range behind can silently export only part of a video.
    bitrateField.value=''; $('export-range-start').value=''; $('export-range-end').value='';
    peakLimitSupported = false;
    limitAudioForCompressed = true;
    $('export-limit-audio-section').hidden = true;
    fillResolutions(); updateDestination();
    status.textContent='正在準備匯出設定…'; status.classList.remove('error'); submit.disabled=true;
    try {
      const [defs, opts] = await Promise.all([
        jsonRequest('/api/export-defaults',{cache:'no-store'}),
        jsonRequest('/api/export-options',{cache:'no-store'})
      ]);
      if (token !== generation || !dialog.open) return;
      if (!directory.value.trim()) directory.value = defs.directory || '';
      if (filename.value === initialName && defs.filename) filename.value = defs.filename;
      available = Array.isArray(opts.codecs) ? opts.codecs : [];
      peakLimitSupported = opts.limit_audio_peak === true;
      $('export-limit-audio-section').hidden = !peakLimitSupported;
      defaultCodec = opts.default_codec || 'raw_rgb';
      for (const item of format.options) item.disabled = !(opts.formats || []).includes(item.value);
      format.value = opts.default_format || 'mov';
      fillCodecs(true); updateDestination();
      ready = true; delivery.disabled=false;
      if (codec.value !== defaultCodec) {
        codec.value = '';
        status.textContent = '此版本無法用未壓縮格式匯出。請選擇可用的格式與編碼器。';
      } else status.textContent = '';
      updateCodecNote();
    } catch (e) {
      if (token !== generation || !dialog.open) return;
      status.textContent = e.message; status.classList.add('error'); submit.disabled=false;
    }
  }
  async function chooseFolder() {
    browse.disabled=true; status.textContent=''; status.classList.remove('error');
    try {
      const chosen=await jsonRequest('/api/pick-folder', {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({initial_path:directory.value.trim()})});
      if (!chosen.cancelled && chosen.path) { directory.value=chosen.path; rememberDirectory(); updateDestination(); }
    } catch(e) { status.textContent=e.message;status.classList.add('error'); }
    finally { browse.disabled=false; }
  }
  browse.addEventListener('click', chooseFolder);
  aspect.addEventListener('change', () => fillResolutions(true));
  resolution.addEventListener('change', updateResolutionNote);
  format.addEventListener('change', ()=>{if (ready && codec.value === '') status.textContent='';fillCodecs(true);updateDestination()});
  codec.addEventListener('change', ()=>{if (ready) status.textContent='';updateCodecNote()});
  limitAudio.addEventListener('change', () => { limitAudioForCompressed = limitAudio.checked; });
  filename.addEventListener('input', updateDestination);
  directory.addEventListener('input', updateDestination);
  directory.addEventListener('change', rememberDirectory);
  function previewOptions() {
    const option=resolution.selectedOptions[0];
    if (!option) throw Error('匯出尺寸尚未準備好。');
    const result={output_width:Number(option.dataset.width),output_height:Number(option.dataset.height),output_fit:fit.value};
    if(delivery.value==='ig')result.delivery_rotation=rotation();
    const start=$('export-range-start'), end=$('export-range-end');
    if (start.validity.badInput || end.validity.badInput) throw Error('請輸入有效的匯出時間。');
    if (start.value !== '') result.range_start=Number(start.value);
    if (end.value !== '') result.range_end=Number(end.value);
    return result;
  }
  window.exportOptions = {
    open, previewOptions,
    payload() {
      if (!ready) throw Error('匯出設定尚未準備好，請重新開啟匯出視窗。');
      if (!codec.value) throw Error('此格式沒有可用的編碼器。');
      const result={...previewOptions(),path:targetPath(),codec:codec.value,gpu_processing:gpuProcessing?.checked===true};
      if (peakLimitSupported) result.limit_audio_peak = !limitAudio.disabled && limitAudio.checked;
      const bitrate=bitrateField.disabled ? '' : bitrateField.value;
      if (bitrate !== '') result.bitrate_kbps=Number(bitrate);
      if(delivery.value==='ig'){
        if(aspect.value!=='9:16'||format.value!=='mp4'||!codec.value.startsWith('h264'))throw Error('騎車 IG 請使用 9:16、MP4 與 H.264，或切換手動模式');
        result.delivery_rotation=rotation();
      }
      if(limit.value){
        if(!limit.checkValidity()||!estimate(false)||!result.bitrate_kbps)throw Error('請確認容量與位元率');
        result.delivery_mb=Number(limit.value)
      }
      return result;
    }
  };
})();
