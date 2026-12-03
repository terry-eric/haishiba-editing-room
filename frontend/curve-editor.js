/* Geometry for the speed-curve editor. Time is relative to the source clip. */
window.SpeedCurveGraph = (() => {
  const box = {left: 36, right: 244, top: 14, bottom: 120};
  const clamp = (x, lo, hi) => Math.max(lo, Math.min(hi, x));
  const number = (x, fallback) => Number.isFinite(Number(x)) ? Number(x) : fallback;
  const round = (x, precision = 6) => Number(x.toFixed(precision));
  function pointToXY(point, end) {
    const t = clamp(number(point.time, 0), 0, end);
    const speed = clamp(number(point.speed, 1), 0.5, 2);
    return {x: box.left + t / end * (box.right - box.left),
            y: box.bottom - (speed - .5) / 1.5 * (box.bottom - box.top)};
  }
  function movePoint(points, index, x, y, end) {
    if (!(end > 0) || index < 0 || index >= points.length) return points.map(p => ({...p}));
    const result = points.map(p => ({...p}));
    const gap = Math.min(.001, end / (points.length * 10));
    const t = clamp((x - box.left) / (box.right - box.left), 0, 1) * end;
    const speed = .5 + clamp((box.bottom-y) / (box.bottom-box.top), 0, 1) * 1.5;
    result[index].time = index === 0 ? 0 : index === points.length-1 ? end :
      round(clamp(t, result[index-1].time + gap, result[index+1].time - gap));
    result[index].speed = round(speed, 3);
    return result;
  }
  function preset(name, end) {
    const at = fraction => round(end * fraction);
    if (name === 'exit') return [{time:0,speed:1},{time:at(.7),speed:1},{time:end,speed:2}];
    if (name === 'entry') return [{time:0,speed:2},{time:at(.3),speed:1},{time:end,speed:1}];
    if (name === 'middle') return [{time:0,speed:.5},{time:at(.5),speed:2},{time:end,speed:.5}];
    return [{time:0,speed:1},{time:end,speed:1}];
  }
  function svgContent(points, end) {
    const safeEnd = end > 0 ? end : 1;
    const coords = points.map(p=>pointToXY(p,safeEnd));
    const path = coords.map((p,i)=>`${i?'L':'M'}${round(p.x,2)} ${round(p.y,2)}`).join(' ');
    const guides = [2,1,.5].map(v=>{
      const {y}=pointToXY({time:0,speed:v},safeEnd);
      return `<line x1="${box.left}" y1="${y}" x2="${box.right}" y2="${y}" class="curve-grid"/><text x="2" y="${y+4}" class="curve-label">${v}×</text>`;
    }).join('');
    const dots = coords.map((p,i)=>`<circle class="curve-dot" data-index="${i}" cx="${round(p.x,2)}" cy="${round(p.y,2)}" r="7"><title>控制點 ${i+1}：${round(points[i].time,2)} 秒，${round(points[i].speed,2)} 倍</title></circle>`).join('');
    return `${guides}<path d="${path}" class="curve-line"/>${dots}<text x="${box.left}" y="140" class="curve-label">0 秒</text><text x="${box.right}" y="140" class="curve-label" text-anchor="end">${round(safeEnd,2)} 秒</text>`;
  }
  return {box, pointToXY, movePoint, preset, svgContent};
})();
