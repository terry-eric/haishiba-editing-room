(() => {
  'use strict';

  const clamp = (n, lo, hi) => Math.min(hi, Math.max(lo, n));
  const directions = {
    nw: {left:true, top:true, label:'拖左上角調整字級'},
    ne: {left:false, top:true, label:'拖右上角調整字級'},
    sw: {left:true, top:false, label:'拖左下角調整字級'},
    se: {left:false, top:false, label:'拖右下角調整字級'},
  };

  function shift(value, delta, space) {
    return Math.abs(space) < 2 ? value : clamp(value + delta / space, 0, 1);
  }

  window.createTextGestures = function (stage, api) {
    const layer = stage.querySelector('#preview-text');
    const frame = document.createElement('div');
    frame.className = 'text-adjust-frame';
    frame.tabIndex = 0;
    frame.hidden = true;
    frame.setAttribute('role', 'group');
    frame.setAttribute('aria-label', '文字選取框，以方向鍵移動');
    for (const [corner, direction] of Object.entries(directions)) {
      const knob = document.createElement('button');
      knob.className = 'text-adjust-corner';
      knob.type = 'button';
      knob.dataset.corner = corner;
      knob.setAttribute('aria-label', direction.label);
      knob.title = direction.label;
      frame.append(knob);
    }
    stage.append(frame);
    let drag = null;
    let pendingFrame = 0;

    function measure(text) {
      if (!text) return null;
      const selector = '[data-caption-id="' + CSS.escape(text.id) + '"]';
      const node = layer.querySelector(selector);
      if (!node) return null;
      const box = node.getBoundingClientRect();
      const canvas = stage.getBoundingClientRect();
      if (!box.width || !box.height || !canvas.width || !canvas.height) return null;
      const scale = Number(node.dataset.captionScale) || 1;
      return {box, canvas, width:node.offsetWidth*scale, height:node.offsetHeight*scale};
    }

    function render() {
      const enabled = api.enabled();
      stage.classList.toggle('text-preview-editable', enabled);
      const rect = enabled ? measure(api.current()) : null;
      frame.hidden = !rect;
      if (!rect) return;
      const {box, canvas} = rect;
      frame.style.left = (box.left - canvas.left) + 'px';
      frame.style.top = (box.top - canvas.top) + 'px';
      frame.style.width = box.width + 'px';
      frame.style.height = box.height + 'px';
    }

    function moved(text, rect, dx, dy) {
      return {
        x:shift(text.x, dx, rect.canvas.width - rect.width),
        y:shift(text.y, dy, rect.canvas.height - rect.height),
      };
    }

    function resize(text, rect, direction, size) {
      const active = api.current();
      if (!active || active.id !== text.id) return;
      const target = clamp(size, 8, 300);
      if (target === active.size) return;
      // Use the real resized glyph bounds, including wrapping, padding and animation.
      api.change({size:target, x:text.x, y:text.y});
      const resized = measure(api.current());
      if (!resized) return;
      const edgeX = direction.left ? 'right' : 'left';
      const edgeY = direction.top ? 'bottom' : 'top';
      api.change(moved(text, resized, rect.box[edgeX] - resized.box[edgeX],
                      rect.box[edgeY] - resized.box[edgeY]));
    }

    function flush() {
      cancelAnimationFrame(pendingFrame);
      pendingFrame = 0;
      if (!drag || api.current()?.id !== drag.text.id) return;
      const dx = drag.point.x - drag.origin.x, dy = drag.point.y - drag.origin.y;
      if (!drag.changed && Math.hypot(dx, dy) < 2) return;
      drag.changed = true;
      const {text, rect, direction} = drag;
      if (!direction) {
        api.change(moved(text, rect, dx, dy));
        return;
      }
      const {width, height} = rect.box;
      const x = direction.left ? -width : width;
      const y = direction.top ? -height : height;
      const projected = (dx*x + dy*y) / (x*x + y*y);
      resize(text, rect, direction, Math.round(text.size * (1 + projected)));
    }

    function finish(event, cancelled = false) {
      if (!drag || event.pointerId !== drag.id) return;
      if (!cancelled) {
        drag.point = {x:event.clientX, y:event.clientY};
        flush();
      } else if (drag.changed && api.current()?.id === drag.text.id) {
        const {size, x, y} = drag.text;
        api.change({size, x, y});
      }
      cancelAnimationFrame(pendingFrame);
      pendingFrame = 0;
      drag = null;
      if (stage.hasPointerCapture(event.pointerId)) stage.releasePointerCapture(event.pointerId);
    }

    stage.addEventListener('pointerdown', event => {
      if (!api.enabled() || drag || event.button !== 0) return;
      const caption = event.target.closest('[data-caption-id]');
      const onFrame = frame.contains(event.target);
      if (!caption && !onFrame) return;
      event.preventDefault();
      event.stopPropagation();
      if (caption) api.select(caption.dataset.captionId);
      const text = api.current();
      const rect = measure(text);
      if (!rect) return;
      const direction = directions[event.target.closest('[data-corner]')?.dataset.corner];
      const point = {x:event.clientX, y:event.clientY};
      drag = {id:event.pointerId, origin:point, point, text, rect, direction, changed:false};
      stage.setPointerCapture(event.pointerId);
      (direction ? event.target : frame).focus({preventScroll:true});
    });

    stage.addEventListener('pointermove', event => {
      if (event.pointerId !== drag?.id) return;
      drag.point = {x:event.clientX, y:event.clientY};
      if (!pendingFrame) pendingFrame = requestAnimationFrame(flush);
    });
    stage.addEventListener('pointerup', finish);
    stage.addEventListener('pointercancel', event => finish(event, true));
    stage.addEventListener('lostpointercapture', event => finish(event, true));

    frame.addEventListener('keydown', event => {
      const arrows = {ArrowLeft:[-1,0], ArrowRight:[1,0], ArrowUp:[0,-1], ArrowDown:[0,1]};
      const arrow = arrows[event.key];
      const text = api.current();
      const rect = api.enabled() ? measure(text) : null;
      if (!arrow || !rect || drag) return;
      event.preventDefault();
      event.stopPropagation();
      const step = event.shiftKey ? 8 : 1;
      const direction = directions[event.target.dataset.corner];
      if (direction) {
        resize(text, rect, direction, text.size + (arrow[0] - arrow[1]) * step);
      } else {
        api.change(moved(text, rect, arrow[0]*step, arrow[1]*step));
      }
    });

    return {render, isDragging: () => !!drag};
  };
})();
