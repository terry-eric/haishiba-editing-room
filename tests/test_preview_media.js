'use strict';

const assert = require('node:assert/strict');
const test = require('node:test');
const previewSource = require('../frontend/preview-media.js');

test('makes a proxy for high-resolution H.264 in either orientation', () => {
  for (const [width, height] of [[3840, 2160], [2160, 3840], [1440, 1440]]) {
    const media = {type:'video', codec:'h264', width, height};
    assert.equal(previewSource(media), 'preparing');
    assert.equal(previewSource(media, 'running'), 'preparing');
    assert.equal(previewSource(media, 'ready'), 'proxy');
    assert.equal(previewSource(media, 'failed'), 'fallback');
  }
});

test('keeps direct full-HD playback and handles the other video codecs', () => {
  assert.equal(previewSource({type:'video', codec:'h264', width:1920, height:1080}), 'original');
  assert.equal(previewSource({type:'video', codec:'avc1.640028', width:1080, height:1920}), 'original');
  assert.equal(previewSource({type:'video', width:3840, height:2160}), 'preparing');
  const hevc = {type:'video', codec:'hevc', width:1280, height:720};
  assert.equal(previewSource(hevc), 'preparing');
  assert.equal(previewSource(hevc, 'ready'), 'proxy');
  assert.equal(previewSource(hevc, 'failed'), 'unavailable');
  assert.equal(previewSource({type:'image', width:4000, height:3000}), 'original');
});
