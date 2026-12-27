// The portrait opens as a turning kaleidoscope of itself. The turning slows, the mirrored pieces
// unfold and the colour fringes close up, and it settles exactly into the photo. Then the real
// <img> takes over.
//
// Easter egg: click the portrait and it folds back into a kaleidoscope, turns into the next photo
// of me (site.yml, portrait_more), and unfolds again. Each photo's kaleidoscope is cut from its own
// most detailed patch ("spot", worked out by build.py).
//
// Inlined into the home page by build.py. The opening plays whenever <html> has the "kal" class,
// which the head script sets on every visit (not for reduced motion), and again when the browser
// brings the page back from its cache on Back. The click works either way; with reduced motion it
// simply swaps the photo.
(() => {
  const H = document.documentElement;
  const wrap = document.querySelector(".portrait-wrap");
  const img = wrap && wrap.querySelector("img");
  const source = wrap && wrap.querySelector("source");
  const data = document.getElementById("portraits");
  const reveal = () => H.classList.remove("kal");
  if (!img || !data) return reveal();
  const photos = JSON.parse(data.textContent);
  const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
  let current = 0, busy = false;

  // ---- WebGL, set up on first use
  let gl, c, prog, U = {}, tex = [];
  const VS = "attribute vec2 a;varying vec2 v;void main(){v=a*.5+.5;gl_Position=vec4(a,0.,1.);}";
  const FS = `precision mediump float;
uniform sampler2D t0, t1; uniform float k, ph, m; uniform vec2 c0, c1; varying vec2 v;
const float SEG = 6.2831853 / 7.0;
vec2 fold(vec2 p) {                     // mirror the circle into seven wedges
  float r = length(p), a = mod(atan(p.y, p.x) + ph, SEG);
  a = abs(a - SEG * .5);
  return r * vec2(cos(a), sin(a));
}
vec3 look(sampler2D t, vec2 spot, vec2 p) {
  // the wedges are cut around the photo's most detailed spot, drifting a little as they turn
  vec2 kp = fold(p * (1. + .3 * k)) * .5 + spot + .1 * vec2(sin(ph * .8), cos(ph * .6));
  vec2 uv = mix(p, kp, k);                                            // k = 0: the photo itself
  uv += k * .022 * vec2(sin(p.y * 5. + ph * 2.), cos(p.x * 5. - ph * 1.5)); // glassy ripple
  vec2 d = normalize(p + 1e-4) * .005 * k;                            // colour fringing
  vec2 s = uv * .5 + .5;
  return vec3(texture2D(t, s + d).r, texture2D(t, s).g, texture2D(t, s - d).b);
}
void main() {
  vec2 p = v * 2. - 1.;
  vec3 c = m < .001 ? look(t0, c0, p) : m > .999 ? look(t1, c1, p) : mix(look(t0, c0, p), look(t1, c1, p), m);
  float g = dot(c, vec3(.299, .587, .114));
  c = mix(vec3(g), c, 1. + .3 * k);                                   // richer colour while it turns
  c = (c - .5) * (1. + .1 * k) + .5;                                 // and a little more contrast
  gl_FragColor = vec4(clamp(c, 0., 1.), 1.);
}`;
  const setup = () => {
    if (gl !== undefined) return !!gl;
    c = document.createElement("canvas");
    c.className = "kal-canvas";
    c.setAttribute("aria-hidden", "true");
    gl = c.getContext("webgl", { antialias: false }) || null;
    if (!gl) return false;
    const sh = (type, src) => { const s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s); return s; };
    prog = gl.createProgram();
    gl.attachShader(prog, sh(gl.VERTEX_SHADER, VS));
    gl.attachShader(prog, sh(gl.FRAGMENT_SHADER, FS));
    gl.linkProgram(prog);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) return (gl = null, false);
    gl.useProgram(prog);
    gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
    const a = gl.getAttribLocation(prog, "a");
    gl.enableVertexAttribArray(a);
    gl.vertexAttribPointer(a, 2, gl.FLOAT, false, 0, 0);
    for (const n of ["k", "ph", "m", "c0", "c1", "t0", "t1"]) U[n] = gl.getUniformLocation(prog, n);
    gl.uniform1i(U.t0, 0);
    gl.uniform1i(U.t1, 1);
    gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, true);
    for (let i = 0; i < 2; i++) {
      tex[i] = gl.createTexture();
      gl.activeTexture(gl.TEXTURE0 + i);
      gl.bindTexture(gl.TEXTURE_2D, tex[i]);
      for (const [p, val] of [[gl.TEXTURE_MIN_FILTER, gl.LINEAR], [gl.TEXTURE_MAG_FILTER, gl.LINEAR],
                              [gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE]])
        gl.texParameteri(gl.TEXTURE_2D, p, val);
    }
    return true;
  };
  const load = (unit, picture) => {
    gl.activeTexture(gl.TEXTURE0 + unit);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, picture);
  };
  const ease = (t) => (t < .5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);
  // runs an animation; frame(t) returns the uniforms for that moment, t going 0 to 1
  const play = (ms, frame) => new Promise((done) => {
    const size = Math.round(wrap.clientWidth * Math.min(devicePixelRatio || 1, 2));
    if (c.width !== size) { c.width = c.height = size; gl.viewport(0, 0, size, size); }
    c.classList.remove("gone");
    if (!c.parentNode) wrap.appendChild(c);
    const t0 = performance.now();
    const step = (now) => {
      const t = Math.min(1, (now - t0) / ms), u = frame(t);
      gl.uniform1f(U.k, u.k);
      gl.uniform1f(U.ph, u.ph);
      gl.uniform1f(U.m, u.m || 0);
      gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
      t < 1 ? requestAnimationFrame(step) : done();
    };
    requestAnimationFrame(step);
  });
  const fadeOut = () => { c.classList.add("gone"); };

  // ---- the opening
  const opening = () => {
    const safety = setTimeout(reveal, 2500);   // whatever happens, the photo shows
    const start = () => {
      if (!H.classList.contains("kal")) return; // too slow: the photo is already showing
      clearTimeout(safety);
      if (!setup()) return reveal();
      busy = true;
      load(0, img);
      gl.uniform2fv(U.c0, photos[current].spot);
      play(3600, (t) => ({ k: 1 - ease(t), ph: 2.6 * (1 - Math.pow(1 - t, 3)) })).then(() => {
        reveal();                                 // the real photo is now under an identical frame
        fadeOut();
        busy = false;
      });
    };
    (img.complete && img.naturalWidth ? Promise.resolve() : img.decode()).then(start, reveal);
  };
  if (H.classList.contains("kal")) opening();
  // Back from another page: the browser may restore this page as it was, without running it again
  addEventListener("pageshow", (e) => {
    if (e.persisted && !still && !busy) { H.classList.add("kal"); opening(); }
  });

  // ---- the easter egg
  if (photos.length < 2) return;
  const webp = () => (img.currentSrc || img.src).endsWith(".webp");
  const fetchPhoto = (i) => {
    const p = photos[i], next = new Image();
    next.src = webp() ? p.webp[1] : p.jpg[1];
    return next.decode().then(() => next);
  };
  const show = (i) => {                            // put photo i into the real <img>
    const p = photos[i];
    if (source) source.srcset = `${p.webp[0]} 320w, ${p.webp[1]} 640w`;
    img.srcset = `${p.jpg[0]} 320w, ${p.jpg[1]} 640w`;
    img.src = p.jpg[1];
    img.alt = p.alt;
    return img.decode().catch(() => {});
  };
  let preload = fetchPhoto(1).catch(() => null);
  wrap.addEventListener("click", async () => {
    if (busy || H.classList.contains("kal")) return;
    busy = true;
    const nextIndex = (current + 1) % photos.length;
    const next = await preload;
    if (!next) { busy = false; preload = fetchPhoto(nextIndex).catch(() => null); return; }
    if (still || !setup()) {
      await show(nextIndex);
    } else {
      load(0, img);
      load(1, next);
      gl.uniform2fv(U.c0, photos[current].spot);
      gl.uniform2fv(U.c1, photos[nextIndex].spot);
      H.classList.add("kal-swap");                // hide the real photo under the canvas
      await play(3800, (t) => {
        const fold = Math.min(1, t / .28), unfold = Math.max(0, (t - .42) / .58);
        return {
          k: t < .28 ? ease(fold) : t < .42 ? 1 : 1 - ease(unfold),
          m: t < .28 ? 0 : t < .42 ? ease((t - .28) / .14) : 1,
          ph: 3.2 * ease(t),
        };
      });
      await show(nextIndex);
      H.classList.remove("kal-swap");
      fadeOut();
    }
    current = nextIndex;
    preload = fetchPhoto((current + 1) % photos.length).catch(() => null);
    busy = false;
  });
})();
