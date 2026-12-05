/* WebGL 1 implementation of a 3D .cube LUT with trilinear interpolation. */
window.createLutPreview = function(canvas) {
  // Ask the browser to prefer the discrete GPU when one is available. This is
  // only a hint; browser settings and drivers choose the actual renderer.
  const gl = canvas.getContext('webgl', { alpha: true, premultipliedAlpha: false, powerPreference: 'high-performance' });
  if (!gl) return null;
  const vs = 'attribute vec2 p; varying vec2 uv; void main(){uv=(p+1.0)*0.5;gl_Position=vec4(p,0.0,1.0);}';
  const fs = `precision highp float;
    varying vec2 uv; uniform sampler2D image; uniform sampler2D lut;
    uniform float n; uniform float strength; uniform vec3 lo; uniform vec3 hi;
    uniform float brightness; uniform float contrast; uniform float saturation;
    vec3 lookup(vec3 c) {
      vec3 q=clamp((c-lo)/(hi-lo),0.0,1.0)*(n-1.0);
      float z0=floor(q.b), z1=min(z0+1.0,n-1.0);
      vec2 a=vec2((q.r+z0*n+0.5)/(n*n),(q.g+0.5)/n);
      vec2 b=vec2((q.r+z1*n+0.5)/(n*n),(q.g+0.5)/n);
      return mix(texture2D(lut,a).rgb,texture2D(lut,b).rgb,fract(q.b));
    }
    uniform sampler2D m_lut; uniform float m_n,m_strength; uniform vec3 m_lo,m_hi,m_eq,m_gain;
    vec3 m_lookup(vec3 c) {
      vec3 q=clamp((c-m_lo)/(m_hi-m_lo),0.0,1.0)*(m_n-1.0);
      float z0=floor(q.b), z1=min(z0+1.0,m_n-1.0);
      vec2 a=vec2((q.r+z0*m_n+0.5)/(m_n*m_n),(q.g+0.5)/m_n);
      vec2 b=vec2((q.r+z1*m_n+0.5)/(m_n*m_n),(q.g+0.5)/m_n);
      return mix(texture2D(m_lut,a).rgb,texture2D(m_lut,b).rgb,fract(q.b));
    }
    uniform sampler2D m_curves;
    uniform float m_curve_on;
    vec3 applyCurves(vec3 rgb) {
      if(m_curve_on<0.5)return rgb;
      vec3 q=(clamp(rgb,0.0,1.0)*255.0+0.5)/256.0;
      return vec3(texture2D(m_curves,vec2(q.r,.5)).r,texture2D(m_curves,vec2(q.g,.5)).g,texture2D(m_curves,vec2(q.b,.5)).b);
    }
    void main(){vec4 c=texture2D(image,uv); vec3 rgb=clamp((c.rgb-0.5)*contrast+0.5+brightness,0.0,1.0);float luma=dot(rgb,vec3(0.299,0.587,0.114));rgb=clamp(mix(vec3(luma),rgb,saturation),0.0,1.0);rgb=mix(rgb,lookup(rgb),strength);if(m_strength>0.0)rgb=mix(rgb,m_lookup(rgb),m_strength);
    rgb=(rgb-0.5)*m_eq.y+0.5+m_eq.x; rgb=mix(vec3(dot(rgb,vec3(.2126,.7152,.0722))),rgb,m_eq.z)*m_gain;gl_FragColor=vec4(clamp(applyCurves(rgb),0.0,1.0),c.a);}`;
  function compile(type,src){const s=gl.createShader(type);gl.shaderSource(s,src);gl.compileShader(s);if(!gl.getShaderParameter(s,gl.COMPILE_STATUS))throw Error(gl.getShaderInfoLog(s));return s}
  const program=gl.createProgram(); gl.attachShader(program,compile(gl.VERTEX_SHADER,vs)); gl.attachShader(program,compile(gl.FRAGMENT_SHADER,fs)); gl.linkProgram(program);
  if(!gl.getProgramParameter(program,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(program));
  gl.useProgram(program); const buf=gl.createBuffer();gl.bindBuffer(gl.ARRAY_BUFFER,buf);gl.bufferData(gl.ARRAY_BUFFER,new Float32Array([-1,-1,1,-1,-1,1,1,1]),gl.STATIC_DRAW);
  const pos=gl.getAttribLocation(program,'p');gl.enableVertexAttribArray(pos);gl.vertexAttribPointer(pos,2,gl.FLOAT,false,0,0);
  const uniforms = {};
  for (const name of ['m_curves','m_curve_on','m_lut','m_n','m_strength','m_lo','m_hi','m_eq','m_gain','brightness', 'contrast', 'hi', 'image', 'lo', 'lut', 'n', 'saturation', 'strength']) {
    uniforms[name] = gl.getUniformLocation(program, name);
  }
  const maxTextureSize = gl.getParameter(gl.MAX_TEXTURE_SIZE);
  const texImage=gl.createTexture(), texLut=gl.createTexture();
  function setup(tex,unit){gl.activeTexture(unit);gl.bindTexture(gl.TEXTURE_2D,tex);gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_S,gl.CLAMP_TO_EDGE);gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_T,gl.CLAMP_TO_EDGE);gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,gl.LINEAR);gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MAG_FILTER,gl.LINEAR)}
  setup(texImage,gl.TEXTURE0);setup(texLut,gl.TEXTURE1);gl.uniform1i(uniforms['image'],0);gl.uniform1i(uniforms['lut'],1);
  gl.activeTexture(gl.TEXTURE1);gl.bindTexture(gl.TEXTURE_2D,texLut);
  gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,1,1,0,gl.RGBA,gl.UNSIGNED_BYTE,new Uint8Array([0,0,0,255]));
  const masterTexture=gl.createTexture();
  setup(masterTexture,gl.TEXTURE2);gl.uniform1i(uniforms.m_lut,2);
  gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,1,1,0,gl.RGBA,gl.UNSIGNED_BYTE,new Uint8Array([0,0,0,255]));
  const curveTexture=gl.createTexture();
  setup(curveTexture,gl.TEXTURE3);gl.uniform1i(uniforms.m_curves,3);
  gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,256,1,0,gl.RGBA,gl.UNSIGNED_BYTE,toneCurves.table({}));
  let lastCurveKey='{}', previousMaster=null;
  let lutKey='';
  let watchedSource = null, uploadedUrl = '', uploadedTime = -1;
  function invalidateFrame() { uploadedTime = -1; }
  function uploadFrame(source) {
    if (source !== watchedSource) {
      for (const event of ['load','loadeddata','seeking','seeked','emptied']) {
        watchedSource?.removeEventListener(event, invalidateFrame, true);
        source.addEventListener(event, invalidateFrame, true);
      }
      watchedSource = source;
      invalidateFrame();
    }
    const isVideo = source.tagName === 'VIDEO';
    const stable = !isVideo || (source.paused && !source.seeking && source.readyState >= 2);
    const time = isVideo ? source.currentTime : 0;
    if (stable && uploadedTime === time && uploadedUrl === source.currentSrc) return;
    gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL,true);
    gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,gl.RGBA,gl.UNSIGNED_BYTE,source);
    uploadedTime = stable ? time : -1;
    uploadedUrl = source.currentSrc;
  }
  function pack(cube,n,unit,texture){
      const values=cube.data;if(!Array.isArray(values)||values.length!==n*n*n*3)throw Error('LUT 資料格式錯誤');
      const bytes=new Uint8Array(values.length);for(let i=0;i<values.length;i++)bytes[i]=Math.round(Math.max(0,Math.min(1,values[i]))*255);
      gl.activeTexture(unit);gl.bindTexture(gl.TEXTURE_2D,texture);gl.pixelStorei(gl.UNPACK_ALIGNMENT,1);gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL,false);
      // .cube is red-fastest, then green, then blue; rearrange into rows of green and slices of blue.
      const packed=new Uint8Array(bytes.length);for(let b=0;b<n;b++)for(let g=0;g<n;g++)for(let r=0;r<n;r++){const from=3*(r+n*g+n*n*b),to=3*(r+n*b+n*n*g);packed.set(bytes.subarray(from,from+3),to)}
      gl.texImage2D(gl.TEXTURE_2D,0,gl.RGB,n*n,n,0,gl.RGB,gl.UNSIGNED_BYTE,packed);
  }
  return {draw(source, cube, key, intensity, adjustments={},master=defaultMaster,masterCube=null){
    const n=cube?.size??2; if(!Number.isInteger(n)||n<2||n*n>maxTextureSize)throw Error('LUT 尺寸超出瀏覽器支援範圍');
    if(cube&&lutKey!==key){pack(cube,n,gl.TEXTURE1,texLut);
      lutKey=key;
    }
    const w=source.videoWidth||source.naturalWidth,h=source.videoHeight||source.naturalHeight;
    if(!w||!h)return false;
    const factor=Math.min(1,1280/Math.max(w,h));const targetWidth=Math.max(1,Math.round(w*factor)),targetHeight=Math.max(1,Math.round(h*factor));
    // Reassigning either canvas dimension reallocates the drawing buffer, so
    // keep it stable while successive frames have the same resolution.
    if(canvas.width!==targetWidth)canvas.width=targetWidth;if(canvas.height!==targetHeight)canvas.height=targetHeight;
    gl.viewport(0,0,canvas.width,canvas.height);gl.useProgram(program);gl.activeTexture(gl.TEXTURE0);gl.bindTexture(gl.TEXTURE_2D,texImage);uploadFrame(source);
    if(masterCube && masterCube!==previousMaster){
      pack(masterCube,masterCube.size,gl.TEXTURE2,masterTexture);previousMaster=masterCube;
    }
    gl.uniform1f(uniforms.m_n,masterCube?.size??2);
    gl.uniform1f(uniforms.m_strength,masterCube?master.lut_intensity:0);
    gl.uniform3fv(uniforms.m_lo,masterCube?.domain_min??[0,0,0]);
    gl.uniform3fv(uniforms.m_hi,masterCube?.domain_max??[1,1,1]);
    gl.uniform3fv(uniforms.m_eq,[master.brightness,master.contrast,master.saturation]);
    const curves=master.curves||{}, curveKey=JSON.stringify(curves);
    if(curveKey!==lastCurveKey){
      gl.activeTexture(gl.TEXTURE3);gl.bindTexture(gl.TEXTURE_2D,curveTexture);
      gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,256,1,0,gl.RGBA,gl.UNSIGNED_BYTE,toneCurves.table(curves));lastCurveKey=curveKey;
    }
    gl.uniform1f(uniforms.m_curve_on,toneCurves.active(curves)?1:0);
    gl.uniform3fv(uniforms.m_gain,masterGains(master));
    gl.uniform1f(uniforms['n'],n);gl.uniform1f(uniforms['strength'],intensity);
    gl.uniform1f(uniforms['brightness'],Number(adjustments.brightness??0));gl.uniform1f(uniforms['contrast'],Number(adjustments.contrast??1));gl.uniform1f(uniforms['saturation'],Number(adjustments.saturation??1));
    gl.uniform3fv(uniforms['lo'],cube?.domain_min??[0,0,0]);
    gl.uniform3fv(uniforms['hi'],cube?.domain_max??[1,1,1]);
    gl.drawArrays(gl.TRIANGLE_STRIP,0,4);return true;
  }};
};
