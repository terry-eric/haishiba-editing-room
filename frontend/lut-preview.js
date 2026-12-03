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
    void main(){vec4 c=texture2D(image,uv); vec3 rgb=clamp((c.rgb-0.5)*contrast+0.5+brightness,0.0,1.0);float luma=dot(rgb,vec3(0.299,0.587,0.114));rgb=clamp(mix(vec3(luma),rgb,saturation),0.0,1.0);gl_FragColor=vec4(mix(rgb,lookup(rgb),strength),c.a);}`;
  function compile(type,src){const s=gl.createShader(type);gl.shaderSource(s,src);gl.compileShader(s);if(!gl.getShaderParameter(s,gl.COMPILE_STATUS))throw Error(gl.getShaderInfoLog(s));return s}
  const program=gl.createProgram(); gl.attachShader(program,compile(gl.VERTEX_SHADER,vs)); gl.attachShader(program,compile(gl.FRAGMENT_SHADER,fs)); gl.linkProgram(program);
  if(!gl.getProgramParameter(program,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(program));
  gl.useProgram(program); const buf=gl.createBuffer();gl.bindBuffer(gl.ARRAY_BUFFER,buf);gl.bufferData(gl.ARRAY_BUFFER,new Float32Array([-1,-1,1,-1,-1,1,1,1]),gl.STATIC_DRAW);
  const pos=gl.getAttribLocation(program,'p');gl.enableVertexAttribArray(pos);gl.vertexAttribPointer(pos,2,gl.FLOAT,false,0,0);
  const texImage=gl.createTexture(), texLut=gl.createTexture();
  function setup(tex,unit){gl.activeTexture(unit);gl.bindTexture(gl.TEXTURE_2D,tex);gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_S,gl.CLAMP_TO_EDGE);gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_T,gl.CLAMP_TO_EDGE);gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,gl.LINEAR);gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MAG_FILTER,gl.LINEAR)}
  setup(texImage,gl.TEXTURE0);setup(texLut,gl.TEXTURE1);gl.uniform1i(gl.getUniformLocation(program,'image'),0);gl.uniform1i(gl.getUniformLocation(program,'lut'),1);
  let lutKey='';
  return {draw(source, cube, key, intensity, adjustments={}){
    const n=cube.size; if(!Number.isInteger(n)||n<2||n*n>gl.getParameter(gl.MAX_TEXTURE_SIZE))throw Error('LUT 尺寸超出瀏覽器支援範圍');
    if(lutKey!==key){
      const values=cube.data;if(!Array.isArray(values)||values.length!==n*n*n*3)throw Error('LUT 資料格式錯誤');
      const bytes=new Uint8Array(values.length);for(let i=0;i<values.length;i++)bytes[i]=Math.round(Math.max(0,Math.min(1,values[i]))*255);
      gl.activeTexture(gl.TEXTURE1);gl.bindTexture(gl.TEXTURE_2D,texLut);gl.pixelStorei(gl.UNPACK_ALIGNMENT,1);gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL,false);
      // .cube is red-fastest, then green, then blue; rearrange into rows of green and slices of blue.
      const packed=new Uint8Array(bytes.length);for(let b=0;b<n;b++)for(let g=0;g<n;g++)for(let r=0;r<n;r++){const from=3*(r+n*g+n*n*b),to=3*(r+n*b+n*n*g);packed.set(bytes.subarray(from,from+3),to)}
      gl.texImage2D(gl.TEXTURE_2D,0,gl.RGB,n*n,n,0,gl.RGB,gl.UNSIGNED_BYTE,packed);lutKey=key;
    }
    const w=source.videoWidth||source.naturalWidth,h=source.videoHeight||source.naturalHeight;
    if(!w||!h)return false;
    const factor=Math.min(1,1280/Math.max(w,h));const targetWidth=Math.max(1,Math.round(w*factor)),targetHeight=Math.max(1,Math.round(h*factor));
    // Reassigning either canvas dimension reallocates the drawing buffer, so
    // keep it stable while successive frames have the same resolution.
    if(canvas.width!==targetWidth)canvas.width=targetWidth;if(canvas.height!==targetHeight)canvas.height=targetHeight;
    gl.viewport(0,0,canvas.width,canvas.height);gl.useProgram(program);gl.activeTexture(gl.TEXTURE0);gl.bindTexture(gl.TEXTURE_2D,texImage);gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL,true);gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,gl.RGBA,gl.UNSIGNED_BYTE,source);
    gl.uniform1f(gl.getUniformLocation(program,'n'),n);gl.uniform1f(gl.getUniformLocation(program,'strength'),intensity);
    gl.uniform1f(gl.getUniformLocation(program,'brightness'),Number(adjustments.brightness??0));gl.uniform1f(gl.getUniformLocation(program,'contrast'),Number(adjustments.contrast??1));gl.uniform1f(gl.getUniformLocation(program,'saturation'),Number(adjustments.saturation??1));
    gl.uniform3fv(gl.getUniformLocation(program,'lo'),cube.domain_min);gl.uniform3fv(gl.getUniformLocation(program,'hi'),cube.domain_max);gl.drawArrays(gl.TRIANGLE_STRIP,0,4);return true;
  }};
};
