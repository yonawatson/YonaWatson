// The hand-drawn squiggle on the right (src/squiggle.svg, traced by tools/trace_squiggle.py)
// draws itself as the page scrolls: top of the page = nothing, bottom = the whole drawing.
(() => {
  const svg = document.querySelector('.squiggle'), paths = svg ? [...svg.querySelectorAll('path')] : [];
  if (!paths.length || matchMedia('(prefers-reduced-motion: reduce)').matches) return;  // shown fully drawn
  // each pen stroke is its own path; they draw one after another, as one line
  const lens = paths.map(p => p.getTotalLength()), total = lens.reduce((a, b) => a + b, 0);
  paths.forEach((p, i) => { p.style.strokeDasharray = `${lens[i]} ${lens[i]}`; });
  const draw = f => {
    let left = f * total;
    paths.forEach((p, i) => {
      const n = Math.min(lens[i], Math.max(0, left));
      p.style.strokeDashoffset = lens[i] - n;
      p.style.visibility = n > 0 ? 'visible' : 'hidden';  // round caps would show a dot at length 0
      left -= lens[i];
    });
  };
  let shown = 0, target = 0, raf = 0;
  const goal = () => {
    const max = document.documentElement.scrollHeight - innerHeight;
    target = max > 0 ? Math.min(1, Math.max(0, scrollY / max)) : 1;
  };
  const tick = () => {
    shown += (target - shown) * 0.18;  // eases toward the scroll position, like a pen catching up
    if (Math.abs(target - shown) < 0.002) shown = target;  // settle exactly: empty at the top, whole at the bottom
    draw(shown);
    raf = shown === target ? 0 : requestAnimationFrame(tick);
  };
  const update = () => { goal(); if (!raf) raf = requestAnimationFrame(tick); };
  goal(); shown = target; draw(shown);
  addEventListener('scroll', update, { passive: true });
  addEventListener('resize', update);
  svg.classList.add('ready');
})();
