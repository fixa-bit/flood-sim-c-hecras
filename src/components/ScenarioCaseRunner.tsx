import { useRef, useState } from "react";
import type { Scenario } from "../data/scenarios";
import { PILOT_ID } from "../data/network";
import { STATION_BY_ID } from "../data/stations";

export type ScenarioCase = { key: string; label: string; scenario: Scenario };
export type CaseOutcome = {
  state: "loaded" | "blocked" | "submitted" | "error";
  text: string;
  issues?: string[];
};

export function ScenarioCaseRunner({
  cases,
  connected,
  busy,
  outcome,
  onChange,
  onApply,
  onCancel,
}: {
  cases: ScenarioCase[];
  connected: boolean;
  busy: string;
  outcome?: CaseOutcome;
  onChange: () => void;
  onApply: (
    base: Scenario,
    values: string,
    run: boolean,
    engine?: Scenario["hydraulics"]["engine"],
  ) => Promise<void>;
  /** Present while a load/prepare request can still be aborted. */
  onCancel?: () => void;
}) {
  const [choice, setSelected] = useState<string | null>(null);
  const [values, setValues] = useState("");
  const [fileName, setFileName] = useState("");
  const [fileError, setFileError] = useState("");
  const [reading, setReading] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [engine, setEngine] = useState<Scenario["hydraulics"]["engine"] | "">(
    "",
  );
  const fileInput = useRef<HTMLInputElement>(null);
  const stationOf = (s: Scenario) => s.outlet.station_id ?? "";
  // `cases` holds only the station being edited: its examples, prepared cases
  // and saved drafts (filtered in App).
  const current = cases.find((item) => item.key === "current")?.scenario;
  const station = current ? stationOf(current) : "";
  const preparedCases = cases.filter((item) =>
    item.key.startsWith("prepared:"),
  );
  const prepared = preparedCases.find(
    (item) => item.scenario.hydraulics.engine === "LISFLOOD-FP",
  );
  const preparedRas = preparedCases.find(
    (item) => item.scenario.hydraulics.engine === "HEC-RAS 2D",
  );
  // A station without a prepared model (Kohala, a custom outlet, Warsak until
  // its release record) has no scenario case: only supplied JSON values apply.
  const noCase = !preparedCases.length;
  const isPrepared = (s: Scenario) =>
    preparedCases.some(
      (item) => JSON.stringify(item.scenario) === JSON.stringify(s),
    );
  const pilotQuickCase = prepared && stationOf(prepared.scenario) === PILOT_ID;
  // Until a case is chosen, a station with a runnable case (Tarbela, Marala)
  // starts from it, so Prepare & run works straight away. The pilot keeps its
  // current draft. Choosing another station clears the choice and the engine
  // override (React's adjust-state-on-change pattern).
  const [selectedStation, setSelectedStation] = useState(station);
  if (selectedStation !== station) {
    setSelectedStation(station);
    setSelected(null);
    setEngine("");
  }
  const selected =
    choice ?? (prepared && !pilotQuickCase ? prepared.key : "current");
  const base = (
    (noCase ? undefined : cases.find((item) => item.key === selected)) ??
    cases[0]
  ).scenario;
  const disabled =
    !connected || !!busy || reading || !!fileError || (noCase && !values);
  // LISFLOOD-FP is the default engine. Where the chosen engine has no prepared
  // model at this station (HEC-RAS at Tarbela and Marala), the run falls back
  // to LISFLOOD-FP instead of being refused.
  const chosenEngine = engine || base.hydraulics.engine;
  const stationEngines = new Set(
    preparedCases.map((item) => item.scenario.hydraulics.engine),
  );
  const fallback =
    chosenEngine !== "LISFLOOD-FP" &&
    !stationEngines.has(chosenEngine) &&
    stationEngines.has("LISFLOOD-FP");
  const runEngine = fallback ? "LISFLOOD-FP" : engine || undefined;
  const stationName = STATION_BY_ID[station]?.name ?? "this outlet";
  const noCaseText =
    station === "warsak"
      ? "No runnable scenario case for Warsak yet. Its below-dam model is prepared and waits for a continuous dam-release record."
      : `No scenario case for ${stationName}. No hydraulic model is prepared here; runnable cases exist for Nowshera, Tarbela and Marala.`;
  // A station example (e.g. "Example · Marala 2022") is not the prepared case,
  // so running it is refused for want of a matching model binding.
  const unpreparedSiteBase =
    !pilotQuickCase && !values && !isPrepared(base) && prepared;

  async function readFile(file: File) {
    setReading(true);
    setFileError("");
    setValues("");
    setFileName("");
    onChange();
    try {
      if (file.size > 1024 * 1024)
        throw new Error("Scenario JSON must be smaller than 1 MB.");
      setValues(await file.text());
      setFileName(file.name);
      setExpanded(true);
    } catch (error) {
      setFileError(
        error instanceof Error
          ? error.message
          : "Could not read the scenario file.",
      );
    } finally {
      setReading(false);
    }
  }

  return (
    <section className="scenario-case-runner" aria-label="Run a scenario case">
      <div className="section-title">
        <h2>Run a scenario case</h2>
        <span>APPLY VALUES TOGETHER</span>
      </div>
      <p className="case-description">
        Choose a case, or supply its values as JSON. Prepare &amp; run applies
        the values, prepares the domain and checks the model before starting
        compute.
      </p>
      {noCase && (
        <p className="case-none" role="status">
          {noCaseText}
        </p>
      )}
      {prepared && (
        <div className="case-ready">
          <button
            className="secondary-button"
            disabled={!connected || !!busy || reading}
            onClick={() => {
              setSelected(prepared.key);
              setValues("");
              setFileName("");
              setFileError("");
              setEngine("");
              void onApply(prepared.scenario, "", false);
            }}
          >
            Load runnable public case
          </button>
          <span>
            {pilotQuickCase
              ? "LISFLOOD-FP · 100 m grid · warmed river · estimated bed depths"
              : `${prepared.label.replace(/^Runnable · /, "")} · LISFLOOD-FP · 100 m grid`}
          </span>
        </div>
      )}
      {preparedRas && (
        <div className="case-ready">
          <button
            className="secondary-button"
            disabled={!connected || !!busy || reading}
            onClick={() => {
              setSelected(preparedRas.key);
              setEngine("");
              setValues("");
              setFileName("");
              setFileError("");
              void onApply(preparedRas.scenario, "", false);
            }}
          >
            Load runnable HEC-RAS case
          </button>
          <span>HEC-RAS 2D · full SWE · 200 m mesh · HEC-HMS inflow</span>
        </div>
      )}
      <div className="case-source-row">
        <label>
          Base scenario case
          <select
            value={noCase ? "current" : selected}
            disabled={!!busy || reading || noCase}
            onChange={(event) => {
              setSelected(event.target.value);
              // A new case runs on its own engine unless one is chosen again.
              setEngine("");
              setFileError("");
              onChange();
            }}
          >
            {noCase ? (
              <option value="current">No scenario case for {stationName}</option>
            ) : (
              cases.map((item) => (
                <option key={item.key} value={item.key}>
                  {item.label}
                </option>
              ))
            )}
          </select>
        </label>
        <button
          className="secondary-button"
          disabled={!!busy || reading}
          onClick={() => fileInput.current?.click()}
        >
          {reading ? "Reading file…" : "Choose JSON file"}
        </button>
        <input
          ref={fileInput}
          aria-label="Scenario case JSON file"
          type="file"
          accept=".json,application/json"
          hidden
          onChange={(event) => {
            const file = event.target.files?.[0];
            if (file) void readFile(file);
            event.target.value = "";
          }}
        />
      </div>
      <label>
        Engine for this run
        <select
          value={engine}
          disabled={!!busy || reading || (noCase && !values)}
          onChange={(event) => {
            const choice = event.target.value as typeof engine;
            setEngine(choice);
            // Only canonical public cases have a known prepared counterpart.
            // Custom drafts keep their inputs and need their own binding.
            const canonical = isPrepared(base);
            const matching = preparedCases.find(
              (item) =>
                item.scenario.hydraulics.engine === choice &&
                stationOf(item.scenario) === stationOf(base),
            );
            if (canonical && matching && base.hydraulics.engine !== choice)
              setSelected(matching.key);
            onChange();
          }}
        >
          <option value="">Use engine from case or JSON</option>
          <option value="LISFLOOD-FP">LISFLOOD-FP — local inertial</option>
          <option value="HEC-RAS 2D">HEC-RAS 2D — full SWE</option>
        </select>
      </label>
      <p className="case-help">
        An explicit engine choice overrides the case and JSON engine. Each
        engine needs its own prepared model; LISFLOOD-FP is the default, and a
        run uses it wherever the chosen engine is not prepared at the station.
        Public cases select the matching prepared case when switching engines.
        Custom drafts keep their inputs
        and require a matching model binding in Hydraulic model.
      </p>
      <details
        open={expanded}
        onToggle={(event) => setExpanded(event.currentTarget.open)}
      >
        <summary>Paste or adjust case values</summary>
        <label>
          Case values (JSON)
          <textarea
            rows={6}
            spellCheck={false}
            value={values}
            disabled={!!busy || reading}
            placeholder={
              '{\n  "name": "Rainfall sensitivity",\n  "forcing": { "rainfall_multiplier": 1.5 }\n}'
            }
            onChange={(event) => {
              setValues(event.target.value);
              setFileName("");
              setFileError("");
              onChange();
            }}
          />
        </label>
        <p className="case-help">
          Paste a full exported scenario, or only the nested fields to change in
          the selected base case. Leave blank to use the base unchanged. Lists
          replace the base list. Use null for the DEM hash to select registered
          terrain; explicit hashes are preserved.
        </p>
        {values && (
          <button
            className="small-button"
            disabled={!!busy || reading}
            onClick={() => {
              setValues("");
              setFileName("");
              setFileError("");
              onChange();
            }}
          >
            Clear case values
          </button>
        )}
      </details>
      {fallback && (
        <p className="case-help case-engine-hint" role="note">
          {stationName} has no prepared {chosenEngine} model, so this run uses
          LISFLOOD-FP.
        </p>
      )}
      {unpreparedSiteBase && (
        <p className="case-help case-site-hint">
          This base case has no prepared model of its own. To run this station,
          choose “{unpreparedSiteBase.label}” above, or use Load runnable public
          case.
        </p>
      )}
      {fileName && <p className="case-file-name">File ready: {fileName}</p>}
      <div className="case-actions">
        <button
          className="secondary-button"
          disabled={disabled}
          onClick={() => void onApply(base, values, false, runEngine)}
        >
          {busy === "Case load" ? "Loading case…" : "Load case values"}
        </button>
        <button
          className="primary-button"
          disabled={disabled}
          onClick={() => void onApply(base, values, true, runEngine)}
        >
          {busy === "Case run" ? "Preparing case…" : "Prepare & run case"}
        </button>
        {onCancel && (
          <button className="secondary-button" onClick={onCancel}>
            Cancel
          </button>
        )}
      </div>
      <p className="case-help">
        Hydraulic runs support the Nowshera pilot and the Tarbela and Marala
        screening cases, which are forced by WAPDA daily values. The Warsak
        below-dam case is prepared and waits for a continuous dam-release
        record. Complete inflows
        and a prepared model matching these values are required. Play becomes
        available when timestamped flood results are published.
      </p>
      {fileError && (
        <p className="case-outcome error" role="alert">
          {fileError}
        </p>
      )}
      {outcome && (
        <div
          className={`case-outcome ${outcome.state}`}
          role={outcome.state === "error" ? "alert" : "status"}
        >
          <strong>{outcome.text}</strong>
          {!!outcome.issues?.length && (
            <ul>
              {outcome.issues.map((issue, index) => (
                <li key={index}>{issue}</li>
              ))}
            </ul>
          )}
        </div>
      )}
    </section>
  );
}
