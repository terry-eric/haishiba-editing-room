/* Local transcription review: explicit apply; never uploads media. */
(() => {
  'use strict';
  window.createLocalAsrUI = ({getProject, request, applyProject, notify, selectedClip}) => {
    const toolbar = document.querySelector('.timeline-toolbar .tools');
    if (!toolbar) return null;
    const button = document.createElement('button');
    button.type = 'button'; button.className = 'tool-button'; button.title = '本機辨識片段對話，校對後加入字幕';
    button.innerHTML = '語音 <span>自動字幕</span>';
    toolbar.append(button);
    const dialog = document.createElement('dialog');
    dialog.id = 'local-asr-dialog'; dialog.setAttribute('aria-labelledby', 'local-asr-title');
    dialog.innerHTML = `<div class="local-asr-card">
      <div class="dialog-top"><div><div class="eyebrow">LOCAL SPEECH</div><h2 id="local-asr-title">本機語音辨識</h2></div><button type="button" class="close local-asr-close" aria-label="關閉">×</button></div>
      <p class="local-asr-hint">辨識所選片段的原始聲音，先逐句校對再套用。處理在本機執行，不會自動下載模型；辨識結果可能有錯，未標示不代表正確。</p>
      <div class="local-asr-controls"><label>辨識片段<select class="local-asr-clip"></select></label><label>處理裝置<select class="local-asr-device"><option value="cpu">CPU</option><option value="cuda">GPU（CUDA）</option></select></label></div>
      <p class="local-asr-status" role="status" aria-live="polite"></p>
      <div class="local-asr-actions"><button type="button" class="button primary local-asr-start">開始辨識</button></div>
      <section class="local-asr-review" hidden><h3>校對辨識結果</h3><p class="local-asr-hint">時間是原始素材秒數。可修改文字與時間、取消不需要的字幕；勾選「已校對」才清除該句的待校對標記。</p><div class="local-asr-list"></div><div class="local-asr-actions"><button type="button" class="button primary local-asr-apply">套用勾選字幕</button></div></section>
    </div>`;
    document.body.append(dialog);
    const $ = selector => dialog.querySelector(selector);
    const pick = $('.local-asr-clip'), device = $('.local-asr-device'), status = $('.local-asr-status');
    const startButton = $('.local-asr-start'), applyButton = $('.local-asr-apply'), review = $('.local-asr-review'), list = $('.local-asr-list');
    let running = false, job = null, owner = null, rows = [], timer = null, generation = 0;
    const say = (text, error=false) => { status.textContent = text; status.classList.toggle('error', error); };
    function currentClip(project, id) { return (project?.clips || []).find(c => c.id === id); }
    function currentMedia(project, clip) { return (project?.media || []).find(m => m.id === clip?.media_id); }
    function populate() {
      const project = getProject(); const previous = pick.value; const selected = selectedClip?.();
      const selectedId = typeof selected === 'string' ? selected : selected?.id;
      pick.replaceChildren();
      for (const clip of project?.clips || []) {
        const media = currentMedia(project, clip);
        if (!media?.has_audio || !['audio', 'video'].includes(media.type) || ['reverse', 'freeze'].includes(clip.playback_mode)) continue;
        const option = document.createElement('option'); option.value = clip.id;
        option.textContent = `${media.name || '未命名素材'} · 原片 ${Number(clip.in).toFixed(1)}–${Number(clip.out).toFixed(1)} 秒`;
        pick.append(option);
      }
      if ([...pick.options].some(o => o.value === selectedId)) pick.value = selectedId;
      else if ([...pick.options].some(o => o.value === previous)) pick.value = previous;
      if (!pick.options.length) say('請先在時間軸加入有聲音的正常播放片段。', true);
      else if (!running && !job) say('選擇片段後開始辨識，素材不會自動上傳。');
      startButton.disabled = running || !pick.options.length;
      pick.disabled = running; device.disabled = running;
    }
    function resetResult() { job = null; owner = null; rows = []; review.hidden = true; list.replaceChildren(); }
    function renderResult(segments) {
      rows = []; list.replaceChildren();
      if (!segments.length) { say('這段音訊沒有辨識到可用語句；可改選其他片段。'); return; }
      segments.forEach((cue, index) => {
        const row = document.createElement('div'); row.className = 'local-asr-row';
        const top = document.createElement('div'); top.className = 'local-asr-row-top';
        const include = document.createElement('input'); include.type = 'checkbox'; include.checked = true;
        include.setAttribute('aria-label', `套用第 ${index + 1} 句`);
        const number = document.createElement('strong'); number.textContent = `第 ${index + 1} 句`;
        const flag = document.createElement('span'); flag.className = cue.needs_review ? 'local-asr-warning' : 'local-asr-neutral';
        flag.textContent = cue.needs_review ? '待校對：辨識信心較低' : '請確認內容';
        top.append(include, number, flag);
        const text = document.createElement('textarea'); text.rows = 2; text.value = cue.text || ''; text.setAttribute('aria-label', `第 ${index + 1} 句字幕`);
        const times = document.createElement('div'); times.className = 'local-asr-times';
        const field = (label, value) => { const l = document.createElement('label'); l.textContent = label; const x = document.createElement('input'); x.type = 'number'; x.min = '0'; x.step = '.001'; x.value = String(value); l.append(x); times.append(l); return x; };
        const from = field('開始（原片秒）', cue.start), to = field('結束（原片秒）', cue.end);
        const detail = document.createElement('p'); detail.className = 'local-asr-word-hint';
        const unsure = (cue.uncertain_words || []).map(w => w.text).filter(Boolean);
        detail.textContent = unsure.length ? `低信心字詞：${unsure.join('、')}；請對照原音。` : (cue.review_reasons || []).join('、');
        const reviewedLabel = document.createElement('label'); reviewedLabel.className = 'local-asr-reviewed';
        const reviewed = document.createElement('input'); reviewed.type = 'checkbox';
        reviewedLabel.append(reviewed, document.createTextNode('已校對這一句'));
        row.append(top, text, times, detail, reviewedLabel); list.append(row);
        rows.push({include, text, from, to, reviewed, index});
      });
      review.hidden = false; say(`辨識完成：共 ${segments.length} 句，請校對後選擇套用。`);
    }
    async function poll(myGeneration) {
      if (!job || myGeneration !== generation) return;
      try {
        const data = await request(`/api/transcription/${encodeURIComponent(job)}`);
        if (myGeneration !== generation) return;
        if (data.status === 'completed') {
          running = false; populate(); renderResult(data.result?.segments || []); return;
        }
        if (data.status === 'failed') {
          running = false; populate(); say(data.error || '本機語音辨識失敗。', true); return;
        }
        const stages = {waiting:'等待本機工作', extracting:'擷取音訊', recognizing:'辨識語音'};
        say(`${stages[data.stage] || '正在辨識'}（${Number(data.progress) || 0}%）；關閉視窗不會取消背景工作。`);
        timer = setTimeout(() => poll(myGeneration), 1500);
      } catch (err) { running = false; populate(); say(`無法取得辨識進度：${err.message}`, true); }
    }
    startButton.addEventListener('click', async () => {
      if (running) return;
      const project = getProject(), clip = currentClip(project, pick.value), media = currentMedia(project, clip);
      if (!project || !clip || !media?.has_audio) { say('請選擇有聲音的片段。', true); return; }
      generation++; clearTimeout(timer); resetResult(); running = true; populate(); say('正在啟動本機辨識…');
      const gen = generation;
      owner = {projectId: project._project_id, revision: project._revision, clipId: clip.id, mediaId: clip.media_id,
               sourceIn: Number(clip.in), sourceOut: Number(clip.out)};
      try {
        const result = await request('/api/transcription', {clip_id: clip.id, device: device.value,
          project_id: owner.projectId, revision: owner.revision});
        if (gen !== generation) return;
        if (!result.job_id) throw Error('伺服器未提供辨識工作');
        job = result.job_id; await poll(gen);
      } catch (err) { if (gen !== generation) return; running = false; populate(); say(err.message, true); }
    });
    applyButton.addEventListener('click', async () => {
      if (!owner || !job || running) return;
      const project = getProject();
      if (!project || project._project_id !== owner.projectId || project._revision !== owner.revision) {
        say('專案已變更或切換。為避免套錯片段，請重新辨識後再套用。', true); return;
      }
      const segments = [];
      for (const row of rows) {
        if (!row.include.checked) continue;
        const text = row.text.value.trim(), from = Number(row.from.value), to = Number(row.to.value);
        if (!text || !Number.isFinite(from) || !Number.isFinite(to) || from < owner.sourceIn - .001 || to > owner.sourceOut + .001 || to - from < .05) {
          say('字幕文字不能為空，時間須在片段原始範圍內且至少 0.05 秒。', true); return;
        }
        segments.push({start: from, end: to, text, needs_review: !row.reviewed.checked, index: row.index});
      }
      if (!segments.length) { say('請至少勾選一句字幕。', true); return; }
      applyButton.disabled = true;
      try {
        const result = await request('/api/transcription/apply', {job_id: job, segments,
          project_id: owner.projectId, revision: owner.revision});
        if (result.project) applyProject(result.project);
        notify?.(`已加入 ${result.count ?? segments.length} 句字幕，可繼續在時間軸編輯。`);
        resetResult(); dialog.close();
      } catch (err) { say(err.message, true); }
      finally { applyButton.disabled = false; }
    });
    button.addEventListener('click', () => { populate(); if (!dialog.open) dialog.showModal(); });
    $('.local-asr-close').addEventListener('click', () => dialog.close());
    return {button, dialog};
  };
})();
