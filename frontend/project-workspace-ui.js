(() => {
  'use strict';

  window.createProjectWorkspace = function (api) {
    const $ = id => document.getElementById(id);
    const dialog = $('project-location-dialog');
    const input = $('project-location-base');
    const destination = $('project-location-destination');
    const status = $('project-location-status');
    const save = $('save');
    let loaded = null;
    let busy = false;

    function show(settings) {
      loaded = settings;
      input.value = settings.base;
      destination.textContent = (settings.saved ? '專案資料夾 ' : '預計建立 ') + settings.folder;
    }

    $('project-location-open').onclick = async () => {
      const owner = api.projectId();
      if (!owner || busy) return;
      $('project-menu').open = false;
      try {
        const settings = await api.request('/api/project-workspace');
        if (settings.project_id !== owner || api.projectId() !== owner) return;
        show(settings);
        status.textContent = '';
        dialog.showModal();
      } catch (error) {
        api.notify(error.message, true);
      }
    };

    $('project-location-browse').onclick = async () => {
      const button = $('project-location-browse');
      button.disabled = true;
      try {
        const picked = await api.request('/api/pick-folder', {purpose:'project', initial_path:input.value.trim()});
        if (!picked.cancelled && dialog.open) input.value = picked.path;
      } catch (error) {
        status.textContent = error.message;
      } finally {
        button.disabled = false;
      }
    };
    $('project-location-desktop').onclick = () => { if (loaded) input.value = loaded.default_base; };
    $('project-location-submit').onclick = async event => {
      event.preventDefault();
      const owner = loaded?.project_id;
      if (!owner || owner !== api.projectId()) return;
      if (!input.value.trim()) {
        status.textContent = '請選擇或輸入上層資料夾';
        return;
      }
      const button = $('project-location-submit');
      button.disabled = true;
      try {
        const settings = await api.request('/api/project-workspace',{action:'configure',base:input.value.trim()});
        if (api.projectId() !== owner) return;
        show({...settings, project_id:owner});
        status.textContent = '儲存位置已設定，按「儲存專案」即可更新專案資料夾。';
      } catch (error) {
        status.textContent = error.message;
      } finally {
        button.disabled = false;
      }
    };

    save.onclick = async () => {
      const owner = api.projectId();
      if (busy || !owner) return;
      busy = true;
      save.disabled = true;
      try {
        if (!await api.beforeSave() || owner !== api.projectId()) return;
        api.saveStatus('正在整理專案檔和使用中的素材…');
        const result = await api.request('/api/project-workspace', {action:'save'});
        if (owner !== api.projectId()) return;
        destination.textContent = result.folder;
        save.title = result.folder;
        api.saveStatus('已儲存至專案資料夾');
        api.notify('已儲存專案及 ' + result.media_count + ' 個使用中的素材。' + result.folder);
      } catch (error) {
        api.saveStatus('專案資料夾儲存失敗', true);
        api.notify(error.message, true);
      } finally {
        busy = false;
        save.disabled = false;
      }
    };
    return {isSaving: () => busy};
  };
})();
