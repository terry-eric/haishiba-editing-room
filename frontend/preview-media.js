(() => {
  'use strict';

  function previewSource(media, proxyStatus) {
    if (media?.type !== 'video') return 'original';
    const codec = String(media.codec ?? '').trim().toLowerCase();
    const browserAvc = !codec || /^(h264|avc1(?:\..+)?)$/.test(codec);
    const width = Number(media.width) || 0, height = Number(media.height) || 0;
    const largerThanFullHd = Math.max(width, height) > 1920 || Math.min(width, height) > 1080;
    if (browserAvc && !largerThanFullHd) return 'original';
    if (proxyStatus === 'ready') return 'proxy';
    if (proxyStatus === 'failed') return browserAvc ? 'fallback' : 'unavailable';
    return 'preparing';
  }

  const browser = typeof window !== 'undefined' ? window : null;
  if (browser) browser.ridePreviewSource = previewSource;
  if (typeof module !== 'undefined') module.exports = previewSource;
})();
