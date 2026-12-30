import assert from "node:assert/strict";
import { chromium } from "playwright-core";
import { fileURLToPath } from "node:url";
const browser = await chromium.launch({
  executablePath: process.env.CHROME_PATH || "/usr/bin/chromium",
  headless: true,
  args: [
    "--no-sandbox",
    "--disable-dev-shm-usage",
    "--disable-gpu",
    "--no-zygote",
    "--single-process",
  ],
});
const page = await browser.newPage({
  viewport: { width: 1512, height: 1000 },
  deviceScaleFactor: 1,
});
const errors = [];
page.on("pageerror", (error) => errors.push(error.message));
try {
  await page.goto(process.env.BASE_URL || "http://127.0.0.1:3000/symbolic", {
    waitUntil: "networkidle",
    timeout: 60000,
  });
  const nativeResponse = page.waitForResponse(
    (res) =>
      res.url().endsWith("/api/symbolic/benchmark") &&
      res.request().method() === "POST",
    { timeout: 60000 },
  );
  await page
    .getByRole("button", { name: "Run benchmark", exact: true })
    .click();
  const nativeReport = await (await nativeResponse).json();
  assert(nativeReport.rows["100000"].max_absolute_error < 1e-10);
  await page
    .getByRole("heading", { name: "02 · Lowered native expression" })
    .waitFor();
  const response = page.waitForResponse(
    (res) =>
      res.url().endsWith("/api/symbolic/selective-benchmark") &&
      res.request().method() === "POST",
    { timeout: 60000 },
  );
  await page.getByRole("button", { name: "Run selective benchmark" }).click();
  const res = await response;
  assert.equal(res.status(), 200);
  const report = await res.json();
  assert.equal(report.results.length, 5);
  assert(report.results.every((r) => r.max_absolute_error < 1e-10));
  await page.getByLabel("One percent fallback benchmark").waitFor();
  const panel = page
    .getByRole("heading", { name: "Selective fallback experiment" })
    .locator("../..");
  await panel.evaluate((el) => el.scrollIntoView({ block: "start" }));
  await page.evaluate(() => document.fonts.ready);
  await page.screenshot({
    path: fileURLToPath(
      new URL("../../docs/screenshots/selective-fallback.png", import.meta.url),
    ),
  });
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.screenshot({
    path: fileURLToPath(
      new URL(
        "../../docs/screenshots/selective-fallback-full.png",
        import.meta.url,
      ),
    ),
    fullPage: true,
  });
  assert.deepEqual(errors, []);
  console.log(JSON.stringify(report.results));
  console.log(
    "Verified actual rendered browser output and captured screenshots.",
  );
} finally {
  await browser.close();
}
