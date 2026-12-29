// kucukkanat/liquid-glass' rounded-box displacement, evaluated analytically at
// the rim instead of generating a bitmap and an SVG filter graph for each card.
const vertex = `#version 300 es
uniform vec2 viewport;
uniform vec4 box;
out vec2 local;
out vec2 screen;
void main() {
  vec2 corner = vec2(gl_VertexID & 1, gl_VertexID >> 1);
  local = (corner - 0.5) * box.zw;
  screen = box.xy + corner * box.zw;
  gl_Position = vec4((screen / viewport * 2.0 - 1.0) * vec2(1.0, -1.0), 0.0, 1.0);
}`;

const fragment = `#version 300 es
precision highp float;
in vec2 local;
in vec2 screen;
uniform sampler2D wallpaper;
uniform vec2 viewport;
uniform vec2 crop;
uniform vec4 box;
uniform vec4 lens;
out vec4 color;
void main() {
  vec2 halfSize = box.zw * 0.5;
  float r = min(lens.x, min(halfSize.x, halfSize.y));
  vec2 q = abs(local) - halfSize + r;
  vec2 corner = max(q, 0.0);
  float outside = length(corner);
  float depth = r - outside - min(max(q.x, q.y), 0.0);
  if (depth < 0.0 || depth >= lens.y) discard;
  vec2 normal = outside > 0.0 ? corner / outside :
                (q.x > q.y ? vec2(1,0) : vec2(0,1));
  float t = 1.0 - depth / lens.y;
  float bend = t*t*t*(t*(t*6.0-15.0)+10.0);
  vec2 delta = -sign(local) * normal * (0.5 * bend) * crop;
  vec2 uv = 0.5 + (screen - viewport * 0.5) * crop + delta * lens.z;
  vec2 fringe = delta * lens.w;
  // Sample one texture. CSS applies the same frost to the rim and the center.
  color = vec4(texture(wallpaper, uv + fringe).r, texture(wallpaper, uv).g,
               texture(wallpaper, uv - fringe).b, 1.0);
}`;

export type Pane = { x: number; y: number; w: number; h: number; shape: number[]; moving: boolean };

/** One transparent canvas over the static wallpaper. Never read pixels back to the CPU. */
export function makeLens(canvas: HTMLCanvasElement, image: HTMLImageElement) {
  const gl = canvas.getContext("webgl2", {
    alpha: true, depth: false, stencil: false, antialias: false, failIfMajorPerformanceCaveat: true,
  });
  if (!gl) return;
  const program = gl.createProgram();
  if (!program) return;
  for (const [type, text] of [[gl.VERTEX_SHADER, vertex], [gl.FRAGMENT_SHADER, fragment]] as const) {
    const shader = gl.createShader(type);
    if (!shader) { gl.deleteProgram(program); return; }
    gl.shaderSource(shader, text);
    gl.compileShader(shader);
    gl.attachShader(program, shader);
    gl.deleteShader(shader);
  }
  gl.linkProgram(program);
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) {
    console.warn("Glass shader unavailable", gl.getProgramInfoLog(program));
    gl.deleteProgram(program);
    return;
  }
  gl.useProgram(program);
  const texture = gl.createTexture();
  if (!texture) { gl.deleteProgram(program); return; }
  gl.bindTexture(gl.TEXTURE_2D, texture);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
  gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, image);
  const box = gl.getUniformLocation(program, "box");
  const shape = gl.getUniformLocation(program, "lens");
  const viewport = gl.getUniformLocation(program, "viewport");
  const crop = gl.getUniformLocation(program, "crop");

  return {
    paint(panes: Pane[], width: number, height: number, scroll: number, top: number, bottom: number) {
      if (!width || !height || gl.isContextLost()) return;
      // Only the soft rim uses this layer. Text, icons and waveforms keep native DPI.
      const ratio = Math.min(1, Math.sqrt(1_500_000 / (width * height)));
      const w = Math.round(width * ratio), h = Math.round(height * ratio);
      if (canvas.width !== w || canvas.height !== h) {
        canvas.width = w;
        canvas.height = h;
        gl.viewport(0, 0, w, h);
      }
      const cover = Math.max(width / image.naturalWidth, height / image.naturalHeight);
      gl.uniform2f(viewport, width, height);
      gl.uniform2f(crop, 1 / (image.naturalWidth * cover), 1 / (image.naturalHeight * cover));
      gl.clear(gl.COLOR_BUFFER_BIT);
      // Fixed controls precede the list, so the clip changes at most once per frame.
      let clipped = false;
      for (const pane of panes) {
        const y = pane.y - (pane.moving ? scroll : 0);
        if (pane.moving && (y >= bottom || y + pane.h <= top)) continue;
        if (pane.moving && !clipped) {
          gl.enable(gl.SCISSOR_TEST);
          const end = Math.round(bottom * h / height);
          gl.scissor(0, h - end, w, end - Math.round(top * h / height));
          clipped = true;
        }
        gl.uniform4f(box, pane.x, y, pane.w, pane.h);
        gl.uniform4fv(shape, pane.shape);
        gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
      }
      if (clipped) gl.disable(gl.SCISSOR_TEST);
    },
    dispose() {
      gl.deleteTexture(texture);
      gl.deleteProgram(program);
    },
  };
}
