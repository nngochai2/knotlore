/** The Cobalt weave. Sort all thread segments by depth once per theme,
 * then draw only the travelling highlights on the second canvas. */
const { sin, cos, PI } = Math;
const tau = PI * 2,
  C = cos(0.29),
  S = sin(0.29);

export const width = 620;
export const height = 440;

// Keep projection and depth identical for the static weave and its moving highlights.
function section(t: number) {
  const x = sin(t) + 2 * sin(2 * t),
    y = cos(t) - 2 * cos(2 * t),
    z = -1.26 * sin(3 * t);
  const dx = cos(t) + 4 * cos(2 * t),
    dy = -sin(t) + 4 * sin(2 * t),
    dz = -3.78 * cos(3 * t);
  const d = Math.hypot(dx, dy),
    l = Math.hypot(d, dz);
  return (j: number) => {
    const a = (j / 64) * tau + 2 * t,
      r = 0.565 + 0.085 * sin(3 * t + 0.8) + 0.015 * cos(a * 8);
    const u = x + r * ((-dy * cos(a)) / d - (dx * dz * sin(a)) / (l * d)),
      v = y + r * ((dx * cos(a)) / d - (dy * dz * sin(a)) / (l * d));
    const depth = z + (r * d * sin(a)) / l;
    return {
      x: 310 + 79 * (C * u - S * v),
      y: 234 + 60 * (S * u + C * v),
      depth,
      lit: (sin(a) * d) / l,
      angle: a,
      t,
    };
  };
}

function hueAt(p: { x: number; t: number }) {
  return 258 - (65 * (p.x - 80)) / 470 + 9 * sin(p.t * 3);
}

export function drawKnot(c: CanvasRenderingContext2D, night: boolean) {
  c.clearRect(0, 0, width, height);
  const start = section(0);
  let prev = Array.from({ length: 64 }, (_, j) => start(j));
  const lines = [];
  for (let i = 1; i <= 480; i++) {
    const at = section((i * tau) / 480),
      row = Array.from({ length: 64 }, (_, j) => at(j));
    for (let j = 0; j < row.length; j++) {
      const p = row[j],
        q = prev[j];
      lines.push({ p, q, z: (p.depth + q.depth) / 2, j });
    }
    prev = row;
  }
  lines.sort((a, b) => a.z - b.z);
  c.lineCap = "round";
  for (const { p, q, j } of lines) {
    const hue = hueAt(p);
    const lum =
      (night ? 51 : 34) +
      p.depth * 6 +
      12 * cos(p.angle * 2 + 1) +
      7 * sin(p.t * 5) +
      3 * (j % 3);
    c.strokeStyle = `hsla(${hue},91%,${lum}%,${p.lit < 0 ? 0.24 : 0.87})`;
    c.lineWidth = night ? 1.25 : 1.38;
    c.beginPath();
    c.moveTo(q.x, q.y);
    c.lineTo(p.x, p.y);
    c.stroke();
  }
}

// Each moving trace follows actual threads on the projected surface. Only this transparent layer repaints.
export function paintLight(
  c: CanvasRenderingContext2D,
  time: number,
  night: boolean,
  focus: number,
) {
  c.clearRect(0, 0, width, height);
  c.lineCap = "round";
  for (let n = 0; n < 3; n++) {
    const t = (time * tau) / 14 + (n * tau) / 3;
    const head = section(t)(11 + n * 21);
    const hue = hueAt(head);
    const intensity =
      (0.67 + 0.24 * head.depth + 0.16 * head.lit) *
      (focus < 0 ? 1 : focus === n ? 1.4 : 0.32);
    const clear = `hsla(${hue},91%,${night ? 79 : 59}%,0)`;
    const bright = `hsl(${hue},91%,${night ? 79 : 59}%)`;
    const shade = `hsl(${hue},91%,${night ? 52 : 27}%)`;
    for (let j = -4; j <= 4; j++) {
      const strand = 11 + n * 21 + j;
      const offset = t - 0.013 * Math.abs(j);
      c.beginPath();
      const tip = section(offset)(strand);
      c.moveTo(tip.x, tip.y);
      const span = 0.49 - 0.07 * Math.abs(j);
      for (let k = 1; k <= 28; k++) {
        const p = section(offset - (span * k) / 28)(strand);
        c.lineTo(p.x, p.y);
      }
      const tail = section(offset - span)(strand);
      const g = c.createLinearGradient(tail.x, tail.y, tip.x, tip.y);
      g.addColorStop(0, clear);
      g.addColorStop(0.6, j % 2 === 0 ? bright : shade);
      g.addColorStop(1, j % 2 === 0 ? "white" : bright);
      c.globalAlpha = Math.min(1, intensity * (1 - Math.abs(j) * 0.15));
      c.strokeStyle = g;
      c.lineWidth = j === 0 ? 2.8 : 1.65;
      c.stroke();
    }
    c.globalAlpha = Math.min(0.94, intensity);
    const radius = focus === n ? 26 : 18;
    const g = c.createRadialGradient(head.x, head.y, 0, head.x, head.y, radius);
    g.addColorStop(0, "white");
    g.addColorStop(0.24, bright);
    g.addColorStop(1, clear);
    c.fillStyle = g;
    c.fillRect(head.x - radius, head.y - radius, radius * 2, radius * 2);
    c.beginPath();
    c.arc(head.x, head.y, focus === n ? 4 : 3, 0, tau);
    c.fillStyle = "white";
    c.fill();
  }
  c.globalAlpha = 1;
}
