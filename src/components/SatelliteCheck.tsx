import { useEffect, useRef } from "react";
import type { SatelliteReport, SatelliteScene } from "../lib/api";

export type SatelliteMapMode = "off" | "split" | "under";

/** The scene taken closest in time to `time` (reference pictures only when nothing else exists). */
export function nearestScene(scenes: SatelliteScene[], time: string | undefined, sharpOnly = false) {
  if (!time) return undefined;
  const t = Date.parse(time);
  const pool = scenes.filter((s) => !s.reference && (!sharpOnly || s.kind !== "daily"));
  let best: SatelliteScene | undefined;
  for (const scene of pool)
    if (!best || Math.abs(Date.parse(scene.time) - t) < Math.abs(Date.parse(best.time) - t)) best = scene;
  return best;
}

/** Sharp pictures (Sentinel/Landsat, 10-30 m) within this many hours win over the coarse daily MODIS picture. */
export const SHARP_WINDOW_H = 36;

/** The picture to show for a model time: a sharp one when close enough, else the closest of any kind. */
export function bestScene(scenes: SatelliteScene[], time: string | undefined, preferSharp: boolean) {
  const any = nearestScene(scenes, time);
  if (!preferSharp || !time) return any;
  const sharp = nearestScene(scenes, time, true);
  if (sharp && Math.abs(Date.parse(sharp.time) - Date.parse(time)) <= SHARP_WINDOW_H * 3600_000) return sharp;
  return any;
}

const pkt = (iso: string) =>
  new Date(Date.parse(iso) + 5 * 3600_000).toISOString().slice(0, 16).replace("T", " ") + " PKT";

function gapLabel(hours: number, approximate: boolean) {
  const abs = Math.abs(hours);
  if (abs <= 1) return approximate ? "Same time (about)" : "Same time";
  const whole = Math.floor(abs);
  const minutes = Math.round((abs - whole) * 60);
  const span = abs >= 48 ? `${(abs / 24).toFixed(1)} days` : `${whole} h${minutes ? ` ${minutes} min` : ""}`;
  return `Taken ${span} ${hours > 0 ? "after" : "before"} this model time`;
}

const KIND_NOTE: Record<SatelliteScene["kind"], string> = {
  optical: "Natural colour, as the eye would see it. Flood water is brown.",
  radar: "Radar sees through cloud. Open water looks dark; towns and hills look bright.",
  daily: "Daily NASA picture, coarse (each block ≈ 250 m). False colour: water is dark blue, crops green, land pink-brown.",
};

type Props = {
  report?: SatelliteReport;
  scene?: SatelliteScene;
  frameTime?: string;
  follow: boolean;
  onFollow: (follow: boolean) => void;
  preferSharp: boolean;
  onPreferSharp: (prefer: boolean) => void;
  onPick: (scene: SatelliteScene) => void;
  onSeek: (frameIndex: number) => void;
  mapMode: SatelliteMapMode;
  onMapMode: (mode: SatelliteMapMode) => void;
};

export default function SatelliteCheck({ report, scene, frameTime, follow, onFollow, preferSharp, onPreferSharp, onPick, onSeek, mapMode, onMapMode }: Props) {
  const strip = useRef<HTMLDivElement>(null);
  // Keep the current picture visible in the film strip as playback moves on.
  useEffect(() => {
    const el = strip.current?.querySelector<HTMLElement>(".sat-thumb.current");
    const box = strip.current;
    if (el && box) box.scrollTo({ left: el.offsetLeft - box.clientWidth / 2 + el.clientWidth / 2, behavior: "smooth" });
  }, [scene?.id]);
  if (!report) return <section className="satellite-check"><p className="footnote">Loading real satellite pictures…</p></section>;
  if (!report.available || !report.scenes.length) return null;
  const gap = scene && frameTime ? (Date.parse(scene.time) - Date.parse(frameTime)) / 3600_000 : 0;
  const sharp = nearestScene(report.scenes, frameTime, true);
  const sharpGap = sharp && frameTime ? (Date.parse(sharp.time) - Date.parse(frameTime)) / 3600_000 : 0;
  const reference = report.scenes.find((s) => s.reference);
  return (
    <section className="satellite-check" aria-label="Real satellite check">
      <div className="section-title">
        <h2>Real satellite view</h2>
        <span>SAME MOMENT, REAL IMAGE</span>
      </div>
      {scene && (
        <>
          <div className="sat-meta">
            <strong>{scene.sensor}</strong>
            <span>{pkt(scene.time)}{scene.approximate_time ? " (approx.)" : ""}</span>
            <span className={`sat-gap ${Math.abs(gap) <= 1 ? "same" : Math.abs(gap) <= 12 ? "near" : "far"}`}>
              {gapLabel(gap, scene.approximate_time)}
            </span>
          </div>
          <div className="sat-figures">
            <figure>
              <div className="sat-frame">
                <img src={scene.image.url} alt={`${scene.sensor} image, ${pkt(scene.time)}`} />
              </div>
              <figcaption>What the satellite saw</figcaption>
            </figure>
            <figure>
              <div className="sat-frame dim">
                <img src={scene.image.url} alt="" aria-hidden="true" />
                {scene.agreement && <img className="sat-layer" src={scene.agreement.url} alt="Model and satellite water compared" />}
              </div>
              <figcaption>
                {scene.agreement ? (
                  <span className="sat-key">
                    <i className="both" /> both <i className="sat" /> satellite only <i className="model" /> model only
                  </span>
                ) : scene.kind === "daily" ? (
                  "Coarse daily picture: compare by eye with the model map"
                ) : (
                  "No water map scored for this picture"
                )}
              </figcaption>
            </figure>
          </div>
          <p className="footnote">{KIND_NOTE[scene.kind]}</p>
          {scene.scores && (
            <p className="sat-score">
              Agreement score <strong>{scene.scores.csi?.toFixed(2)}</strong> (1 = perfect) · the model found{" "}
              <strong>{Math.round((scene.scores.pod ?? 0) * 100)}%</strong> of the water the satellite saw ·{" "}
              <strong>{Math.round((scene.scores.far ?? 0) * 100)}%</strong> of the model's water looked dry in the image
            </p>
          )}
          {scene.kind === "daily" && sharp && sharp.id !== scene.id && Math.abs(sharpGap) <= 72 && (
            <p className="sat-hint">
              Sharper image nearby: {sharp.sensor}, {pkt(sharp.time)} ({gapLabel(sharpGap, false).replace("Taken ", "")}).{" "}
              <button className="link-button" onClick={() => { onPick(sharp); onSeek(sharp.frame_index); }}>
                Show it and jump there
              </button>
            </p>
          )}
        </>
      )}
      <div className="sat-controls">
        <label className="sat-follow">
          <input type="checkbox" checked={follow} onChange={(e) => onFollow(e.target.checked)} /> Follow playback
        </label>
        <label className="sat-follow" title={`Show a sharp Sentinel/Landsat picture (10-30 m) when one was taken within ${SHARP_WINDOW_H} h; otherwise the coarse daily MODIS picture`}>
          <input type="checkbox" checked={preferSharp} onChange={(e) => onPreferSharp(e.target.checked)} /> Prefer sharp images (10–30 m)
        </label>
        <div className="sat-mapmode" role="group" aria-label="Satellite on the map">
          <span>On the map:</span>
          {(
            [
              ["off", "Model only"],
              ["split", "Side by side"],
              ["under", "Satellite under model"],
            ] as [SatelliteMapMode, string][]
          ).map(([id, label]) => (
            <button key={id} className={mapMode === id ? "active" : ""} aria-pressed={mapMode === id} onClick={() => onMapMode(id)}>
              {label}
            </button>
          ))}
        </div>
      </div>
      <div className="sat-strip" ref={strip} role="list" aria-label="All satellite pictures">
        {report.scenes.map((s) => (
          <button
            key={s.id}
            role="listitem"
            className={`sat-thumb ${s.kind} ${scene?.id === s.id ? "current" : ""}`}
            title={`${s.sensor} · ${pkt(s.time)}${s.reference ? " · before the flood, outside the model period" : ""}`}
            onClick={() => {
              onPick(s);
              if (s.inside_model_period) onSeek(s.frame_index);
            }}
          >
            <img src={s.image.url} alt="" loading="lazy" />
            <span>{s.time.slice(5, 10).replace("-", "/")}</span>
            <small>{s.kind === "daily" ? s.sensor.split(" ")[1] : s.sensor.split(" ")[0]}</small>
          </button>
        ))}
      </div>
      {reference && <p className="footnote">The first picture ({pkt(reference.time).slice(0, 10)}) shows the river before the flood, for comparison.</p>}
      <p className="footnote sat-credit">{report.attribution}</p>
    </section>
  );
}
