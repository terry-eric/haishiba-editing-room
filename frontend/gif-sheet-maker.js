export function createGifSheetMaker({ act, error, notify }) {
  const byId = id => document.getElementById(id);
  const dialog = byId('gif-sheet-dialog');
  const form = byId('gif-sheet-form');
  const columns = byId('gif-sheet-columns');
  const rows = byId('gif-sheet-rows');
  const margin = byId('gif-sheet-margin');
  const delays = byId('gif-sheet-delays');
  const close = byId('gif-sheet-close');
  const status = byId('gif-sheet-status');
  const size = byId('gif-sheet-size');
  const preview = byId('gif-sheet-preview');
  const buttons = [...form.querySelectorAll('button[type="submit"]')];
  let selection = null;
  let busy = false;

  function plan() {
    const x = columns.valueAsNumber;
    const y = rows.valueAsNumber;
    const edge = margin.valueAsNumber;
    const count = x * y;
    if (!columns.checkValidity() || !rows.checkValidity() || count < 2 || count > 60)
      throw Error('請設定 2 至 60 格');
    const raw = delays.value.trim().split(/[,，\s]+/);
    const times = raw.map(token => /^\d+$/.test(token) ? Number(token) : NaN);
    if ((times.length !== 1 && times.length !== count)
        || times.some(ms => !Number.isInteger(ms) || ms < 20 || ms > 60000 || ms % 10))
      throw Error('請填一個共用停留時間，或依格序填滿每一格。以 10 毫秒為單位，至少 20 毫秒。');
    const width = Math.floor(selection.image.naturalWidth / x) - edge * 2;
    const height = Math.floor(selection.image.naturalHeight / y) - edge * 2;
    if (!margin.checkValidity() || !(width > 0 && height > 0)) throw Error('裁邊後的影格尺寸不足');
    return {
      columns: x, rows: y, margin: edge, width, height, count,
      durations_ms: times.length === 1 ? times[0] : times,
      total_ms: times.length === 1 ? times[0] * count : times.reduce((sum, value) => sum + value, 0),
    };
  }

  function render() {
    if (!selection || busy) return;
    const source = selection.image;
    if (!source.naturalWidth) {
      status.textContent = source.complete ? '無法讀取所選圖片' : '正在讀取所選圖片…';
      buttons.forEach(button => { button.disabled = true; });
      return;
    }
    const scale = Math.min(600 / source.naturalWidth, 500 / source.naturalHeight, 1);
    preview.width = Math.max(1, Math.round(source.naturalWidth * scale));
    preview.height = Math.max(1, Math.round(source.naturalHeight * scale));
    const context = preview.getContext('2d');
    context.drawImage(source, 0, 0, preview.width, preview.height);
    try {
      const settings = plan();
      const sx = preview.width / source.naturalWidth;
      const sy = preview.height / source.naturalHeight;
      context.strokeStyle = '#d5ff8a';
      context.setLineDash([5, 4]);
      for (let row = 0; row < settings.rows; row++) {
        for (let column = 0; column < settings.columns; column++) {
          const left = Math.floor(source.naturalWidth * column / settings.columns) + settings.margin;
          const top = Math.floor(source.naturalHeight * row / settings.rows) + settings.margin;
          context.strokeRect(left * sx, top * sy, settings.width * sx, settings.height * sy);
        }
      }
      size.textContent = `${settings.count} 格 · ${settings.width} × ${settings.height} px · ${settings.total_ms / 1000} 秒`;
      status.textContent = '';
      buttons.forEach(button => { button.disabled = false; });
    } catch (failure) {
      size.textContent = '';
      status.textContent = failure.message;
      buttons.forEach(button => { button.disabled = true; });
    }
  }

  function open(media, version, image) {
    selection = { media, version, image };
    byId('gif-sheet-name').textContent = media.name;
    preview.width = preview.height = 1;
    size.textContent = '';
    dialog.showModal();
    render();
  }

  form.addEventListener('input', render);
  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (busy || !selection) return;
    const { columns, rows, margin, durations_ms } = plan();
    const add_to_timeline = event.submitter?.value === 'timeline';
    busy = true;
    const inputs = [...form.querySelectorAll('button, input')];
    inputs.forEach(input => { input.disabled = true; });
    status.textContent = '正在製作 GIF…';
    try {
      const saved = await act({
        action: 'create_gif_from_sheet', media_id: selection.media.id, ...selection.version,
        columns, rows, margin, durations_ms, add_to_timeline,
      });
      if (saved) {
        dialog.close();
        notify(add_to_timeline ? 'GIF 已加入素材庫與時間軸' : 'GIF 已加入素材庫');
      } else status.textContent = error() || '無法製作 GIF';
    } finally {
      busy = false;
      inputs.forEach(input => { input.disabled = false; });
    }
  });
  close.addEventListener('click', () => dialog.close());
  dialog.addEventListener('cancel', event => { if (busy) event.preventDefault(); });
  dialog.addEventListener('close', () => { selection = null; });
  return { open, refresh: render };
}
