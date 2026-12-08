(() => {
  'use strict';

  const {neutral, groups} = window.rideTextPresets;
  const presets = new Map(groups.flatMap(group => group.effects.map(effect => [effect.id, effect.animation])));
  const poseDefaults = {x:0, y:0, scale:1, opacity:1, angle:0, mask:1};
  const textDefaults = {
    font_id: 'msjh', size: 48, color: '#ffffff', opacity: 1, x: .5, y: .1,
    start: 0, duration: 3, outline_color: '#000000', outline_width: 2,
    box_color: '#000000', box_opacity: 0, shadow_enabled: false, shadow_color: '#000000',
    shadow_opacity: .6, shadow_blur: 2, shadow_offset_x: 2, shadow_offset_y: 2, shadow_layers: 1,
  };

  function effectPose(frames, progress) {
    if (!frames) return poseDefaults;
    const index = frames.findIndex((frame, index) => index && progress <= frame.at);
    if (index === -1) return {...poseDefaults, ...frames.at(-1)};
    const first = frames[index - 1], last = frames[index];
    const unit = Math.max(0, (progress - first.at) / (last.at - first.at));
    const easing = {
      out: 1 - (1-unit)**3,
      in: unit**3,
      linear: unit,
      smooth: unit*unit*(3-2*unit),
    }[last.ease ?? 'smooth'];
    return Object.fromEntries(Object.entries(poseDefaults).map(([key, fallback]) => {
      const left = first[key] ?? fallback;
      return [key, left + ((last[key] ?? fallback) - left) * easing];
    }));
  }

  function pose(text, time) {
    const animation = text.animation;
    const progress = Math.min(1, Math.max(0, (time - text.start) / text.duration));
    const motion = Math.min(1, progress / (animation.motion_end ?? 1));
    const eased = motion * motion * (3 - 2 * motion);
    const fadeIn = animation.fade_in ? Math.min(1, progress / animation.fade_in) : 1;
    const fadeOut = progress > animation.fade_start
      ? (1 - progress) / (1 - animation.fade_start) : 1;
    const extra = effectPose(animation.keyframes, progress);
    const scale = (animation.from_scale + (animation.to_scale - animation.from_scale) * eased) * extra.scale;
    return {
      x: text.x + animation.from_x + (animation.to_x - animation.from_x) * eased + extra.x,
      y: text.y + animation.from_y + (animation.to_y - animation.from_y) * eased + extra.y,
      scale: Math.max(.1, Math.min(4, scale)),
      opacity: (text.opacity ?? 1) * animation.opacity * fadeIn * fadeOut * extra.opacity,
      angle: extra.angle,
      reveal: animation.reveal,
      mask: extra.mask,
    };
  }

  function clipPath(frame) {
    if (!frame.reveal || frame.mask >= 1) return 'none';
    const hide = (1 - frame.mask) * 100;
    const sides = {
      right: [0, hide, 0, 0], left: [0, 0, 0, hide],
      down: [0, 0, hide, 0], up: [hide, 0, 0, 0],
      'center-x': [0, hide/2, 0, hide/2], 'center-y': [hide/2, 0, hide/2, 0],
    }[frame.reveal];
    return 'inset(' + sides.map(percent => percent + '%').join(' ') + ')';
  }

  function create(api) {
    const byId = id => document.getElementById(id);
    const panel = byId('text-track-panel');
    const opener = byId('text-track-open');
    const inspector = byId('inspector-content');
    const list = byId('text-track-list');
    const count = byId('text-track-count');
    const edit = byId('text-track-edit');
    const input = byId('text-track-content');
    const fontSelect = byId('text-track-font');
    const save = byId('text-track-save');
    const copyStyle = byId('text-track-copy-style');
    const status = byId('text-track-status');
    const actions = byId('text-track-animation-actions');
    const form = byId('text-track-animation');
    const preset = byId('text-track-preset');
    const audition = byId('text-track-trial');
    const clearTrial = byId('text-track-stop-trial');
    let motionFields = {};
    let trial = null;
    for (const group of groups) {
      const menu = document.createElement('optgroup');
      menu.label = group.label;
      for (const option of group.effects) menu.append(new Option(option.name, option.id));
      preset.append(menu);
    }
    preset.value = 'through';
    byId('text-track-preset-count').textContent = '共 ' + presets.size + ' 種';
    const controls = [...form.querySelectorAll('input[data-animation]')];
    const styleFields = [...edit.querySelectorAll('[data-text-style]')];
    const textFields = [...styleFields, ...edit.querySelectorAll('[data-text-time]')];
    const chosen = new Set();
    const drafts = new Map();
    let owner, active, fontSignature, previewCache, busy = false;

    function items() {
      return (api.project()?.texts ?? []).filter(text => !text.binding_hidden)
        .slice().sort((a, b) => a.start - b.start);
    }

    function load(animation) {
      motionFields = {};
      for (const field of ['keyframes','reveal']) {
        if (field in animation) motionFields[field] = animation[field];
      }
      for (const control of controls) {
        control.value = Math.round((animation[control.name] ?? neutral[control.name]) * 10000) / 100;
      }
    }

    function renderFonts(fontId) {
      const {fonts, used} = api.fonts();
      const signature = JSON.stringify([fonts, used]);
      if (signature !== fontSignature) {
        fontSignature = signature;
        fontSelect.replaceChildren();
        for (const [label, known] of [['以前用過', true], ['其他可用字型', false]]) {
          const group = document.createElement('optgroup');
          group.label = label;
          for (const font of fonts) {
            if (used.includes(font.id) !== known) continue;
            group.append(new Option(font.label, font.id));
          }
          if (group.children.length) fontSelect.append(group);
        }
      }
      if (fontSelect.value !== fontId) fontSelect.value = fontId;
    }

    function updateControls() {
      count.textContent = '已勾選 ' + chosen.size + ' 句';
      const supported = api.supported();
      byId('text-track-service-note').hidden = supported;
      actions.disabled = !supported || !chosen.size || busy;
      byId('text-track-animate-line').disabled = !supported || !active || busy;
      audition.disabled = !supported || !active || busy;
      clearTrial.hidden = !trial;
      copyStyle.disabled = !api.styleBatchSupported() || !active || !chosen.size || busy;
      save.disabled = busy || !drafts.has(active) || !input.value.trim();
    }

    function valuesFor(text) {
      return {...textDefaults, ...text, ...drafts.get(text.id)};
    }

    function renderFields(text) {
      const values = valuesFor(text);
      if (document.activeElement !== input) input.value = values.text;
      renderFonts(values.font_id);
      for (const field of textFields) {
        if (document.activeElement === field) continue;
        const value = values[field.name];
        if (field.type === 'checkbox') field.checked = value;
        else if (field.hasAttribute('data-percent')) {
          field.value = Math.round(value * 100000000) / 1000000;
        } else field.value = value;
      }
    }

    function readField(field) {
      if (field.type === 'checkbox') return field.checked;
      if (field.hasAttribute('data-number')) return Number(field.value);
      if (field.type !== 'number') return field.value;
      if (!field.validity.valid || !Number.isFinite(field.valueAsNumber)) return undefined;
      return field.valueAsNumber / (field.hasAttribute('data-percent') ? 100 : 1);
    }

    function previewText(text) {
      const changes = !panel.hidden && text.id === active && drafts.get(text.id);
      const animation = !panel.hidden && trial?.id === text.id && trial.animation;
      if (!changes && !animation) return text;
      if (previewCache?.source === text && previewCache.changes === changes &&
          previewCache.animation === animation) return previewCache.value;
      const value = {...text, ...changes};
      if (animation) value.animation = animation;
      previewCache = {source:text, changes, animation, value};
      return value;
    }

    function activeText() {
      if (panel.hidden) return null;
      const current = api.project()?.texts.find(text => text.id === active && !text.binding_hidden);
      return current ? previewText(current) : null;
    }

    function changeGeometry(geometry) {
      const current = api.project()?.texts.find(text => text.id === active);
      if (panel.hidden || !current) return;
      const draft = {...drafts.get(active), ...geometry};
      for (const key of Object.keys(geometry)) {
        if (Math.abs(geometry[key] - (current[key] ?? textDefaults[key])) <= 1e-8) delete draft[key];
      }
      if (Object.keys(draft).length) drafts.set(active, draft);
      else drafts.delete(active);
      renderFields(current);
      updateControls();
      api.repaint();
    }

    function render() {
      if (panel.hidden) return;
      const projectId = api.project()?._project_id;
      if (owner !== projectId) {
        owner = projectId;
        active = null;
        trial = null;
        chosen.clear();
        drafts.clear();
        status.textContent = '';
        load(presets.get('through'));
      }
      const texts = items();
      const ids = new Set(texts.map(text => text.id));
      for (const id of chosen) if (!ids.has(id)) chosen.delete(id);
      if (!ids.has(active)) {
        const first = texts[0];
        active = first?.id ?? null;
        if (first) load(first.animation ?? presets.get(preset.value));
      }
      const item = texts.find(text => text.id === active);
      edit.hidden = !item;
      if (item) renderFields(item);
      list.replaceChildren();
      for (const text of texts) {
        const row = document.createElement('li');
        const checkbox = document.createElement('input');
        checkbox.type = 'checkbox';
        checkbox.checked = chosen.has(text.id);
        checkbox.setAttribute('aria-label', '勾選 ' + text.text);
        checkbox.onchange = () => {
          if (checkbox.checked) chosen.add(text.id);
          else chosen.delete(text.id);
          updateControls();
        };
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'text-track-cue';
        button.setAttribute('aria-current', String(active === text.id));
        const timing = document.createElement('span');
        timing.className = 'text-track-time';
        timing.textContent = api.format(text.start);
        const words = document.createElement('span');
        words.textContent = drafts.get(text.id)?.text ?? text.text;
        if (text.animation) {
          const badge = document.createElement('small');
          badge.textContent = '動畫';
          button.append(timing, words, badge);
        } else {
          button.append(timing, words);
        }
        button.onclick = () => select(text.id, true);
        row.append(checkbox, button);
        list.append(row);
      }
      byId('text-track-empty').hidden = texts.length > 0;
      updateControls();
    }

    function select(id, seek) {
      if (panel.hidden) return;
      const text = items().find(item => item.id === id);
      if (!text) return;
      if (active !== id) {
        endTrial();
        active = id;
        input.value = drafts.get(id)?.text ?? text.text;
        load(text.animation ?? presets.get(preset.value));
      }
      if (seek) api.locate(text);
      render();
    }

    function setOpen(open) {
      panel.hidden = !open;
      inspector.hidden = open;
      opener.setAttribute('aria-expanded', String(open));
      if (open) {
        render();
        const text = items().find(item => item.id === api.selected()) ?? items()[0];
        if (text) select(text.id, false);
      } else if (trial) {
        trial = null;
        api.stopCue();
      }
      api.repaint();
    }

    opener.onclick = () => setOpen(panel.hidden);
    byId('text-track-close').onclick = () => { setOpen(false); opener.focus(); };
    byId('text-track-select-captions').onclick = () => {
      chosen.clear();
      for (const text of items()) if (api.isCaption(text)) chosen.add(text.id);
      render();
    };
    byId('text-track-select-all').onclick = () => {
      for (const text of items()) chosen.add(text.id);
      render();
    };
    byId('text-track-select-none').onclick = () => { chosen.clear(); render(); };
    function endTrial() {
      if (!trial) return;
      trial = null;
      api.stopCue();
      updateControls();
    }
    function pickPreset() {
      endTrial();
      load(presets.get(preset.value));
    }
    preset.onchange = pickPreset;
    byId('text-track-load-preset').onclick = pickPreset;
    function draftEdit() {
      const current = items().find(text => text.id === active);
      if (!current) return;
      const formValues = {text:input.value, font_id:fontSelect.value || current.font_id || 'msjh'};
      for (const field of textFields) {
        const value = readField(field);
        if (value !== undefined) formValues[field.name] = value;
      }
      const before = {...textDefaults, ...current};
      const changes = Object.fromEntries(Object.entries(formValues).filter(([key, value]) =>
        typeof value === 'number' ? Math.abs(value - before[key]) > 1e-8 : value !== before[key]));
      if (Object.keys(changes).length) drafts.set(active, changes);
      else drafts.delete(active);
      updateControls();
      api.repaint();
    }
    input.oninput = draftEdit;
    fontSelect.onchange = draftEdit;
    for (const field of textFields) field.addEventListener('input', draftEdit);
    byId('text-track-preview-line').onclick = () => {
      const current = items().find(text => text.id === active);
      if (current && edit.reportValidity()) api.locate(previewText(current), true);
    };
    edit.onsubmit = async event => {
      event.preventDefault();
      if (save.disabled) return;
      const id = active, changes = drafts.get(id);
      busy = true;
      updateControls();
      const ok = await api.apply({action:'update_text', text_id:id, changes});
      busy = false;
      if (ok && drafts.get(id) === changes) drafts.delete(id);
      status.textContent = ok ? '文字已儲存' : '修改未儲存，請再試一次';
      render();
    };

    copyStyle.onclick = async () => {
      if (copyStyle.disabled) return;
      const current = items().find(text => text.id === active);
      if (!current || styleFields.some(field => !field.reportValidity())) return;
      const id = current.id, ids = [...chosen], draft = drafts.get(id);
      const changes = Object.fromEntries(styleFields.map(field => [field.name, readField(field)]));
      changes.font_id = fontSelect.value || current.font_id || 'msjh';
      busy = true;
      updateControls();
      const ok = await api.apply({action:'update_text_styles', text_ids:ids, changes});
      busy = false;
      if (ok && ids.includes(id) && draft && drafts.get(id) === draft) {
        const remaining = Object.fromEntries(Object.entries(draft).filter(([key]) => !(key in changes)));
        if (Object.keys(remaining).length) drafts.set(id, remaining);
        else drafts.delete(id);
      }
      status.textContent = ok ? '已複製樣式到 ' + ids.length + ' 句，可一次復原' : '樣式未儲存，請再試一次';
      render();
      api.repaint();
    };

    async function applyAnimation(animation, ids = [...chosen]) {
      if (!api.supported() || !ids.length || busy) return;
      endTrial();
      busy = true;
      updateControls();
      const ok = await api.apply({action:'update_text_animation', text_ids:ids, animation});
      busy = false;
      status.textContent = ok
        ? (animation ? '已套用動畫至 ' : '已移除動畫共 ') + ids.length + ' 句，可一次復原'
        : '動畫未儲存，請再試一次';
      render();
    }

    function readAnimation() {
      if (!form.reportValidity()) return null;
      const fields = Object.fromEntries(controls.map(input => [input.name, input.valueAsNumber / 100]));
      if (fields.fade_in > fields.fade_start) {
        status.textContent = '淡入結束時間需早於或等於淡出開始時間';
        return null;
      }
      return {...fields, ...motionFields};
    }
    function saveAnimation(ids) {
      const animation = readAnimation();
      if (animation) void applyAnimation(animation, ids);
    }
    form.onsubmit = event => {
      event.preventDefault();
      saveAnimation([...chosen]);
    };
    byId('text-track-animate-line').onclick = () => { if (active) saveAnimation([active]); };
    byId('text-track-clear-animation').onclick = () => void applyAnimation(null);
    audition.onclick = () => {
      const current = activeText();
      const animation = readAnimation();
      if (!current || !animation) return;
      trial = {id:current.id, animation};
      status.textContent = '正在試播這句。按套用才會儲存特效。';
      updateControls();
      api.playCue(current);
    };
    clearTrial.onclick = () => {
      endTrial();
      status.textContent = '已回到專案中的特效';
    };
    load(presets.get('through'));
    function selectOnCanvas(id) {
      if (panel.hidden) setOpen(true);
      select(id, false);
      api.repaint();
    }

    return {render, select, selectOnCanvas, previewText, activeText, changeGeometry,
      hasDrafts: () => drafts.size > 0};
  }

  window.rideTextTrack = {create, pose, clipPath};
})();
