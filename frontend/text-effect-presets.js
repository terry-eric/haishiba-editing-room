(() => {
  'use strict';

  const neutral = Object.freeze({
    from_x:0, from_y:0, to_x:0, to_y:0, from_scale:1, to_scale:1,
    opacity:1, fade_in:0, motion_end:1, fade_start:1,
  });
  const entry = (x, y, extras = {}) => ({from_x:x, from_y:y, motion_end:.32,
    fade_in:.12, fade_start:.85, ...extras});
  const effect = (keyframes, other = {}) => ({keyframes, ...other});
  const reveal = direction => effect([
    {at:0, mask:0}, {at:.43, mask:1, ease:'out'}, {at:1},
  ], {reveal:direction, fade_start:.88});
  const exit = (pose, at = .66) => effect([
    {at:0}, {at}, {at:1, ...pose, opacity:0, ease:'in'},
  ], {fade_in:.13});

  const groups = [
    ['進場', [
      ['fade-in', '柔和淡入', {fade_in:.27}],
      ['slide', '上滑進場', {from_y:.14, motion_end:.28, fade_in:.13, fade_start:.79}],
      ['slide-down', '下滑進場', entry(0, -.16)],
      ['slide-left', '從左滑入', entry(-.22, 0)],
      ['slide-right', '從右滑入', entry(.22, 0)],
      ['diagonal-in', '斜上進場', entry(-.20, .17, {from_scale:.82})],
      ['pop', '快速放大定格', {from_scale:.48, motion_end:.23, fade_in:.075, fade_start:.83}],
      ['zoom-back-in', '由大縮回進場', {from_scale:1.85, motion_end:.35, fade_in:.20, fade_start:.84}],
      ['bounce-in', '彈跳進場', effect([
        {at:0, y:-.18, scale:.76, opacity:0}, {at:.23, y:.01, scale:1.14, ease:'out'},
        {at:.34, y:-.048, scale:.96}, {at:.48}, {at:1},
      ], {fade_start:.87})],
      ['turn-in', '旋轉進場', effect([
        {at:0, angle:-38, scale:.72, opacity:0}, {at:.35, angle:4, ease:'out'}, {at:.5}, {at:1},
      ], {fade_start:.87})],
      ['slide-past', '滑入回彈', effect([
        {at:0, x:-.29, opacity:0}, {at:.27, x:.047, ease:'out'}, {at:.43, x:-.016},
        {at:.55}, {at:1},
      ])],
    ]],
    ['強調與循環', [
      ['through', '向前穿越後淡出', {from_scale:.5, to_scale:2.5, opacity:.85, fade_start:.6}],
      ['dissolve', '淡入淡出', {fade_in:.16, fade_start:.7}],
      ['breathe', '呼吸縮放', effect([
        {at:0, scale:.91}, {at:.48, scale:1.15}, {at:.95, scale:.91}, {at:1, scale:.91},
      ], {fade_in:.13, fade_start:.85})],
      ['heartbeat', '雙拍心跳', effect([
        {at:0}, {at:.30}, {at:.40, scale:1.22, ease:'out'}, {at:.49},
        {at:.57, scale:1.14, ease:'out'}, {at:.68}, {at:1},
      ], {fade_in:.12, fade_start:.9})],
      ['float', '上下漂浮', effect([
        {at:0, y:.035}, {at:.30, y:-.052}, {at:.69, y:.037}, {at:1, y:-.018},
      ], {fade_in:.13, fade_start:.87})],
      ['drift', '水平漂移', effect([
        {at:0, x:-.14, opacity:0}, {at:.18, x:-.09, ease:'out'}, {at:.77, x:.09}, {at:1, x:.18, opacity:0},
      ])],
      ['swing', '擺盪', effect([
        {at:0, angle:-12}, {at:.28, angle:13}, {at:.56, angle:-7}, {at:.77, angle:4}, {at:1},
      ], {fade_in:.14, fade_start:.86})],
      ['shake', '左右抖動', effect([
        {at:0}, {at:.29}, {at:.34, x:-.032}, {at:.39, x:.036},
        {at:.45, x:-.022}, {at:.50, x:.018}, {at:.56}, {at:1},
      ], {fade_in:.10})],
      ['wobble', '斜向晃動', effect([
        {at:0}, {at:.22}, {at:.35, x:.035, y:-.04, angle:-8},
        {at:.51, x:-.025, y:.025, angle:5}, {at:.68}, {at:1},
      ], {fade_in:.14})],
      ['highlight', '明暗脈衝', effect([
        {at:0, opacity:.48}, {at:.26}, {at:.50, opacity:.46}, {at:.75}, {at:1, opacity:.52},
      ], {fade_in:.1, fade_start:.93})],
    ]],
    ['遮罩揭示', [
      ['wipe-right', '向右擦開', reveal('right')],
      ['wipe-left', '向左擦開', reveal('left')],
      ['wipe-down', '向下展開', reveal('down')],
      ['wipe-up', '向上展開', reveal('up')],
      ['open-x', '從中心向兩側展開', reveal('center-x')],
      ['open-y', '從中心向上下展開', reveal('center-y')],
    ]],
    ['退場', [
      ['fade', '原地淡出', {fade_start:.7}],
      ['out-left', '向左滑出', exit({x:-.24})],
      ['out-right', '向右滑出', exit({x:.24})],
      ['out-up', '向上飄走', exit({y:-.24})],
      ['out-down', '向下滑出', exit({y:.25})],
      ['shrink-out', '縮小退場', exit({scale:.26})],
      ['grow-out', '放大退場', exit({scale:2.25})],
      ['turn-out', '旋轉退場', exit({angle:46, x:.10, scale:.83})],
      ['drop-out', '彈起後下墜', effect([
        {at:0}, {at:.59}, {at:.73, y:-.07, angle:-8, ease:'out'},
        {at:1, y:.27, angle:18, opacity:0, ease:'in'},
      ], {fade_in:.12})],
    ]],
  ];

  window.rideTextPresets = {
    neutral,
    groups: groups.map(([label, rows]) => ({
      label, effects: rows.map(([id, name, values]) => ({id, name, animation:{...neutral, ...values}})),
    })),
  };
})();
