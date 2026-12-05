/* RGB tone curves shared by the interactive graph and GPU lookup. */
const toneCurves = (() => {
  const channels=['L','R','G','B'], identity=[[0,0],[1,1]];
  const names={L:'亮度',R:'紅色',G:'綠色',B:'藍色'};
  function spline(points=identity){
    const last=points.length-1, slopes=[];
    for(let i=0;i<last;i++)slopes.push((points[i+1][1]-points[i][1])/(points[i+1][0]-points[i][0]));
    const tangent=points.map((_,i)=>{
      if(i===0)return slopes[0];if(i===last)return slopes[last-1];
      const a=slopes[i-1],b=slopes[i];
      return a*b>0?2*a*b/(a+b):0;
    });
    return value=>{
      let i=0;while(i<last-1 && points[i+1][0]<=value)i++;
      const [x,y]=points[i], [end,next]=points[i+1], w=end-x, t=(value-x)/w;
      return Math.max(0,Math.min(1,(1-t)**2*((1+2*t)*y+t*w*tangent[i])+
          t*t*((3-2*t)*next+(t-1)*w*tangent[i+1])));
    };
  }
  function table(curves){
    const base=spline(curves.L), rgb=channels.slice(1).map(c=>spline(curves[c]));
    const bytes=new Uint8Array(256*4);
    for(let i=0;i<256;i++){const y=base(i/255);rgb.forEach((f,c)=>bytes[4*i+c]=Math.round(f(y)*255));bytes[4*i+3]=255;}
    return bytes;
  }
  function editor(root, actions){
    const graph=root.querySelector('canvas'), buttons=root.querySelector('.channel-buttons'), ctx=graph.getContext('2d');
    const colors={L:'#e5e5e5',R:'#f47b7a',G:'#78c885',B:'#55baff'};
    let channel='L',selected=-1,drag=null,state={},key='';
    function render(curves,force=false){
      state=curves||{};
      const w=Math.max(180,Math.round(graph.clientWidth)), h=Math.max(112,Math.round(graph.clientHeight));
      const d=window.devicePixelRatio||1;
      const k=JSON.stringify([state,channel,selected,w,h,d]);
      if(!force&&k===key)return;key=k;
      graph.width=Math.round(w*d);graph.height=Math.round(h*d);ctx.setTransform(d,0,0,d,0,0);ctx.clearRect(0,0,w,h);
      const px=x=>4+x*(w-8), py=y=>4+(1-y)*(h-8);
      ctx.strokeStyle='#ffffff20';ctx.lineWidth=1;
      for(let i=1;i<4;i++){ctx.beginPath();ctx.moveTo(px(i/4),0);ctx.lineTo(px(i/4),h);ctx.moveTo(0,py(i/4));ctx.lineTo(w,py(i/4));ctx.stroke();}
      for(const c of [...channels.filter(c=>c!==channel),channel]){
        const active=c===channel, points=state[c]||identity, f=spline(points);
        ctx.globalAlpha=active?1:.44;ctx.strokeStyle=colors[c];ctx.fillStyle=colors[c];ctx.lineWidth=active?2:1.4;
        ctx.beginPath();for(let i=0;i<=128;i++){const x=i/128;ctx[i?'lineTo':'moveTo'](px(x),py(f(x)));}ctx.stroke();
        points.forEach(([x,y],i)=>{if(!active && (i===0||i===points.length-1))return;
          ctx.beginPath();ctx.arc(px(x),py(y),active?4.2:3,0,2*Math.PI);ctx.fill();
          if(active&&i===selected){ctx.strokeStyle='white';ctx.stroke();ctx.strokeStyle=colors[c];}
        });
      }
      ctx.globalAlpha=1;
      for(const b of buttons.querySelectorAll('button'))b.setAttribute('aria-pressed',String(b.dataset.channel===channel));
      const pt=(state[channel]||identity)[selected];
      root.querySelector('.curve-value').textContent=names[channel]+'通道'+(pt?'　'+Math.round(pt[0]*255)+' → '+Math.round(pt[1]*255):'');
      root.querySelector('.curve-delete').disabled=selected<=0||selected>=(state[channel]||identity).length-1;
    }
    buttons.onclick=e=>{if(!e.target.dataset.channel)return;channel=e.target.dataset.channel;selected=-1;render(state);};
    const clamp=x=>Math.max(0,Math.min(1,x));
    function coords(e){const r=graph.getBoundingClientRect();return [clamp((e.clientX-r.left-4)/(r.width-8)),clamp(1-(e.clientY-r.top-4)/(r.height-8))];}
    function updated(points){return {...state,[channel]:points};}
    function changePoint(pos){
      const points=structuredClone(state[channel]||identity);
      const lo=selected>0?points[selected-1][0]+.001:0, hi=selected<points.length-1?points[selected+1][0]-.001:1;
      points[selected]=[selected===0?0:selected===points.length-1?1:Math.min(hi,Math.max(lo,pos[0])),clamp(pos[1])];
      return updated(points);
    }
    function apply(curves,commit=false){render(curves);actions.trial({curves});if(commit)actions.save({curves});}
    graph.onpointerdown=e=>{
      if(!e.isPrimary||e.button!==0||root.closest('fieldset').disabled)return;
      const p=coords(e), points=structuredClone(state[channel]||identity),box=graph.getBoundingClientRect();
      let nearest=Infinity;selected=-1;
      points.forEach(([x,y],i)=>{const dist=Math.hypot((p[0]-x)*(box.width-8),(p[1]-y)*(box.height-8));if(dist<12&&dist<nearest){selected=i;nearest=dist;}});
      if(selected<0 && (points.length>=16 || points.some(([x])=>Math.abs(x-p[0])<.002)))return;
      drag={before:state,id:e.pointerId};graph.setPointerCapture(e.pointerId);graph.focus();e.preventDefault();
      if(selected<0){selected=points.findIndex(([x])=>x>p[0]);points.splice(selected,0,p);apply(updated(points));}
      else render(state,true);
    };
    graph.onpointermove=e=>{if(drag?.id===e.pointerId)apply(changePoint(coords(e)));};
    graph.onpointerup=e=>{if(drag?.id!==e.pointerId)return;const moved=state!==drag.before;drag=null;graph.releasePointerCapture(e.pointerId);if(moved)actions.save({curves:state});};
    graph.onpointercancel=()=>{if(drag){const previous=drag.before;drag=null;actions.cancel();render(previous,true);}};
    root.querySelector('.curve-delete').onclick=()=>{const pts=[...(state[channel]||identity)];if(selected<=0||selected>=pts.length-1)return;pts.splice(selected,1);selected=-1;apply(updated(pts),true);};
    root.querySelector('.curve-reset').onclick=()=>{selected=-1;const next={...state};delete next[channel];apply(next,true);};
    graph.onkeydown=e=>{
      const pts=state[channel]||identity;
      if(e.key==='Delete'||e.key==='Backspace'){e.preventDefault();root.querySelector('.curve-delete').click();return;}
      if(e.key==='Enter'&&pts.length===2){e.preventDefault();selected=1;apply(updated([pts[0],[.5,.5],pts[1]]),true);return;}
      if(e.key==='['||e.key===']'){selected=Math.min(pts.length-1,Math.max(0,selected+(e.key===']'?1:-1)));render(state);return;}
      if(selected<0||!e.key.startsWith('Arrow'))return;e.preventDefault();const p=[...pts[selected]],step=(e.shiftKey?10:1)/255;
      if(e.key==='ArrowUp')p[1]+=step;if(e.key==='ArrowDown')p[1]-=step;if(e.key==='ArrowLeft')p[0]-=step;if(e.key==='ArrowRight')p[0]+=step;
      apply(changePoint(p),true);
    };
    new ResizeObserver(()=>render(state)).observe(graph);
    return render;
  }
  return {editor,table,active:curves=>Object.values(curves||{}).some(pts=>pts.some(([x,y])=>x!==y))};
})();
