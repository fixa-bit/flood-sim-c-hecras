import { expect, test } from "@playwright/test";

/**
 * A stand-in for the FloodSim app at its default URL. It speaks the same
 * postMessage protocol (ready / configure / status / finished) and records
 * the commands it receives.
 */
const STUB = `<!doctype html><meta charset="utf-8"><body>stub floodsim<script>
const parentOrigin = new URLSearchParams(location.search).get("parentOrigin");
window.received = [];
const send = (msg) => parent.postMessage({ source: "FloodSim", ...msg }, parentOrigin);
const sources = { terrain: { kind: "remote", label: "AWS Terrarium elevation tiles" },
  infrastructure: { kind: "synthetic", label: "Synthetic buildings/roads" } };
const status = (s, extra = {}) => ({ status: s, stage: s, percent: 100, presetId: null, sources,
  bounds: null, gridSize: 256, durationSeconds: 7200,
  inflows: [{ label: "Auto Channel Inflow", baseDischarge: 1, peakDischarge: 3964 }], frames: 0, ...extra });
addEventListener("message", (event) => {
  if (event.origin !== parentOrigin) return;
  window.received.push(event.data);
  if (event.data.type === "getStatus") send({ type: "status", payload: status("ready") });
  if (event.data.type === "configure") {
    send({ type: "configured", payload: status("ready") });
    if (event.data.run) {
      send({ type: "status", payload: status("simulating") });
      send({ type: "progress", payload: { status: "simulating", percent: 40, stage: "Simulating flood wave" } });
      send({ type: "finished", stats: { maxDepth: 4.25, meanDepth: 0.8, floodedAreaKm2: 12.34,
        totalWaterVolumeM3: 1e6, massConservationErrorPct: 0.02, affectedBuildingsCount: 321, affectedRoadsKm: 5.5 },
        payload: { sources, eventStats: { maxDepth: 6.5, meanDepth: 1, floodedAreaKm2: 20.5,
          totalWaterVolumeM3: 2e6, massConservationErrorPct: 0.02, affectedBuildingsCount: 400, affectedRoadsKm: 7 },
          summaryJson: "{}", geoJson: '{"type":"FeatureCollection","features":[]}' } });
      send({ type: "status", payload: status("finished", { frames: 24 }) });
    }
  }
});
send({ type: "ready", payload: { version: "2.0.0" } });
</script>`;

test("FloodSim 3D tab builds and runs a browser simulation from the selected station", async ({
  page,
}) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.route("http://127.0.0.1:5173/**", (route) =>
    route.fulfill({ contentType: "text/html", body: STUB }),
  );
  await page.goto("/");
  await page.getByRole("button", { name: "FloodSim 3D", exact: true }).click();

  const mode = page.getByRole("region", { name: "FloodSim 3D simulation" });
  await expect(mode).toBeVisible();
  await expect(mode.getByRole("status")).toHaveText("FloodSim connected");
  const src = await mode.locator("iframe").getAttribute("src");
  expect(src).toContain("parentOrigin=http%3A%2F%2F127.0.0.1%3A5174");
  expect(src).toContain("preset=nowshera_kabul");

  // Nowshera's FFD "High" class, 1.4 lakh cusecs, sets the peak in m³/s.
  await mode.getByRole("button", { name: /^High/ }).click();
  await expect(mode.getByLabel("Peak discharge (m³/s)")).toHaveValue("3964");
  await mode
    .getByLabel("Simulation area")
    .selectOption({ label: "Selected outlet · Nowshera (Kabul)" });
  await mode.getByLabel(/Box size around/).selectOption("6");
  await mode.getByLabel("Duration (h)").fill("3");
  await mode.getByLabel("Rainfall (mm/h)").fill("20");
  await mode
    .getByRole("button", { name: "Build & run simulation", exact: true })
    .click();

  const result = mode.getByLabel("FloodSim result");
  await expect(result.getByRole("row", { name: /Flooded area/ })).toHaveText(
    "Flooded area20.50 km²12.34 km²",
  );
  // Generated placeholder buildings are flagged, not presented as exposure.
  await expect(
    result.getByRole("row", { name: /Buildings \(synthetic\)/ }),
  ).toContainText("321");
  await expect(
    mode.getByRole("list", { name: "FloodSim data sources" }),
  ).toContainText("Synthetic buildings/roads");
  await expect(mode.getByRole("button", { name: "▶ Play" })).toBeEnabled();

  const frame = page.frame({ url: /127\.0\.0\.1:5173/ })!;
  const configure = await frame.evaluate(() =>
    (window as unknown as { received: { type: string }[] }).received.find(
      (m) => m.type === "configure",
    ),
  );
  expect(configure).toMatchObject({
    type: "configure",
    peakDischarge: 3964,
    hydrographPreset: "rising_falling",
    gridSize: 256,
    run: true,
    config: {
      duration: 10800,
      manningsN: 0.035,
      rainfall: { intensityMmPerHour: 20, durationSeconds: 10800 },
    },
  });
  const { bounds } = configure as unknown as {
    bounds: { west: number; east: number; south: number; north: number };
  };
  expect(bounds.north - bounds.south).toBeCloseTo(6 / 110.574, 3);
  expect(bounds.west).toBeLessThan(71.98);
  expect(bounds.east).toBeGreaterThan(71.98);

  // The run survives a visit to another tab.
  await page.getByRole("button", { name: "Scenario lab", exact: true }).click();
  await expect(mode).toBeHidden();
  await page.getByRole("button", { name: "FloodSim 3D", exact: true }).click();
  await expect(result).toContainText("12.34 km²");
  expect(errors).toEqual([]);
});

test("FloodSim 3D tab explains how to start FloodSim when it is not running", async ({
  page,
}) => {
  test.setTimeout(40_000);
  await page.route("http://127.0.0.1:5173/**", (route) => route.abort());
  await page.goto("/");
  await page.getByRole("button", { name: "FloodSim 3D", exact: true }).click();
  const mode = page.getByRole("region", { name: "FloodSim 3D simulation" });
  await expect(mode.getByRole("status")).toHaveText(
    "FloodSim is not reachable",
    { timeout: 20_000 },
  );
  await expect(mode).toContainText("npm run dev -- --host 127.0.0.1 --port 5173");
  await expect(
    mode.getByRole("button", { name: "Build & run simulation", exact: true }),
  ).toBeDisabled();
});
