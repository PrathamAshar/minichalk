// Run with both MiniChalk services active and CHROME_PATH pointing to Chromium.
import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";

const browser = await chromium.launch({
  executablePath: process.env.CHROME_PATH || "/usr/bin/chromium",
  headless: true,
  args: ["--no-sandbox"],
});
const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
const errors = [];
page.on("pageerror", (error) => errors.push(error.message));
try {
  await page.goto(process.env.BASE_URL || "http://localhost:3000");
  await page.getByRole("link", { name: "Symbolic execution" }).click();
  await page
    .getByRole("heading", { name: "Symbolic execution", exact: true })
    .waitFor();
  await page.getByText("No benchmark has been run yet.").waitFor();
  const response = page.waitForResponse(
    (res) =>
      res.url().endsWith("/api/symbolic/benchmark") &&
      res.request().method() === "POST",
  );
  await page.getByRole("button", { name: "Run benchmark" }).click();
  const report = await (await response).json();
  assert(report.rows["100000"].max_absolute_error < 1e-10);
  await page
    .getByRole("heading", { name: "02 · Lowered native expression" })
    .waitFor();
  assert.equal(await page.locator("tbody tr").count(), 3);
  await page.screenshot({
    path: fileURLToPath(
      new URL("../../docs/screenshots/symbolic-execution.png", import.meta.url),
    ),
    fullPage: true,
  });
  await page.setViewportSize({ width: 390, height: 844 });
  assert(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  );
  assert.deepEqual(errors, []);
  console.log("Symbolic execution browser smoke test passed.");
} finally {
  await browser.close();
}
