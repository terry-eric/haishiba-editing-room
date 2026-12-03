(() => {
  const select = document.getElementById('control-mode');
  const notice = document.getElementById('control-notice');
  const menu = document.getElementById('project-menu');
  let current;
  function apply(state) {
    current = state.mode;
    select.value = current;
    select.querySelector('[value="mcp"]').disabled = !state.mcp_available;
    select.disabled = false;
    notice.textContent = state.mcp_available ? '' : 'MCP 執行環境未安裝';
  }
  async function request(mode) {
    const options = mode ? {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({mode})
    } : {};
    const response = await fetch('/api/control-mode', options);
    const state = await response.json();
    if (!response.ok) throw new Error(state.error || '讀取連線設定失敗');
    apply(state);
  }
  select.addEventListener('change', async () => {
    select.disabled = true;
    try {
      await request(select.value);
      notice.textContent = '已儲存 ' + current.toUpperCase();
    } catch (error) {
      select.value = current;
      select.disabled = false;
      notice.textContent = error.message;
    }
  });
  request().catch(() => { notice.textContent = '無法讀取連線設定'; });
  menu.addEventListener('click', event => {
    if (event.target.closest('button')) menu.open = false;
  });
  document.addEventListener('click', event => {
    if (!menu.contains(event.target)) menu.open = false;
  });
  menu.addEventListener('keydown', event => {
    if (event.key === 'Escape') {
      menu.open = false;
      menu.querySelector('summary').focus();
    }
  });
})();
