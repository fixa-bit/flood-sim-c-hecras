import { expect, test } from "@playwright/test";
import { openCaseRunner } from "./panels";

// Tarbela and Marala have prepared LISFLOOD-FP cases only. Picking the station
// lists only its cases, starts from its runnable case, and a HEC-RAS choice
// falls back to LISFLOOD-FP instead of blocking the run.
test("a screening station lists only its cases and runs LISFLOOD-FP when HEC-RAS is not prepared", async ({
  page,
}) => {
  const cases = await (await page.request.get("/api/prepared-cases")).json();
  const marala = cases.find(
    (item: { scenario: { outlet: { station_id: string } } }) =>
      item.scenario.outlet.station_id === "marala",
  );
  test.skip(!marala, "Build the Marala screening case first.");
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto("/");
  await page.getByRole("button", { name: /^Marala Chenab/ }).click();
  const runner = await openCaseRunner(page);
  const base = runner.getByRole("combobox", { name: "Base scenario case" });
  await expect(base).toHaveValue(`prepared:${marala.scenario.id}`);
  // Only Marala's cases: no Nowshera, Tarbela or other stations' entries.
  const labels = await base.locator("option").allTextContents();
  expect(labels.some((label) => /Nowshera|Tarbela|Warsak/.test(label))).toBe(
    false,
  );
  expect(labels).toContain(marala.label);
  await expect(runner.locator(".case-ready").first()).toContainText(
    "Marala barrage screening (daily inflow) · LISFLOOD-FP",
  );
  await expect(runner.locator(".case-site-hint")).toHaveCount(0);

  const engine = runner.getByRole("combobox", { name: "Engine for this run" });
  await engine.selectOption("HEC-RAS 2D");
  await expect(runner.locator(".case-engine-hint")).toHaveText(
    "Marala has no prepared HEC-RAS 2D model, so this run uses LISFLOOD-FP.",
  );
  const submitted = page.waitForResponse(
    (response) =>
      response.url().endsWith("/api/jobs") &&
      response.request().method() === "POST",
  );
  await runner
    .getByRole("button", { name: "Prepare & run case", exact: true })
    .click();
  const response = await submitted;
  expect(response.request().postDataJSON().hydraulics.engine).toBe(
    "LISFLOOD-FP",
  );
  await expect(runner.locator(".case-outcome")).toContainText(
    "Computed output loaded",
    { timeout: 30000 },
  );

  // Station examples are planning setups: pointing back to the runnable case.
  await base.selectOption({ label: "Example · Marala 2022" });
  await expect(engine).toHaveValue("");
  await expect(runner.locator(".case-site-hint")).toContainText(marala.label);
  expect(errors).toEqual([]);
});
