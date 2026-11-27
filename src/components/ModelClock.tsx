import { useEffect, useMemo, useRef } from "react";
import "./ModelClock.css";

/** Pakistan Standard Time (UTC+5), the local time at every station in the catalog. */
const PKT_OFFSET_MIN = 5 * 60;
const OFFSET_MS = PKT_OFFSET_MIN * 60_000;
const WEEKDAYS = ["SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"];
const MONTHS = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"];

/** Sunrise and sunset (minutes after local midnight, PKT) by the NOAA solar equations. */
function sunTimes(date: Date, lat: number, lon: number) {
  const start = Date.UTC(date.getUTCFullYear(), 0, 0);
  const day = Math.floor((date.getTime() - start) / 86_400_000);
  const g = ((2 * Math.PI) / 365) * (day - 1);
  const eqTime = 229.18 * (0.000075 + 0.001868 * Math.cos(g) - 0.032077 * Math.sin(g) - 0.014615 * Math.cos(2 * g) - 0.040849 * Math.sin(2 * g));
  const decl = 0.006918 - 0.399912 * Math.cos(g) + 0.070257 * Math.sin(g) - 0.006758 * Math.cos(2 * g) + 0.000907 * Math.sin(2 * g) - 0.002697 * Math.cos(3 * g) + 0.00148 * Math.sin(3 * g);
  const phi = (lat * Math.PI) / 180;
  const cosH = Math.cos((90.833 * Math.PI) / 180) / (Math.cos(phi) * Math.cos(decl)) - Math.tan(phi) * Math.tan(decl);
  const h = (Math.acos(Math.max(-1, Math.min(1, cosH))) * 180) / Math.PI;
  const noonUtc = 720 - 4 * lon - eqTime;
  return { rise: noonUtc - 4 * h + PKT_OFFSET_MIN, set: noonUtc + 4 * h + PKT_OFFSET_MIN };
}

const C = 100; // centre of the 200 x 200 dial
const polar = (deg: number, r: number): [number, number] => {
  const a = ((deg - 90) * Math.PI) / 180;
  return [C + r * Math.cos(a), C + r * Math.sin(a)];
};
/** Filled pie sector from the centre, clockwise between two angles (degrees, 0 = top). */
function sector(from: number, to: number, r: number) {
  const sweep = (((to - from) % 360) + 360) % 360;
  const [x1, y1] = polar(from, r);
  const [x2, y2] = polar(from + sweep, r);
  return `M ${C} ${C} L ${x1.toFixed(2)} ${y1.toFixed(2)} A ${r} ${r} 0 ${sweep > 180 ? 1 : 0} 1 ${x2.toFixed(2)} ${y2.toFixed(2)} Z`;
}
const two = (n: number) => String(n).padStart(2, "0");
/** 24 h dial: midnight at the top, 6 am right, midday at the bottom, 6 pm left. */
const dialDeg = (minutes: number) => (minutes / 1440) * 360;
const minutesOfDay = (ms: number) => (((ms + OFFSET_MS) / 60_000) % 1440 + 1440) % 1440;
const ampm = (hour: number) => `${hour % 12 === 0 ? 12 : hour % 12} ${hour < 12 ? "am" : "pm"}`;

// Fixed star field for the night sky (deterministic, so it never flickers between renders).
const STARS = Array.from({ length: 46 }, (_, i) => {
  const a = (i * 137.508) % 360;
  const r = 14 + ((i * 53) % 64);
  const [x, y] = polar(a, r);
  return { x, y, s: 0.35 + ((i * 7) % 5) * 0.16, d: (i % 6) * 0.6 };
});

export type ClockMarker = { time: string; sharp: boolean; label: string };

type Props = {
  /** ISO time of the shown model frame. */
  time?: string;
  /** ISO time of the next frame; while playing the hand glides continuously towards it. */
  nextTime?: string;
  /** First and last frame times, for the event day and progress. */
  start?: string;
  end?: string;
  lat: number;
  lon: number;
  playing: boolean;
  /** Milliseconds between frames at the current speed. */
  frameMs: number;
  /** Real satellite pictures; those taken on the shown day appear as blips at their hour. */
  markers?: ClockMarker[];
};

/**
 * Model time on a 24-hour day/night dial: midnight at the top, midday at the bottom.
 * The golden part is daylight at the outlet that day (real sunrise to sunset), the dark
 * part is night sky; one hand carries a sun or a moon, so day/night and am/pm read at a glance.
 */
export default function ModelClock({ time, nextTime, start, end, lat, lon, playing, frameMs, markers = [] }: Props) {
  const handRef = useRef<SVGGElement>(null);
  const t = time ? Date.parse(time) : undefined;
  const next = nextTime ? Date.parse(nextTime) : undefined;
  const startT = start ? Date.parse(start) : t ?? 0;
  const endT = end ? Date.parse(end) : t ?? 0;
  const baseMinutes = Math.floor((startT + OFFSET_MS) / 86_400_000) * 1440;

  const dayStart = t === undefined ? 0 : Math.floor((t + OFFSET_MS) / 86_400_000) * 86_400_000 - OFFSET_MS;
  const blips = useMemo(
    () =>
      markers
        .map((m) => ({ ...m, at: Date.parse(m.time) }))
        .filter((m) => m.at >= dayStart && m.at < dayStart + 86_400_000)
        .map((m) => {
          const [x, y] = polar(dialDeg(minutesOfDay(m.at)), 66);
          return { ...m, x, y };
        }),
    [markers, dayStart],
  );
  const sun = useMemo(() => (t === undefined ? undefined : sunTimes(new Date(t), lat, lon)), [t, lat, lon]);

  // Hand: glides continuously while playing (one turn per day), eases when paused or scrubbed.
  useEffect(() => {
    if (t === undefined) return;
    const apply = (ms: number, ease: string) => {
      const el = handRef.current;
      if (!el) return;
      const elapsed = (ms + OFFSET_MS) / 60_000 - baseMinutes;
      el.style.transition = ease;
      el.style.transform = `rotate(${elapsed * 0.25}deg)`;
    };
    if (!playing || next === undefined) {
      apply(t, "transform 420ms cubic-bezier(0.22, 1, 0.36, 1)");
      return;
    }
    const startedAt = performance.now();
    let raf = 0;
    const tick = () => {
      const f = Math.min(1, (performance.now() - startedAt) / frameMs);
      apply(t + (next - t) * f, "none");
      if (f < 1) raf = requestAnimationFrame(tick);
    };
    tick();
    return () => cancelAnimationFrame(raf);
  }, [t, next, playing, frameMs, baseMinutes]);

  if (t === undefined || !sun) return null;
  const local = new Date(t + OFFSET_MS); // read with getUTC* = PKT wall clock
  const minutesToday = minutesOfDay(t);
  const daytime = minutesToday >= sun.rise && minutesToday < sun.set;
  const hour = local.getUTCHours();
  const isAm = hour < 12;
  const dayN = Math.floor((t - startT) / 86_400_000) + 1;
  const daysTotal = Math.max(1, Math.ceil((endT - startT) / 86_400_000));
  const progress = endT > startT ? Math.min(1, Math.max(0, (t - startT) / (endT - startT))) : 0;
  const hh12 = hour % 12 === 0 ? 12 : hour % 12;
  const mm = two(local.getUTCMinutes());
  const riseDeg = dialDeg(sun.rise);
  const setDeg = dialDeg(sun.set);
  const fmt = (minutes: number) => `${Math.floor(minutes / 60) % 12 || 12}:${two(Math.round(minutes % 60))} ${minutes < 720 ? "am" : "pm"}`;
  const label = `Model time ${hh12}:${mm} ${isAm ? "AM" : "PM"} PKT, ${daytime ? "daylight" : "night"}, ${WEEKDAYS[local.getUTCDay()]} ${local.getUTCDate()} ${MONTHS[local.getUTCMonth()]} ${local.getUTCFullYear()}`;

  return (
    <figure className={`model-clock ${daytime ? "is-day" : "is-night"} ${playing ? "is-playing" : ""}`} aria-label={label}>
      <svg viewBox="-12 -12 224 224" role="img" aria-hidden="true">
        <defs>
          <radialGradient id="mc-night-sky" cx="50%" cy="20%" r="85%">
            <stop offset="0%" stopColor="#1c2f6b" />
            <stop offset="55%" stopColor="#0b1638" />
            <stop offset="100%" stopColor="#040917" />
          </radialGradient>
          <radialGradient id="mc-day-sky" cx="50%" cy="100%" r="95%">
            <stop offset="0%" stopColor="#fff3c4" />
            <stop offset="28%" stopColor="#ffd27a" />
            <stop offset="62%" stopColor="#d9963a" />
            <stop offset="100%" stopColor="#6e4a1c" />
          </radialGradient>
          <radialGradient id="mc-sun-glow" cx="50%" cy="50%" r="50%">
            <stop offset="0%" stopColor="#fffbe6" />
            <stop offset="45%" stopColor="#ffd27a" />
            <stop offset="100%" stopColor="#ffb347" stopOpacity="0" />
          </radialGradient>
          <filter id="mc-bloom" filterUnits="userSpaceOnUse" x="-20" y="-20" width="240" height="240">
            <feGaussianBlur in="SourceGraphic" stdDeviation="1.3" result="tight" />
            <feGaussianBlur in="SourceGraphic" stdDeviation="4" result="wide" />
            <feMerge><feMergeNode in="wide" /><feMergeNode in="tight" /><feMergeNode in="SourceGraphic" /></feMerge>
          </filter>
          <clipPath id="mc-dial"><circle cx={C} cy={C} r={84} /></clipPath>
        </defs>

        {/* Outer glow ring that takes the colour of the moment: gold by day, blue by night. */}
        <circle cx={C} cy={C} r={97} className="mc-aura" />

        {/* Sky: night everywhere, then the real daylight sector painted over it. */}
        <g clipPath="url(#mc-dial)">
          <circle cx={C} cy={C} r={84} fill="url(#mc-night-sky)" />
          {STARS.map((s, i) => <circle key={i} cx={s.x} cy={s.y} r={s.s} className="mc-star" style={{ animationDelay: `${s.d}s` }} />)}
          <path d={sector(riseDeg, setDeg, 90)} fill="url(#mc-day-sky)" className="mc-daylight" />
          {/* Horizon through sunrise and sunset. */}
          <line x1={polar(riseDeg, 84)[0]} y1={polar(riseDeg, 84)[1]} x2={polar(setDeg, 84)[0]} y2={polar(setDeg, 84)[1]} className="mc-horizon" />
          {/* Midday sun glow at the bottom, moon at the top, as on the reference dial. */}
          <circle cx={C} cy={C + 80} r={26} fill="url(#mc-sun-glow)" className="mc-noon-glow" />
          <circle cx={C} cy={C - 60} r={7} className="mc-moon-disc" />
          <circle cx={C + 2.6} cy={C - 61.5} r={6.2} className="mc-moon-shadow" />
        </g>
        <circle cx={C} cy={C} r={84} className="mc-rim" />

        {/* 24 hour ticks; the outer ring names every 3 hours in am/pm, the inner ring in 24 h. */}
        {Array.from({ length: 96 }, (_, i) => {
          const hourTick = i % 4 === 0;
          const major = i % 12 === 0;
          const [x1, y1] = polar(i * 3.75, major ? 74 : hourTick ? 77.5 : 80.5);
          const [x2, y2] = polar(i * 3.75, 83.5);
          return <line key={i} x1={x1} y1={y1} x2={x2} y2={y2} className={major ? "mc-tick major" : hourTick ? "mc-tick hour" : "mc-tick"} />;
        })}
        {Array.from({ length: 8 }, (_, i) => {
          const h = i * 3;
          const [x, y] = polar(h * 15, 95);
          const [ix, iy] = polar(h * 15, 66);
          return (
            <g key={h}>
              <text x={x} y={y} className={`mc-hour-label ${h === 0 || h === 12 ? "key" : ""}`} textAnchor="middle" dominantBaseline="central">{h === 0 ? "midnight" : h === 12 ? "midday" : ampm(h)}</text>
              <text x={ix} y={iy} className="mc-hour24" textAnchor="middle" dominantBaseline="central">{two(h)}</text>
            </g>
          );
        })}

        {/* Satellite pictures taken this day. */}
        {blips.map((b) => (
          <g key={b.time} className={`mc-blip ${b.sharp ? "sharp" : "daily"}`}>
            <title>{b.label}</title>
            <circle cx={b.x} cy={b.y} r={5.5} className="mc-blip-halo" />
            <circle cx={b.x} cy={b.y} r={b.sharp ? 2.8 : 2.1} className="mc-blip-dot" />
          </g>
        ))}

        {/* The hand carries a sun by day and a moon by night. */}
        <g ref={handRef} className="mc-rotor">
          <line x1={C} y1={C + 14} x2={C} y2={C - 60} className="mc-hand-shadow" />
          <line x1={C} y1={C + 14} x2={C} y2={C - 60} className="mc-hand" filter="url(#mc-bloom)" />
          <g transform={`translate(${C} ${C - 70})`} filter="url(#mc-bloom)">
            {daytime ? (
              <g className="mc-hand-sun">
                {Array.from({ length: 8 }, (_, i) => <line key={i} x1={0} y1={-9.5} x2={0} y2={-12.5} transform={`rotate(${i * 45})`} />)}
                <circle r={7} />
              </g>
            ) : (
              <g className="mc-hand-moon">
                <circle r={7} />
                <circle r={6} cx={2.8} cy={-1.6} className="mc-hand-moon-cut" />
              </g>
            )}
          </g>
        </g>
        <circle cx={C} cy={C} r={13} className="mc-hub" />
        <text x={C} y={C - 2.5} className="mc-hub-ampm" textAnchor="middle" dominantBaseline="central">{isAm ? "AM" : "PM"}</text>
        <text x={C} y={C + 6} className="mc-hub-date" textAnchor="middle" dominantBaseline="central">{two(local.getUTCDate())} {MONTHS[local.getUTCMonth()]}</text>
      </svg>

      <figcaption>
        <div className="mc-readout">
          <strong>{hh12}<span className={playing ? "mc-colon blink" : "mc-colon"}>:</span>{mm}</strong>
          <span className="mc-ampm">{isAm ? "AM" : "PM"}</span>
          <span className={`mc-badge ${daytime ? "day" : "night"}`}>{daytime ? "☀ DAY" : "☾ NIGHT"}</span>
        </div>
        <div className="mc-sub">
          <span>{WEEKDAYS[local.getUTCDay()]} {local.getUTCDate()} {MONTHS[local.getUTCMonth()]} {local.getUTCFullYear()} · PKT</span>
          <span>DAY {dayN}/{daysTotal}</span>
        </div>
        <div className="mc-sub">
          <span>Sunrise {fmt(sun.rise)}</span>
          <span>Sunset {fmt(sun.set)}</span>
        </div>
        <div className="mc-progress" aria-hidden="true"><i style={{ width: `${progress * 100}%` }} /></div>
        {blips.length > 0 && <div className="mc-legend">satellite <i className="sharp" /> sharp <i className="daily" /> daily</div>}
      </figcaption>
    </figure>
  );
}
