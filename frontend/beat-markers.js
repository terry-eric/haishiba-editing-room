/* Editable timeline beats. Markers stay in project seconds; edits snap to frames. */
(function () {
  'use strict';
  window.createBeatMarkers = function ({getProject, getTime, getScale, getDuration, seek, save}) {
    const toolbar = document.querySelector('.timeline-toolbar .tools');
    const ruler = document.getElementById('ruler');
    const controls = document.createElement('div');
    controls.className = 'beat-tools';
    controls.hidden = true;
    controls.innerHTML = '<button type="button" class="tool-button" data-add title="在播放頭加入拍點">＋拍點</button><label title="拖動片段或分割時吸附附近拍點"><input type="checkbox" data-snap> 吸附</label><input type="number" step="0.001" min="0" data-time aria-label="選取拍點的秒數" hidden><button type="button" class="tool-button" data-remove title="刪除選取拍點" hidden>移除拍點</button>';
    toolbar?.append(controls);
    const add = controls.querySelector('[data-add]');
    const snap = controls.querySelector('[data-snap]');
    const field = controls.querySelector('[data-time]');
    const remove = controls.querySelector('[data-remove]');
    let owner = null;
    let selected = null;
    let supported = false;
    let saving = false;

    const times = () => getProject()?.beat_markers || [];
    const clean = t => Math.round(t * 1000) / 1000;
    function update() {
      const id = getProject()?._project_id ?? null;
      if (owner !== id) {owner = id; selected = null;}
      if (!times().includes(selected)) selected = null;
      controls.hidden = !supported;
      add.disabled = saving || !getDuration();
      field.hidden = remove.hidden = selected == null;
      field.disabled = remove.disabled = saving;
      if (selected != null && document.activeElement !== field) field.value = selected.toFixed(3);
    }
    async function persist(values, next) {
      const prior = selected;
      const currentOwner = owner;
      selected = next;
      saving = true; add.disabled = field.disabled = remove.disabled = true;
      try {
        if (!await save(values) && owner === currentOwner) selected = prior;
      } finally {
        saving = false;
        if (owner === currentOwner) {
          for (const marker of ruler.querySelectorAll('.beat-marker')) marker.remove();
          render();
        }
      }
    }
    add.onclick = () => {
      const t = clean(getTime());
      if (times().includes(t)) {
        ruler.querySelector(`[data-beat-time="${t}"]`)?.click();
        return;
      }
      void persist([...times(), t], t);
    };
    field.onchange = () => {
      const t = clean(field.valueAsNumber);
      if (!Number.isFinite(t) || t < 0 || t > 86400) {field.value = selected.toFixed(3); return;}
      void persist([...times().filter(x => x !== selected), t], t);
    };
    remove.onclick = () => void persist(times().filter(x => x !== selected), null);

    function render() {
      update();
      if (!supported || !ruler) return;
      for (const t of times()) {
        if (t > getDuration()) continue;
        const marker = document.createElement('button');
        marker.type = 'button';
        marker.className = 'beat-marker';
        marker.dataset.beatTime = t;
        marker.style.left = (t * getScale()) + 'px';
        marker.title = '拍點 ' + t.toFixed(3) + ' 秒';
        marker.setAttribute('aria-label', marker.title);
        marker.setAttribute('aria-pressed', String(t === selected));
        marker.onpointerdown = event => {
          event.stopPropagation();
          if (event.button !== 0 || saving) return;
          const startX = event.clientX;
          let destination = t;
          marker.setPointerCapture(event.pointerId);
          marker.onpointermove = e => {
            if (Math.abs(e.clientX - startX) <= 3) return;
            destination = clean(Math.max(0, Math.min(getDuration(), t + (e.clientX - startX) / getScale())));
            marker.style.left = (destination * getScale()) + 'px';
          };
          marker.onpointercancel = () => {
            marker.style.left = (t * getScale()) + 'px';
            marker.onpointermove = null;
          };
          marker.onpointerup = () => {
            marker.onpointermove = null;
            if (destination !== t) void persist([...times().filter(x => x !== t), destination], destination);
          };
        };
        marker.onclick = () => {
          if (saving) return;
          selected = t;
          for (const other of ruler.querySelectorAll('.beat-marker')) other.setAttribute('aria-pressed', String(other === marker));
          seek(t);
          update();
        };
        ruler.append(marker);
      }
    }

    function nearest(time, length = 0, min = 0, max = Infinity) {
      if (!supported || !snap.checked) return time;
      const fps = Number(getProject()?.fps) || 30;
      const limit = Math.min(.25, 8 / getScale());
      let best = time, distance = limit;
      for (const marker of times()) {
        const grid = Math.round(marker * fps) / fps;
        for (const at of length > 0 ? [grid, grid - length] : [grid]) {
          const delta = Math.abs(at - time);
          if (at >= min && at <= max && delta <= distance) {best = at; distance = delta;}
        }
      }
      return best;
    }
    return {
      render, nearest,
      setSupported(value) {supported = value; update();}
    };
  };
})();
