// The short segments cross over the continuous strand with a panel-coloured gap.
function strand(from: number, to: number) {
  return Array.from({ length: 101 }, (_, i) => {
    const t = from + ((to - from) * i) / 100;
    const x = 20 + 5.62 * (Math.sin(t) + 2 * Math.sin(2 * t));
    const y = 21.7 + 5.62 * (Math.cos(t) - 2 * Math.cos(2 * t));
    return `${i ? "L" : "M"}${x.toFixed(2)},${y.toFixed(2)}`;
  }).join(" ");
}

const mark = (
  <svg width="36" height="37" viewBox="0 0 40 40" fill="none" aria-hidden="true" strokeWidth="4" stroke="var(--accent)">
    <path d={strand(0, 2 * Math.PI) + "Z"} />
    {[0, 120, 240].map((angle) => (
      <g key={angle} transform={`rotate(${angle} 20 21.7)`}>
        <path d={strand(0.11, 0.5)} stroke="var(--surface)" strokeWidth="7" />
        <path d={strand(0.06, 0.56)} />
      </g>
    ))}
  </svg>
);

export function KnotMark() {
  return mark;
}
