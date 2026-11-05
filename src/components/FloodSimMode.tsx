import { useCallback, useEffect, useRef, useState } from "react";
import type { Station } from "../data/stations";
import { download } from "../lib/api";
import {
  boxAround,
  FLOODSIM_PRESETS,
  FLOODSIM_URL,
  floodSimFrameUrl,
  isFloodSimMessage,
  isProvisional,
  lakhCusecToM3s,
  originOf,
} from "../lib/floodsim";
import type {
  ConfigureRequest,
  DataSources,
  FloodSimCommand,
  FloodSimStats,
  FloodSimStatus,
  HydrographShape,
} from "../lib/floodsim";

const READY_TIMEOUT_MS = 15_000;
const AREA_SIZES_KM = [4, 6, 10, 15, 20];
const SHAPES: [HydrographShape, string][] = [
  ["rising_falling", "Rising & falling flood wave"],
  ["flash_flood", "Flash flood (sharp front)"],
  ["constant", "Constant discharge"],
];
const CLASSES = [
  ["low", "Low"],
  ["medium", "Medium"],
  ["high", "High"],
  ["veryHigh", "Very high"],
  ["exceptional", "Exceptional"],
] as const;

type Connection = "connecting" | "ready" | "unreachable";
type Area = "outlet" | (typeof FLOODSIM_PRESETS)[number]["id"];

function presetFor(stationId: string) {
  return (
    FLOODSIM_PRESETS.find((p) => p.stationId === stationId)?.id ??
    FLOODSIM_PRESETS[0].id
  );
}

const fmt = (v: number, digits = 0) =>
  v.toLocaleString("en-US", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });

/**
 * "FloodSim 3D" mode: the separate FloodSim browser simulator, embedded and
 * driven from this portal's station, location and FFD discharge classes.
 */
export function FloodSimMode({
  station,
  outlet,
  hidden,
}: {
  station?: Station;
  outlet: { lat: number; lon: number };
  hidden?: boolean;
}) {
  const frameRef = useRef<HTMLIFrameElement>(null);
  const requestSeq = useRef(0);
  const target = originOf(FLOODSIM_URL, window.location.href);
  const [reloads, setReloads] = useState(0);
  // Fixed at first render so later station changes do not reload the frame.
  const [frameUrl] = useState(() =>
    floodSimFrameUrl(
      FLOODSIM_URL,
      presetFor(station?.id ?? ""),
      window.location.origin,
    ),
  );
  const [connection, setConnection] = useState<Connection>("connecting");

  const [area, setArea] = useState<Area>(() =>
    station && FLOODSIM_PRESETS.some((p) => p.stationId === station.id)
      ? presetFor(station.id)
      : "outlet",
  );
  const [sizeKm, setSizeKm] = useState(10);
  const [peak, setPeak] = useState(() =>
    String(
      Math.round(station ? lakhCusecToM3s(station.limits.medium) : 1500),
    ),
  );
  const [shape, setShape] = useState<HydrographShape>("rising_falling");
  const [hours, setHours] = useState("2");
  const [rain, setRain] = useState("0");
  const [manning, setManning] = useState("0.035");
  const [grid, setGrid] = useState<256 | 512>(256);

  const [status, setStatus] = useState<FloodSimStatus>();
  const [progress, setProgress] = useState<{ percent: number; stage: string }>();
  const [stats, setStats] = useState<{
    final?: FloodSimStats;
    event?: FloodSimStats;
    sources?: DataSources | null;
  }>();
  const [files, setFiles] = useState<{ summary?: string; geoJson?: string }>(
    {},
  );
  const [error, setError] = useState("");

  const post = useCallback(
    (message: FloodSimCommand) => {
      frameRef.current?.contentWindow?.postMessage(message, target);
    },
    [target],
  );

  useEffect(() => {
    function onMessage(event: MessageEvent) {
      if (event.origin !== target) return;
      if (event.source !== frameRef.current?.contentWindow) return;
      if (!isFloodSimMessage(event.data)) return;
      const msg = event.data;
      switch (msg.type) {
        case "ready":
          setConnection("ready");
          post({ type: "getStatus" });
          break;
        case "status":
        case "configured":
          setStatus(msg.payload as FloodSimStatus);
          break;
        case "progress":
          setProgress(msg.payload as { percent: number; stage: string });
          break;
        case "finished":
          setStats({
            final: msg.stats,
            event: msg.payload?.eventStats as FloodSimStats | undefined,
            sources: msg.payload?.sources as DataSources | null | undefined,
          });
          setFiles({
            summary: msg.payload?.summaryJson as string | undefined,
            geoJson: msg.payload?.geoJson as string | undefined,
          });
          break;
        case "error":
          setError(msg.error ?? "FloodSim reported an error.");
          break;
      }
    }
    window.addEventListener("message", onMessage);
    return () => window.removeEventListener("message", onMessage);
  }, [post, target]);

  useEffect(() => {
    if (connection !== "connecting") return;
    const timer = window.setTimeout(
      () => setConnection("unreachable"),
      READY_TIMEOUT_MS,
    );
    return () => window.clearTimeout(timer);
  }, [connection, reloads]);

  const peakValue = Number(peak);
  const hoursValue = Number(hours);
  const rainValue = Number(rain);
  const manningValue = Number(manning);
  const problems = [
    !(peakValue >= 0) && "Peak discharge must be zero or more.",
    !(hoursValue > 0 && hoursValue <= 48) &&
      "Duration must be between 0 and 48 hours.",
    !(rainValue >= 0) && "Rainfall must be zero or more.",
    !(manningValue >= 0.01 && manningValue <= 0.2) &&
      "Manning's n must be between 0.01 and 0.2.",
  ].filter(Boolean) as string[];
  const busy =
    status?.status === "loading_terrain" || status?.status === "simulating";

  function configure(run: boolean) {
    const duration = Math.round(hoursValue * 3600);
    const request: ConfigureRequest = {
      type: "configure",
      requestId: `portal-${++requestSeq.current}`,
      gridSize: grid,
      peakDischarge: peakValue,
      hydrographPreset: shape,
      config: {
        duration,
        manningsN: manningValue,
        rainfall: { intensityMmPerHour: rainValue, durationSeconds: duration },
      },
      run,
      ...(area === "outlet"
        ? { bounds: boxAround(outlet.lat, outlet.lon, sizeKm) }
        : { presetId: area }),
    };
    setError("");
    setStats(undefined);
    setFiles({});
    setProgress(undefined);
    post(request);
  }

  function reconnect() {
    setConnection("connecting");
    setStatus(undefined);
    setReloads((n) => n + 1);
  }

  const assetSource = (stats?.sources ?? status?.sources)?.infrastructure;
  const syntheticAssets = !!assetSource && isProvisional(assetSource);

  const outletLabel = station
    ? `${station.name} (${station.riverName})`
    : "Custom outlet";

  return (
    <section
      className="floodsim-mode"
      aria-label="FloodSim 3D simulation"
      hidden={hidden}
    >
      <aside className="floodsim-rail" aria-label="FloodSim run settings">
        <div className="panel-label">
          FLOODSIM 3D <span>BROWSER SOLVER</span>
        </div>
        <h2>Quick 3D flood simulation</h2>
        <p className="muted">
          Builds a run in the embedded FloodSim app from this portal&apos;s
          station and FFD discharge classes. Terrain and buildings are fetched
          from public tiles; the solver runs in your browser.
        </p>

        <div className={`floodsim-connection ${connection}`} role="status">
          <i />
          {connection === "ready"
            ? "FloodSim connected"
            : connection === "connecting"
              ? "Connecting to FloodSim…"
              : "FloodSim is not reachable"}
        </div>
        {connection === "unreachable" && (
          <div className="floodsim-help">
            <p>
              Start the FloodSim app, then reconnect. In PowerShell, from the
              FloodSim folder:
            </p>
            <code>npm run dev -- --host 127.0.0.1 --port 5173</code>
            <p>
              <code>scripts/dev.ps1</code> starts it automatically when the
              folder is found. Expected at <code>{FLOODSIM_URL}</code> (set{" "}
              <code>VITE_FLOODSIM_URL</code> to change).
            </p>
            <button className="secondary-button" onClick={reconnect}>
              Reconnect
            </button>
          </div>
        )}

        <fieldset className="floodsim-group">
          <legend>Area</legend>
          <label>
            Simulation area
            <select
              value={area}
              onChange={(e) => setArea(e.target.value as Area)}
            >
              <option value="outlet">Selected outlet · {outletLabel}</option>
              {FLOODSIM_PRESETS.map((p) => (
                <option key={p.id} value={p.id}>
                  FloodSim preset · {p.label}
                </option>
              ))}
            </select>
          </label>
          {area === "outlet" ? (
            <>
              <label>
                Box size around {outlet.lat.toFixed(4)}° N,{" "}
                {outlet.lon.toFixed(4)}° E
                <select
                  value={sizeKm}
                  onChange={(e) => setSizeKm(Number(e.target.value))}
                >
                  {AREA_SIZES_KM.map((km) => (
                    <option key={km} value={km}>
                      {km} × {km} km
                    </option>
                  ))}
                </select>
              </label>
              <small className="field-help">
                Station coordinates are not snapped to the channel. FloodSim
                places the inflow on the largest detected river entering the
                box.
              </small>
            </>
          ) : (
            <small className="field-help">
              Uses FloodSim&apos;s prepared box and inflow point for this
              preset.
            </small>
          )}
        </fieldset>

        <fieldset className="floodsim-group">
          <legend>Inflow</legend>
          <label>
            Peak discharge (m³/s)
            <input
              type="number"
              min={0}
              step={50}
              value={peak}
              onChange={(e) => setPeak(e.target.value)}
            />
          </label>
          {station && (
            <div className="floodsim-classes" aria-label="FFD flood classes">
              {CLASSES.map(([key, label]) => {
                const lakh = station.limits[key];
                if (lakh == null) return null;
                const m3s = Math.round(lakhCusecToM3s(lakh));
                return (
                  <button
                    key={key}
                    type="button"
                    className={Number(peak) === m3s ? "active" : ""}
                    onClick={() => setPeak(String(m3s))}
                    title={`${station.name} FFD ${label}: ${lakh} lakh cusecs`}
                  >
                    {label}
                    <small>{fmt(m3s)}</small>
                  </button>
                );
              })}
            </div>
          )}
          <label>
            Hydrograph shape
            <select
              value={shape}
              onChange={(e) => setShape(e.target.value as HydrographShape)}
            >
              {SHAPES.map(([id, label]) => (
                <option key={id} value={id}>
                  {label}
                </option>
              ))}
            </select>
          </label>
        </fieldset>

        <fieldset className="floodsim-group">
          <legend>Event</legend>
          <div className="field-row">
            <label>
              Duration (h)
              <input
                type="number"
                min={0.25}
                max={48}
                step={0.25}
                value={hours}
                onChange={(e) => setHours(e.target.value)}
              />
            </label>
            <label>
              Rainfall (mm/h)
              <input
                type="number"
                min={0}
                step={5}
                value={rain}
                onChange={(e) => setRain(e.target.value)}
              />
            </label>
          </div>
          <div className="field-row">
            <label>
              Manning&apos;s n
              <input
                type="number"
                min={0.01}
                max={0.2}
                step={0.005}
                value={manning}
                onChange={(e) => setManning(e.target.value)}
              />
            </label>
            <label>
              Grid
              <select
                value={grid}
                onChange={(e) => setGrid(Number(e.target.value) as 256 | 512)}
              >
                <option value={256}>256 × 256</option>
                <option value={512}>512 × 512 (slower)</option>
              </select>
            </label>
          </div>
        </fieldset>

        {problems.length > 0 && (
          <ul className="floodsim-problems">
            {problems.map((p) => (
              <li key={p}>{p}</li>
            ))}
          </ul>
        )}
        <button
          className="primary-button"
          disabled={connection !== "ready" || problems.length > 0}
          onClick={() => configure(true)}
        >
          Build &amp; run simulation <span aria-hidden="true">›</span>
        </button>
        <div className="action-row">
          <button
            className="secondary-button"
            disabled={connection !== "ready" || problems.length > 0}
            onClick={() => configure(false)}
          >
            Load area only
          </button>
          <button
            className="secondary-button"
            disabled={connection !== "ready" || status?.status !== "ready"}
            onClick={() => post({ type: "run" })}
          >
            Run as shown
          </button>
        </div>
        <div className="action-row floodsim-playback">
          <button
            className="secondary-button"
            disabled={connection !== "ready" || !status?.frames}
            onClick={() => post({ type: "play" })}
          >
            ▶ Play
          </button>
          <button
            className="secondary-button"
            disabled={connection !== "ready" || !status?.frames}
            onClick={() => post({ type: "pause" })}
          >
            ❚❚ Pause
          </button>
          <button
            className="secondary-button"
            disabled={connection !== "ready" || busy}
            onClick={() => post({ type: "reset" })}
          >
            Reset
          </button>
        </div>

        {(status || progress) && (
          <div className="floodsim-progress" aria-live="polite">
            <div>
              <strong>{status?.status.replace(/_/g, " ") ?? "working"}</strong>
              <span>{progress?.stage ?? status?.stage}</span>
            </div>
            {busy && progress && (
              <progress max={100} value={progress.percent} />
            )}
            {status?.inflows.length ? (
              <small className="field-help">
                Inflow peak{" "}
                {fmt(
                  status.inflows.reduce((a, i) => a + i.peakDischarge, 0),
                )}{" "}
                m³/s at {status.inflows.length} point
                {status.inflows.length > 1 ? "s" : ""} ·{" "}
                {fmt(status.durationSeconds / 3600, 2)} h · grid{" "}
                {status.gridSize}
              </small>
            ) : null}
          </div>
        )}
        {status?.sources && (
          <ul className="floodsim-sources" aria-label="FloodSim data sources">
            {(
              [
                ["Terrain", status.sources.terrain],
                ["Buildings & roads", status.sources.infrastructure],
              ] as const
            ).map(([name, source]) => (
              <li
                key={name}
                className={isProvisional(source) ? "provisional" : ""}
                title={source.details}
              >
                <b>{name}</b> {source.label}
              </li>
            ))}
          </ul>
        )}
        {error && (
          <p className="floodsim-error" role="alert">
            {error}
          </p>
        )}

        {stats && (stats.final || stats.event) && (
          <div className="floodsim-results" aria-label="FloodSim result">
            <table>
              <thead>
                <tr>
                  <th scope="col">Result</th>
                  {stats.event && <th scope="col">Whole event</th>}
                  {stats.final && <th scope="col">Final frame</th>}
                </tr>
              </thead>
              <tbody>
                {(
                  [
                    ["Flooded area", (v) => `${fmt(v.floodedAreaKm2, 2)} km²`],
                    ["Max depth", (v) => `${fmt(v.maxDepth, 2)} m`],
                    [
                      syntheticAssets ? "Buildings (synthetic)" : "Buildings affected",
                      (v) => fmt(v.affectedBuildingsCount),
                    ],
                    [
                      syntheticAssets ? "Roads (synthetic)" : "Roads affected",
                      (v) => `${fmt(v.affectedRoadsKm, 1)} km`,
                    ],
                    ["Mass balance error", (v) => `${fmt(v.massConservationErrorPct, 2)} %`],
                  ] as [string, (v: FloodSimStats) => string][]
                ).map(([label, value]) => (
                  <tr key={label}>
                    <th scope="row">{label}</th>
                    {stats.event && <td>{value(stats.event)}</td>}
                    {stats.final && <td>{value(stats.final)}</td>}
                  </tr>
                ))}
              </tbody>
            </table>
            {syntheticAssets && (
              <small className="field-help">
                FloodSim could not load real building and road data for this
                area and used generated placeholders. Their counts are not an
                exposure estimate.
              </small>
            )}
            <div className="action-row">
              <button
                className="secondary-button"
                disabled={!files.geoJson}
                onClick={() =>
                  download(
                    "floodsim-extent.geojson",
                    files.geoJson,
                    "application/geo+json",
                  )
                }
              >
                ↓ Extent GeoJSON
              </button>
              <button
                className="secondary-button"
                disabled={!files.summary}
                onClick={() =>
                  download("floodsim-summary.json", files.summary)
                }
              >
                ↓ Summary JSON
              </button>
            </div>
          </div>
        )}

        <p className="floodsim-caveat">
          Screening only: FloodSim uses a coarse public DEM, a detected (not
          surveyed) channel and simple preset hydrographs. Its runs are not
          registered model results, are not calibrated or validated, and are
          not flood warnings.
        </p>
      </aside>

      <div className="floodsim-frame">
        <iframe
          key={reloads}
          ref={frameRef}
          src={frameUrl}
          title="FloodSim 3D simulator"
          allow="fullscreen"
          onLoad={() => post({ type: "getStatus" })}
        />
      </div>
    </section>
  );
}
