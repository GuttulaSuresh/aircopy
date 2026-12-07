import { useEffect, useRef, useState } from "react";

// A small KPI tile: label, a number that counts up, and an optional sparkline.
// Idea adapted from easyui's StatCard (MIT, github.com/Surajmaurya1/easyui),
// rewritten without Tailwind or framer-motion so it uses AirCopy's own CSS.

type Props = {
  label: string;
  value: number;
  sub?: string;
  trend?: number[];
  format?: (n: number) => string;
  tone?: "air" | "saffron" | "moss";
};

function useCountUp(target: number): number {
  const [shown, setShown] = useState(0);
  const from = useRef(0);
  useEffect(() => {
    const reduce = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    if (reduce) {
      from.current = target;
      setShown(target);
      return;
    }
    const start = performance.now();
    const begin = from.current;
    const dur = 700;
    let raf = 0;
    const tick = (now: number) => {
      const t = Math.min(1, (now - start) / dur);
      const eased = 1 - Math.pow(1 - t, 3);
      const v = begin + (target - begin) * eased;
      setShown(v);
      from.current = v;
      if (t < 1) raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [target]);
  return shown;
}

function Sparkline({ points }: { points: number[] }) {
  const W = 100, H = 28;
  if (points.length < 2) return null;
  const max = Math.max(...points, 1);
  const step = W / (points.length - 1);
  const xy = points.map((v, i) => [i * step, H - 2 - (v / max) * (H - 4)]);
  const line = xy.map(([x, y], i) => `${i ? "L" : "M"}${x.toFixed(2)} ${y.toFixed(2)}`).join("");
  const area = `${line}L${W} ${H}L0 ${H}Z`;
  return (
    <svg className="stat__spark" viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" aria-hidden>
      <path className="stat__area" d={area} />
      <path className="stat__line" d={line} vectorEffect="non-scaling-stroke" />
    </svg>
  );
}

export function StatCard({ label, value, sub, trend, format = (n) => String(Math.round(n)), tone = "air" }: Props) {
  const shown = useCountUp(value);
  return (
    <div className={`stat stat--${tone}`} role="group" aria-label={`${label}: ${format(value)}`}>
      <p className="stat__label">{label}</p>
      <p className="stat__value" aria-hidden>{format(shown)}</p>
      {sub && <p className="stat__sub">{sub}</p>}
      {trend && <Sparkline points={trend} />}
    </div>
  );
}
