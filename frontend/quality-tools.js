/* Local preview checks and actual export audio review. */
(function () {
  'use strict';
  const labels = {black_frame:'疑似黑格', brief_flash:'短暫閃畫面', video_gap:'影像空檔',
    video_interruption:'畫面可能中斷', sustained_frame:'畫面疑似停住', uneven_cadence:'影格節奏不均',
    subtitle_overlap:'字幕同時顯示', subtitle_cross_shot:'字幕延續到下一畫面',
    no_audio_stream:'缺少音軌', no_decoded_audio:'音軌讀取異常', unexpected_silence:'疑似意外靜音', audio_peak:'音量峰值疑點'};
  const phaseText = {starting:'準備檢查', rendering:'正在產生本機檢查預覽', scanning:'正在逐影格檢查', done:'檢查完成'};
  const fmt = seconds => {
    const n = Math.max(0, Number(seconds) || 0);
    const ms = Math.round(n * 1000);
    return `${String(Math.floor(ms / 60000)).padStart(2, '0')}:${String(Math.floor(ms / 1000) % 60).padStart(2, '0')}.${String(ms % 1000).padStart(3, '0')}`;
  };
  window.createQualityTools = function ({getProject, request, seek, beforeStart}) {
    const dialog = document.getElementById('export-dialog');
    const form = dialog?.querySelector('form');
    const actions = form?.querySelector('.dialog-actions');
    if (!form || !actions) return {refresh(){}, open(){}, showExportAudio(){}};
    const panel = document.createElement('section');
    panel.className = 'quality-check';
    panel.setAttribute('aria-label', '匯出前檢查');
    panel.innerHTML = '<div class="quality-check-head"><div><strong>匯出前檢查</strong><p>找出畫面卡頓、黑格、空檔和字幕重疊的疑點。</p></div><button type="button" class="button subtle quality-check-start">產生匯出預覽並檢查</button></div><p class="quality-check-hint">預覽依目前的匯出畫框和時間範圍產生。</p><div class="quality-check-status" role="status" aria-live="polite"></div><div class="quality-check-results" hidden><p class="quality-check-warning" hidden></p><video class="quality-preview-player" aria-label="匯出畫框預覽" controls playsinline preload="metadata" hidden></video><ol class="quality-check-list"></ol><details class="quality-check-limits"><summary>了解檢查範圍</summary><ul></ul></details></div>';
    form.insertBefore(panel, actions);
    const audioPanel = document.createElement('section');
    audioPanel.className = 'quality-check';
    audioPanel.hidden = true;
    audioPanel.setAttribute('aria-label', '已匯出影片的音訊檢查');
    form.insertBefore(audioPanel, actions);
    const button = panel.querySelector('.quality-check-start');
    const status = panel.querySelector('.quality-check-status');
    const results = panel.querySelector('.quality-check-results');
    const warning = panel.querySelector('.quality-check-warning');
    const list = panel.querySelector('.quality-check-list');
    const limits = panel.querySelector('.quality-check-limits ul');
    const player = panel.querySelector('video');
    let job = null, audioJob = null, busy = false, timer = null, generation = 0, selectionKey = '';
    function newSelection() {
      return window.exportOptions.previewOptions();
    }
    function changedSelection() {
      try { return !!job && selectionKey !== JSON.stringify(newSelection()); }
      catch (_) { return !!job; }
    }

    function isStale(result = job) {
      const p = getProject();
      return !!result && (!p || result.project_id !== p._project_id || result.revision !== p._revision);
    }
    function refresh() {
      const stale = isStale() || changedSelection();
      warning.hidden = !stale;
      warning.textContent = stale ? '專案或匯出設定已變更，請重新產生預覽。' : '';
      if (player) {
        player.hidden = stale || !job?.result?.preview_url;
        if (player.hidden) player.pause();
      }
      list.querySelectorAll('button').forEach(b => {b.disabled = stale;});
      const audioStale = isStale(audioJob);
      const audioWarning = audioPanel.querySelector('.quality-check-warning');
      if (audioWarning) audioWarning.hidden = !audioStale;
      audioPanel.querySelectorAll('button').forEach(b => {b.disabled = audioStale;});
      button.disabled = busy || !getProject();
    }
    function eventRow(event, result) {
      const li = document.createElement('li'); li.className = 'quality-check-item';
      const jump = document.createElement('button'); jump.type = 'button'; jump.className = 'quality-check-jump';
      jump.textContent = fmt(event.time);
      jump.setAttribute('aria-label', `跳至 ${fmt(event.time)}：${labels[event.type] || '檢查項目'}`);
      jump.addEventListener('click', () => {
        if (isStale(result)) {refresh(); return;}
        dialog.close(); seek(Math.max(0, Number(event.time)));
      });
      const content = document.createElement('div');
      const title = document.createElement('strong'); title.textContent = labels[event.type] || '檢查項目';
      const body = document.createElement('span'); body.textContent = event.message || '請播放前後畫面確認。';
      content.append(title, body);
      if (event.source_name) {
        const detail = document.createElement('span');
        const rate = event.variable_speed ? '速度曲線' : `${event.speed}×`;
        detail.textContent = `${event.source_name} ${fmt(event.source_in)}–${fmt(event.source_out)} · 素材 ${event.source_fps ?? '未知'} fps / 輸出 ${event.output_fps} fps · ${rate}`;
        content.append(detail);
      }
      li.append(jump, content);
      return li;
    }
    function showExportAudio(result) {
      audioJob = result?.audio_check || result?.audio_check_error ? result : null;
      audioPanel.replaceChildren();
      audioPanel.hidden = !audioJob;
      if (!audioJob) return;
      const title = document.createElement('strong');
      title.textContent = '已匯出影片的音訊檢查';
      const warning = document.createElement('p');
      warning.className = 'quality-check-warning';
      warning.textContent = '此匯出來自先前的專案版本。';
      const summary = document.createElement('p');
      summary.setAttribute('role', 'status');
      const data = audioJob.audio_check;
      if (audioJob.audio_check_error) summary.textContent = `影片已匯出，音訊檢查未完成：${audioJob.audio_check_error}`;
      else if (!data.expected_audio && data.peak_dbfs == null) summary.textContent = '此範圍沒有預期的聲音。';
      else summary.textContent = `${data.has_audio_stream ? '有音軌' : '無音軌'} · ${data.events.length} 個待確認項目${data.truncated ? '（只顯示前 200 項）' : ''}${data.peak_dbfs == null ? '' : ` · 樣本峰值 ${data.peak_dbfs} dBFS`}`;
      audioPanel.append(title, warning, summary);
      if (data?.events?.length) {
        const findings = document.createElement('ol');
        findings.className = 'quality-check-list';
        for (const event of data.events) findings.append(eventRow(event, audioJob));
        audioPanel.append(findings);
      }
      refresh();
    }
    function renderResult() {
      results.hidden = false;
      list.replaceChildren(); limits.replaceChildren();
      const data = job.result || {}, events = Array.isArray(data.events) ? data.events : [];
      if (player && typeof data.preview_url === 'string' && data.preview_url === '/api/quality-preview/' + job.job_id) {
        player.src = data.preview_url;
      }
      if (events.length === 0) {
        const li = document.createElement('li');
        li.className = 'quality-check-empty';
        li.textContent = '這次沒有偵測到候選異常；仍請播放成片確認。';
        list.append(li);
      }
      for (const event of events) list.append(eventRow(event, job));
      if (data.truncated) {
        const li = document.createElement('li'); li.className = 'quality-check-truncated';
        li.textContent = '候選項目過多，僅顯示前 200 項。'; list.append(li);
      }
      for (const value of (Array.isArray(data.limitations) ? data.limitations : [])) {
        const li = document.createElement('li'); li.textContent = String(value); limits.append(li);
      }
      status.textContent = `檢查完成，找到 ${events.length} 個待確認項目${data.truncated ? '（已截斷）' : ''}。`;
      refresh();
    }
    async function poll(token) {
      if (token !== generation || !job?.job_id) return;
      try {
        job = await request(`/api/quality-check/${encodeURIComponent(job.job_id)}`);
        if (token !== generation) return;
        if (job.status === 'running') {
          const pct = Number.isFinite(Number(job.progress)) ? ` · ${Math.round(Number(job.progress))}%` : '';
          status.textContent = `${phaseText[job.phase] || '正在檢查'}${pct}…`;
          refresh(); timer = setTimeout(() => poll(token), 1000); return;
        }
        busy = false; timer = null;
        if (job.status === 'completed') renderResult();
        else {status.textContent = job.error || '檢查沒有完成，請再試一次。'; results.hidden = true; refresh();}
      } catch (error) {
        if (token !== generation) return;
        busy = false; timer = null; results.hidden = true;
        status.textContent = `檢查狀態讀取失敗：${error.message}`; refresh();
      }
    }
    button.addEventListener('click', async () => {
      if (busy) return;
      button.textContent = '更新匯出預覽並檢查';
      busy = true; ++generation; const token = generation;
      if (timer) clearTimeout(timer); timer = null; job = null; results.hidden = true;
      status.textContent = '正在準備檢查…'; refresh();
      try {
        if (beforeStart) await beforeStart();
        const p = getProject();
        if (!p?._project_id || !Number.isInteger(p._revision)) throw Error('尚未取得目前專案，請重新整理。');
        const id = p._project_id, revision = p._revision;
        const selection = newSelection();
        selectionKey = JSON.stringify(selection);
        job = await request('/api/quality-check', {project_id:id, revision, ...selection});
        if (token !== generation) return;
        if (!job?.job_id) throw Error('服務沒有回傳檢查工作。');
        await poll(token);
      } catch (error) {
        if (token !== generation) return;
        busy = false; status.textContent = `無法開始檢查：${error.message}`; refresh();
      }
    });
    dialog.addEventListener('change', refresh);
    dialog.addEventListener('input', refresh);
    dialog.addEventListener('close', () => player?.pause());
    return {refresh, showExportAudio, open(){ refresh(); if (!busy && (!job || isStale() || changedSelection() || job.status === 'failed')) button.click(); }};
  };
})();
