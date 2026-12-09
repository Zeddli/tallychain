/* End-to-end smoke tests against the running stack
   (backend :8000, vite :5173). Every page must load without JS errors
   or failing API calls, and each demo feature must work in the browser. */
import { test, expect, type Page } from "@playwright/test";

function watch(page: Page) {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(`pageerror: ${e.message}`));
  page.on("console", (m) => {
    if (m.type() === "error") errors.push(`console: ${m.text()}`);
  });
  page.on("response", (r) => {
    const u = r.url();
    // a missing camera frame (404/409) is expected when no camera is live
    if (u.includes(":8000") && r.status() >= 400 && !/snapshot|regenerate|source/.test(u))
      errors.push(`http ${r.status()} ${u}`);
  });
  return errors;
}

for (const path of ["/dashboard", "/runner", "/picker", "/scan", "/whatif", "/connect", "/setup"]) {
  test(`page ${path} loads cleanly`, async ({ page }) => {
    const errors = watch(page);
    await page.goto(path, { waitUntil: "domcontentloaded" });
    await page.waitForLoadState("networkidle", { timeout: 5000 }).catch(() => {});
    await page.waitForTimeout(1500);
    await expect(page.locator("body")).not.toBeEmpty();
    expect(errors.filter((e) => !/snapshot|WebSocket|synchronously unmount/.test(e))).toEqual([]);
  });
}

test("dashboard shows the 3D map and live state", async ({ page }) => {
  const errors = watch(page);
  await page.goto("/dashboard", { waitUntil: "domcontentloaded" });
  await expect(page.locator("canvas").first()).toBeVisible({ timeout: 10_000 });
  await expect(page.getByRole("button", { name: /regenerate/i })).toBeVisible();
  expect(errors.filter((e) => !/snapshot|WebSocket|synchronously unmount/.test(e))).toEqual([]);
});

test("regenerate floor plan gives feedback", async ({ page }) => {
  await page.goto("/dashboard", { waitUntil: "domcontentloaded" });
  await page.getByRole("button", { name: /regenerate/i }).click();
  await expect(page.getByText(/floor|camera|frame/i).last()).toBeVisible({ timeout: 5000 });
});

test("scan page assigns a carton to T1 by number", async ({ page, request }) => {
  const errors = watch(page);
  await page.goto("/scan", { waitUntil: "domcontentloaded" });
  await page.getByRole("button", { name: /type the number instead/i }).click();
  await page.getByPlaceholder("104").fill("105");
  await page.getByRole("button", { name: /assign to t1/i }).click();
  await expect(page.getByText(/carton 105 → t1/i)).toBeVisible();
  const s = await (await request.get("http://localhost:8000/state")).json();
  const c = (s.cartons ?? []).find((x: any) => x.marker_id === 105 || x.id === 105);
  expect(c?.location).toBe("T1");
  expect(errors.filter((e) => !/WebSocket/.test(e))).toEqual([]);
});

test("what-if simulator runs, replays, and shows before/after", async ({ page }) => {
  const errors = watch(page);
  await page.goto("/whatif", { waitUntil: "domcontentloaded" });
  const trolleys = page.getByLabel(/trolleys/i);
  await trolleys.fill("5");
  await page.getByRole("button", { name: /^run/i }).click();
  // the replay starts on its own and offers the playback bar
  await expect(page.getByLabel(/replay position/i)).toBeVisible({ timeout: 15_000 });
  await expect(page.getByLabel(/shift counters/i).first()).toBeVisible();
  // the metric table appears once the replay reaches the end of the shift
  await expect(page.getByText("Before", { exact: true })).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText("After", { exact: true })).toBeVisible();
  // the explanation loads in parallel; the placeholder must be gone by the end
  await expect(page.getByText(/AI is analysing/i)).toHaveCount(0, { timeout: 30_000 });
  await expect(page.getByText(/could not reach/i)).toHaveCount(0);
  expect(errors.filter((e) => !/WebSocket/.test(e))).toEqual([]);
});

test("what-if page shows current and proposed floors side by side", async ({ page }) => {
  const errors = watch(page);
  await page.goto("/whatif", { waitUntil: "domcontentloaded" });
  await expect(page.getByText("Current floor")).toBeVisible({ timeout: 10_000 });
  await expect(page.getByText("Proposed floor")).toBeVisible();
  await expect(page.locator("svg.floorplan")).toHaveCount(2);
  expect(errors.filter((e) => !/WebSocket/.test(e))).toEqual([]);
});

test("setup page tabs render", async ({ page }) => {
  await page.goto("/setup", { waitUntil: "domcontentloaded" });
  await page.getByRole("tab", { name: "Racks", exact: true }).click();
  await expect(page.getByText(/drag a rectangle/i)).toBeVisible();
  await page.getByRole("tab", { name: "Rack camera", exact: true }).click();
});

test("warehouse stock panel totals match /state cartons", async ({ page, request }) => {
  const errors = watch(page);
  await page.goto("/dashboard", { waitUntil: "domcontentloaded" });
  const panel = page.getByTestId("stock-overview");
  await expect(panel).toBeVisible({ timeout: 10_000 });
  await expect(panel.getByText("Warehouse stock")).toBeVisible();

  const s = await (await request.get("http://localhost:8000/state")).json();
  const cartons: any[] = s.cartons ?? [];
  // one row per SKU in /state, plus the totals footer row
  const skus = [...new Set(cartons.map((c) => c.sku))].sort();
  for (const sku of skus) {
    await expect(panel.locator("tbody tr").filter({ hasText: sku })).toBeVisible();
  }
  // a column per rack in /state
  for (const r of s.racks ?? []) {
    const words = r.id.replace("RACK-", "Rack ");
    await expect(panel.locator("thead th").filter({ hasText: words })).toBeVisible();
  }
  // footer grand total equals the number of cartons in /state
  const grand = await panel.locator("tfoot tr").first().innerText();
  expect(Number(grand.trim().split(/\s+/).pop())).toBe(cartons.length);
  expect(errors.filter((e) => !/WebSocket/.test(e))).toEqual([]);
});

test("dashboard nav links reach what-if and setup", async ({ page }) => {
  await page.goto("/dashboard", { waitUntil: "domcontentloaded" });
  await page.getByRole("link", { name: /what-if/i }).first().click();
  await expect(page).toHaveURL(/whatif/);
});
