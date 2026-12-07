(() => {
  window.createSpotdlUI = ({ request, importTrack }) => {
    const byId = id => document.getElementById(id);
    const dialog = byId('spotdl-dialog');
    const form = byId('spotdl-form');
    const status = byId('spotdl-status');
    const list = byId('spotdl-list');
    const submit = byId('spotdl-submit');
    const input = byId('spotdl-url');
    const searchForm = byId('spotdl-search-form');
    searchForm.addEventListener('submit', event => {
      event.preventDefault();
      const query = byId('spotdl-search').value.trim();
      if (!query) return;
      const url = new URL('/search/' + encodeURIComponent(query), 'https://open.spotify.com');
      window.open(url.href, '_blank', 'noopener,noreferrer');
    });
    let busy = false;
    let canDownload = false;

    function updateControls() {
      submit.disabled = busy || !canDownload;
      input.disabled = busy || !canDownload;
      for (const button of list.querySelectorAll('button')) button.disabled = busy;
    }

    async function run(message, callback) {
      if (busy) return;
      busy = true;
      status.textContent = message;
      updateControls();
      try {
        status.textContent = await callback();
      } catch (error) {
        status.textContent = error.message;
      } finally {
        busy = false;
        updateControls();
      }
    }

    function trackButton(track, label, addToTimeline) {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'button subtle';
      button.textContent = label;
      button.addEventListener('click', () => run('正在匯入本機音樂…', async () => {
        const result = await importTrack(track.filename, addToTimeline);
        if (!addToTimeline) return '音樂已加入素材庫。';
        return result.lyrics_count
          ? '音樂與 ' + result.lyrics_count + ' 句歌詞已加入時間軸。'
          : '音樂已加入時間軸。這首歌目前沒有可用的同步歌詞。';
      }));
      return button;
    }

    async function refresh() {
      const data = await request('/api/spotdl');
      canDownload = data.can_download;
      list.replaceChildren();
      for (const track of data.tracks) {
        const card = document.createElement('article');
        card.className = 'bundled-item';
        const title = document.createElement('strong');
        title.textContent = track.title;
        const detail = document.createElement('p');
        detail.className = 'bundled-meta';
        detail.textContent = track.has_lyrics ? 'MP3 · 有同步歌詞' : 'MP3 · 目前沒有同步歌詞';
        const actions = document.createElement('div');
        actions.className = 'dialog-actions';
        actions.append(
          trackButton(track, '只加入素材庫', false),
          trackButton(track, track.has_lyrics ? '音樂與歌詞加入時間軸' : '音樂加入時間軸', true),
        );
        card.append(title, detail, actions);
        list.append(card);
      }
      if (!canDownload) return '找不到 spotDL。仍可匯入下方已下載的檔案。';
      return data.tracks.length ? '' : '目前沒有已下載的音樂。';
    }

    byId('spotdl-open').addEventListener('click', () => {
      dialog.showModal();
      void run('正在讀取本機音樂…', refresh);
    });
    byId('spotdl-close').addEventListener('click', () => dialog.close());
    form.addEventListener('submit', event => {
      event.preventDefault();
      const url = input.value.trim();
      if (!url) return;
      void run('正在由 spotDL 取得音樂和歌詞…', async () => {
        const result = await request('/api/spotdl/download', { url });
        await refresh();
        input.value = '';
        const state = result.reused ? '已找到本機檔案' : '已下載';
        return state + '：' + result.track.title +
          (result.track.has_lyrics ? '。可從清單加入音樂與歌詞。' : '。目前沒有可用的同步歌詞。');
      });
    });
  };
})();
