// Dependency-free 3D scan of a vehicle, drawn on a 2D canvas.
const canvas = document.querySelector("#scan");
if (canvas) {
  const ctx = canvas.getContext("2d");
  const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const profile = [[-2.3,-.35],[-2.3,.15],[-1.9,.32],[-1.05,.42],[-.55,.98],[.75,1],[1.45,.5],[2.2,.36],[2.35,.05],[2.3,-.35],[1.85,-.35],[1.7,0],[1.35,.12],[1,0],[.85,-.35],[-.85,-.35],[-1,0],[-1.35,.12],[-1.7,0],[-1.85,-.35],[-2.3,-.35]];
  const lines = [];
  const widths = [-.95,-.5,0,.5,.95];
  const at = (p, z) => [p[0], p[1], z * (p[1] > .55 ? .72 : 1)];
  widths.forEach((z) => lines.push(profile.map((p) => at(p, z))));
  profile.forEach((p) => lines.push(widths.map((z) => at(p, z))));
  for (const x of [-1.35, 1.35]) for (const z of [-.98, .98]) for (const r of [.4, .22]) {
    lines.push(Array.from({ length: 25 }, (_, i) => [x + Math.cos(i / 12 * Math.PI) * r, -.35 + Math.sin(i / 12 * Math.PI) * r, z]));
  }
  let yaw = -.6, drag = null, size = [0, 0], visible = true, raf = 0;
  const resize = () => {
    const dpr = Math.min(devicePixelRatio || 1, 2), r = canvas.getBoundingClientRect();
    canvas.width = r.width * dpr; canvas.height = r.height * dpr; size = [r.width, r.height];
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  };
  const project = ([x, y, z]) => {
    const c = Math.cos(yaw), s = Math.sin(yaw), tilt = .34;
    const rx = x * c - z * s, rz = x * s + z * c;
    const ry = y * Math.cos(tilt) + rz * Math.sin(tilt);
    const depth = 7 + rz * Math.cos(tilt) - y * Math.sin(tilt);
    const f = size[0] * 1.12 / depth;
    return [size[0] / 2 + rx * f, size[1] / 2 - (ry - .25) * f];
  };
  const stroke = (pts, style, width = 1) => {
    ctx.beginPath();
    pts.forEach((p, i) => { const [a, b] = project(p); i ? ctx.lineTo(a, b) : ctx.moveTo(a, b); });
    ctx.strokeStyle = style; ctx.lineWidth = width; ctx.stroke();
  };
  const draw = (t) => {
    ctx.clearRect(0, 0, ...size);
    for (let r = 1; r <= 4; r++) stroke(Array.from({ length: 49 }, (_, i) => [Math.cos(i / 24 * Math.PI) * r * .85, -.8, Math.sin(i / 24 * Math.PI) * r * .5]), "rgba(111,227,214,.12)");
    const scan = still ? 1.6 : Math.sin(t / 1400) * 2.4;
    for (const line of lines) for (let i = 1; i < line.length; i++) {
      const mid = (line[i][0] + line[i - 1][0]) / 2, hot = mid > 1.45 && line[i][2] > 0;
      const near = Math.max(0, 1 - Math.abs(mid - scan) * 2.2);
      stroke([line[i - 1], line[i]], hot ? `rgba(255,122,122,${.55 + near * .45})` : near ? `rgba(111,227,214,${.3 + near * .7})` : "rgba(216,181,108,.34)", near ? 1.8 : 1);
    }
    stroke([[scan,-.8,-1.25],[scan,1.25,-1.25],[scan,1.25,1.25],[scan,-.8,1.25],[scan,-.8,-1.25]], "rgba(111,227,214,.55)");
    const [px, py] = project([1.95, .3, .95]);
    ctx.fillStyle = "#ff7a7a"; ctx.beginPath(); ctx.arc(px, py, 4, 0, 7); ctx.fill();
    ctx.font = "600 12px Manrope, sans-serif"; ctx.fillText("impact zone", Math.min(px + 9, size[0] - 76), py - 12);
  };
  const frame = (t) => { if (!drag && !still) yaw += .0022; draw(t); raf = visible && !still ? requestAnimationFrame(frame) : 0; };
  const kick = () => { if (!raf) raf = requestAnimationFrame(frame); };
  canvas.addEventListener("pointerdown", (e) => { drag = e.clientX; canvas.setPointerCapture(e.pointerId); });
  canvas.addEventListener("pointermove", (e) => { if (drag !== null) { yaw += (e.clientX - drag) * .008; drag = e.clientX; kick(); } });
  for (const ev of ["pointerup", "pointercancel"]) canvas.addEventListener(ev, () => { drag = null; });
  new ResizeObserver(() => { resize(); kick(); }).observe(canvas);
  new IntersectionObserver(([e]) => { visible = e.isIntersecting; if (visible) kick(); }).observe(canvas);
}
