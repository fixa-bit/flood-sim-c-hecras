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
/** Clockwise SVG arc between two angles (degrees, 0 = top). */
function arc(from: number, to: number, r: number) {
  const sweep = (((to - from) % 360) + 360) % 360 || 360;
  const [x1, y1] = polar(from, r);
  const [x2, y2] = polar(from + Math.min(sweep, 359.99), r);
  return `M ${x1.toFixed(2)} ${y1.toFixed(2)} A ${r} ${r} 0 ${sweep > 180 ? 1 : 0} 1 ${x2.toFixed(2)} ${y2.toFixed(2)}`;
}
/** Filled pie sector from the centre, clockwise between two angles. */
function sector(from: number, to: number, r: number) {
  const sweep = (((to - from) % 360) + 360) % 360;
  const [x1, y1] = polar(from, r);
  const [x2, y2] = polar(from + sweep, r);
  return `M ${C} ${C} L ${x1.toFixed(2)} ${y1.toFixed(2)} A ${r} ${r} 0 ${sweep > 180 ? 1 : 0} 1 ${x2.toFixed(2)} ${y2.toFixed(2)} Z`;
}
const two = (n: number) => String(n).padStart(2, "0");
/**
 * An orbiting arc drawn as a comet: a bright head and a glow that fades out behind it.
 * `clockwise` is the direction the arc travels, so the trail sits behind the head.
 */
function CometArc({ from, to, r, kind, clockwise }: { from: number; to: number; r: number; kind: string; clockwise: boolean }) {
  const segments = 14;
  const span = to - from;
  return (
    <g className={`mc-comet ${kind}`}>
      {Array.from({ length: segments }, (_, i) => {
        // i = 0 is the tail end, i = segments - 1 the head.
        const a = clockwise ? from + (span * i) / segments : to - (span * i) / segments;
        const b = clockwise ? from + (span * (i + 1)) / segments : to - (span * (i + 1)) / segments;
        const t = (i + 1) / segments;
        return <path key={i} d={clockwise ? arc(a, b + 0.4, r) : arc(b - 0.4, a, r)} className="mc-hud-arc" style={{ opacity: 0.08 + 0.92 * t ** 1.8 }} />;
      })}
      <circle cx={polar(clockwise ? to : from, r)[0]} cy={polar(clockwise ? to : from, r)[1]} r={1.2} className="mc-comet-head" />
    </g>
  );
}
/** 24 h dial: midnight at the top, 06 right, 12 bottom, 18 left. */
const dialDeg = (minutes: number) => (minutes / 1440) * 360;
const minutesOfDay = (ms: number) => (((ms + OFFSET_MS) / 60_000) % 1440 + 1440) % 1440;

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
  /** Real satellite pictures; those taken on the shown day appear as radar blips at their hour. */
  markers?: ClockMarker[];
};

const TRAIL = 34; // radar trail behind the hand: slices of 2 degrees

/**
 * Model time as a radar-style 24-hour HUD clock. A translucent gold/indigo tint marks real
 * daylight and night at the outlet; one glowing hand turns once a day, carrying a sun by day
 * and a moon by night, with a radar trail behind it. Rotating arcs circle the dial and pings
 * pulse out from the centre. Satellite pictures of the shown day are blips at their hour.
 */
export default function ModelClock({ time, nextTime, start, end, lat, lon, playing, frameMs, markers = [] }: Props) {
  const handRef = useRef<SVGGElement>(null);
  const blipRefs = useRef<(SVGGElement | null)[]>([]);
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
          const angle = dialDeg(minutesOfDay(m.at));
          const [x, y] = polar(angle, m.sharp ? 44 : 58);
          return { ...m, x, y, angle };
        }),
    [markers, dayStart],
  );
  const sun = useMemo(() => (t === undefined ? undefined : sunTimes(new Date(t), lat, lon)), [t, lat, lon]);

  // Hand: glides continuously while playing (one turn per day), eases when paused or scrubbed.
  // Blips flare as the hand's radar trail passes them.
  useEffect(() => {
    if (t === undefined) return;
    const apply = (ms: number, ease: string) => {
      const angle = ((ms + OFFSET_MS) / 60_000 - baseMinutes) * 0.25;
      const el = handRef.current;
      if (el) {
        el.style.transition = ease;
        el.style.transform = `rotate(${angle}deg)`;
      }
      blips.forEach((b, i) => {
        const blip = blipRefs.current[i];
        if (!blip) return;
        const behind = (((angle - b.angle) % 360) + 360) % 360;
        blip.style.opacity = Math.max(0.3, Math.exp(-behind / 60)).toFixed(3);
      });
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
  }, [t, next, playing, frameMs, baseMinutes, blips]);

  if (t === undefined || !sun) return null;
  const local = new Date(t + OFFSET_MS); // read with getUTC* = PKT wall clock
  const minutesToday = minutesOfDay(t);
  const daytime = minutesToday >= sun.rise && minutesToday < sun.set;
  const dayN = Math.floor((t - startT) / 86_400_000) + 1;
  const daysTotal = Math.max(1, Math.ceil((endT - startT) / 86_400_000));
  const progress = endT > startT ? Math.min(1, Math.max(0, (t - startT) / (endT - startT))) : 0;
  const sinceStart = Math.max(0, Math.round((t - startT) / 3600_000));
  const hh = two(local.getUTCHours());
  const mm = two(local.getUTCMinutes());
  const riseDeg = dialDeg(sun.rise);
  const setDeg = dialDeg(sun.set);
  const label = `Model time ${hh}:${mm} PKT, ${daytime ? "daylight" : "night"}, ${WEEKDAYS[local.getUTCDay()]} ${local.getUTCDate()} ${MONTHS[local.getUTCMonth()]} ${local.getUTCFullYear()}`;

  return (
    <figure className={`model-clock ${daytime ? "is-day" : "is-night"} ${playing ? "is-playing" : ""}`} aria-label={label}>
      <svg viewBox="-16 -16 232 232" role="img" aria-hidden="true">
        <defs>
          <radialGradient id="mc-plate" cx="50%" cy="50%" r="50%">
            <stop offset="0%" stopColor="#0e3a33" stopOpacity="0.55" />
            <stop offset="60%" stopColor="#04130f" stopOpacity="0.45" />
            <stop offset="100%" stopColor="#020807" stopOpacity="0.2" />
          </radialGradient>
          <radialGradient id="mc-core-grad" cx="50%" cy="50%" r="50%">
            <stop offset="0%" stopColor="#0f3d35" stopOpacity="0.9" />
            <stop offset="100%" stopColor="#02100c" stopOpacity="0.85" />
          </radialGradient>
          <radialGradient id="mc-sun-corona" cx="50%" cy="50%" r="50%">
            <stop offset="0%" stopColor="#fffbe8" stopOpacity="1" />
            <stop offset="35%" stopColor="#ffe08a" stopOpacity="0.85" />
            <stop offset="100%" stopColor="#ffab3d" stopOpacity="0" />
          </radialGradient>
          <radialGradient id="mc-moon-halo" cx="50%" cy="50%" r="50%">
            <stop offset="0%" stopColor="#e3e9ff" stopOpacity="0.7" />
            <stop offset="100%" stopColor="#7f95ff" stopOpacity="0" />
          </radialGradient>
          <filter id="mc-bloom" filterUnits="userSpaceOnUse" x="-20" y="-20" width="240" height="240">
            <feGaussianBlur in="SourceGraphic" stdDeviation="1.4" result="tight" />
            <feGaussianBlur in="SourceGraphic" stdDeviation="4.5" result="wide" />
            <feMerge><feMergeNode in="wide" /><feMergeNode in="tight" /><feMergeNode in="SourceGraphic" /></feMerge>
          </filter>
          <filter id="mc-haze" filterUnits="userSpaceOnUse" x="-20" y="-20" width="240" height="240">
            <feGaussianBlur stdDeviation="4.5" />
          </filter>
          <filter id="mc-glow-obj" x="-120%" y="-120%" width="340%" height="340%">
            <feGaussianBlur in="SourceGraphic" stdDeviation="2.4" result="b" />
            <feMerge><feMergeNode in="b" /><feMergeNode in="SourceGraphic" /></feMerge>
          </filter>
          <clipPath id="mc-dial"><circle cx={C} cy={C} r={90} /></clipPath>
        </defs>

        {/* Soft halo behind the whole instrument. */}
        <circle cx={C} cy={C} r={92} className="mc-halo" filter="url(#mc-haze)" />

        {/* Crosshair, extending past the dial with end ticks. */}
        <g className="mc-cross">
          <line x1={C} y1={-14} x2={C} y2={214} />
          <line x1={-14} y1={C} x2={214} y2={C} />
          <line x1={C - 5} y1={-11} x2={C + 5} y2={-11} />
          <line x1={C - 5} y1={211} x2={C + 5} y2={211} />
          <line x1={-11} y1={C - 5} x2={-11} y2={C + 5} />
          <line x1={211} y1={C - 5} x2={211} y2={C + 5} />
        </g>

        {/* Glowing arcs circling the dial (faster while playing). */}
        <g className="mc-spin" filter="url(#mc-bloom)">
          <circle cx={C} cy={C} r={112} className="mc-anchor" />
          <CometArc from={18} to={80} r={104} kind="thick" clockwise />
          <CometArc from={196} to={232} r={104} kind="thick" clockwise />
          <CometArc from={292} to={318} r={104} kind="" clockwise />
        </g>
        <g className="mc-spin reverse" filter="url(#mc-bloom)">
          <circle cx={C} cy={C} r={112} className="mc-anchor" />
          <CometArc from={110} to={165} r={109} kind="thin" clockwise={false} />
          <CometArc from={244} to={268} r={109} kind="thin" clockwise={false} />
          <circle cx={C} cy={C} r={99.5} className="mc-dash-ring" />
        </g>

        {/* Day/night 24 h arc on the rim. */}
        <path d={arc(setDeg, riseDeg, 94.5)} className="mc-night-arc" />
        <path d={arc(riseDeg, setDeg, 94.5)} className="mc-day-arc" />

        <circle cx={C} cy={C} r={90} fill="url(#mc-plate)" className="mc-plate" />
        {[90, 70, 50].map((r) => <circle key={r} cx={C} cy={C} r={r} className={r === 90 ? "mc-ring outer" : "mc-ring"} />)}
        {/* Radar pings moving out from the centre. */}
        <circle cx={C} cy={C} r={26} className="mc-ping" />
        <circle cx={C} cy={C} r={26} className="mc-ping late" />
        <circle cx={C} cy={C} r={26} className="mc-ping later" />
        <line x1={C} y1={12} x2={C} y2={188} className="mc-grid" />
        <line x1={12} y1={C} x2={188} y2={C} className="mc-grid" />

        {/* 24 hour scale: a tick every 15 minutes, hours longer, every 6 hours brightest. */}
        <g filter="url(#mc-bloom)">
          {Array.from({ length: 96 }, (_, i) => {
            const hourTick = i % 4 === 0;
            const major = i % 24 === 0;
            const [x1, y1] = polar(i * 3.75, major ? 79 : hourTick ? 82.5 : 85.5);
            const [x2, y2] = polar(i * 3.75, 88);
            return <line key={i} x1={x1} y1={y1} x2={x2} y2={y2} className={major ? "mc-tick major" : hourTick ? "mc-tick hour" : "mc-tick"} />;
          })}
        </g>
        {Array.from({ length: 8 }, (_, i) => {
          const h = i * 3;
          const [x, y] = polar(h * 15, 72);
          return <text key={h} x={x} y={y} className={h % 6 === 0 ? "mc-numeral" : "mc-numeral minor"} textAnchor="middle" dominantBaseline="central">{two(h)}</text>;
        })}

        {/* Satellite blips for this day; they flare as the hand passes. */}
        {blips.map((b, i) => (
          <g key={b.time} ref={(el) => { blipRefs.current[i] = el; }} className={`mc-blip ${b.sharp ? "sharp" : "daily"}`}>
            <title>{b.label}</title>
            <circle cx={b.x} cy={b.y} r={6} className="mc-blip-halo" />
            <circle cx={b.x} cy={b.y} r={b.sharp ? 3.1 : 2.3} className="mc-blip-dot" filter="url(#mc-bloom)" />
          </g>
        ))}

        {/* The 24 h hand: radar trail, glowing needle, and a sun (day) or moon (night) at its tip. */}
        <g ref={handRef} className="mc-rotor">
          <circle cx={C} cy={C} r={112} className="mc-anchor" />
          {Array.from({ length: TRAIL }, (_, i) => (
            <path key={i} d={sector(-(i + 1) * 2, -i * 2 + 0.3, 70)} className="mc-trail" style={{ opacity: 0.4 * (1 - i / TRAIL) ** 2.2 }} />
          ))}
          <line x1={C} y1={C} x2={C} y2={C - 62} className="mc-beam-glow" filter="url(#mc-haze)" />
          <line x1={C} y1={C + 12} x2={C} y2={C - 62} className="mc-needle" filter="url(#mc-bloom)" />
          <g transform={`translate(${C} ${C - 72})`}>
            {/* Sun and moon are both always drawn and cross-fade slowly at sunrise and sunset. */}
            <g className={`mc-celestial mc-hand-sun ${daytime ? "on" : ""}`} filter="url(#mc-glow-obj)">
                <circle r={15} fill="url(#mc-sun-corona)" className="mc-sun-corona" />
                <g className="mc-sun-rays">
                  {Array.from({ length: 10 }, (_, i) => <line key={i} x1={0} y1={-8.5} x2={0} y2={-12} transform={`rotate(${i * 36})`} />)}
                </g>
                <circle r={6} className="mc-sun-core" />
              </g>
            <g className={`mc-celestial mc-hand-moon ${daytime ? "" : "on"}`} filter="url(#mc-glow-obj)">
                <circle r={13} fill="url(#mc-moon-halo)" className="mc-moon-halo" />
                <circle r={6} className="mc-moon-disc" />
                <circle r={5.2} cx={2.5} cy={-1.5} className="mc-moon-cut" />
              </g>
          </g>
        </g>

        {/* Inner instrument: small scaled disc, counter-rotating. */}
        <circle cx={C} cy={C} r={22} fill="url(#mc-core-grad)" className="mc-core" />
        <g className="mc-spin slow reverse">
          <circle cx={C} cy={C} r={112} className="mc-anchor" />
          {Array.from({ length: 36 }, (_, i) => {
            const [x1, y1] = polar(i * 10, i % 3 === 0 ? 15.5 : 18);
            const [x2, y2] = polar(i * 10, 20.5);
            return <line key={i} x1={x1} y1={y1} x2={x2} y2={y2} className="mc-core-tick" />;
          })}
        </g>
        <text x={C} y={C - 5.5} className="mc-core-day" textAnchor="middle" dominantBaseline="central">{WEEKDAYS[local.getUTCDay()]}</text>
        <text x={C} y={C + 6.5} className="mc-core-date" textAnchor="middle" dominantBaseline="central">{two(local.getUTCDate())} {MONTHS[local.getUTCMonth()]}</text>
      </svg>

      <figcaption>
        <div className="mc-readout">
          <strong>{hh}<span className={playing ? "mc-colon blink" : "mc-colon"}>:</span>{mm}</strong>
          <span className="mc-zone">PKT</span>
        </div>
        <div className="mc-sub">
          <span>{local.getUTCFullYear()} · UTC {new Date(t).toISOString().slice(11, 16)}</span>
          <span className={daytime ? "mc-sun-label" : "mc-moon-label"}>{daytime ? "DAY" : "NIGHT"}</span>
        </div>
        <div className="mc-sub">
          <span>T+{Math.floor(sinceStart / 24)}d {two(sinceStart % 24)}h</span>
          <span>DAY {dayN}/{daysTotal}</span>
        </div>
        <div className="mc-progress" aria-hidden="true">
          {Array.from({ length: 16 }, (_, i) => <i key={i} className={i < Math.round(progress * 16) ? "on" : ""} />)}
        </div>
        {blips.length > 0 && <div className="mc-legend">satellite <i className="sharp" /> sharp <i className="daily" /> daily</div>}
      </figcaption>
    </figure>
  );
}
