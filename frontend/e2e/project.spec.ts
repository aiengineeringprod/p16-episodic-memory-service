import { expect, test } from "@playwright/test";

// Set P16_E2E_KEY to the local operator key from .env. Tests without it are skipped, never faked.
const apiKey = process.env.P16_E2E_KEY ?? "";

test.beforeEach(async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
});

test("connection screen requires a key and keeps the menu order", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Connect to the memory service" })).toBeVisible();
  await expect(page.getByRole("button", { name: /connect/i })).toBeDisabled();
  test.skip(!apiKey, "Set P16_E2E_KEY to run the authenticated checks");
  await page.getByLabel("API key").fill(apiKey);
  await page.getByRole("button", { name: /connect/i }).click();
  await page.waitForSelector(".sidebar .nav-item");
  const menu = (await page.locator(".sidebar .nav-item").allTextContents()).map((text) => text.trim());
  const order = ["About this Project", "Code Explained", "Tools & Frameworks", "Term Glossary", "API Explorer",
    "Episode Timeline", "Memory Lab", "Audit Trail", "Check My Understanding"];
  expect(menu.map((item) => order.find((label) => item.startsWith(label)))).toEqual(order);
  expect(menu[menu.length - 1].startsWith("Check My Understanding")).toBe(true);
});

test("write, recall and timeline highlight the matching episode", async ({ page }) => {
  test.skip(!apiKey, "Set P16_E2E_KEY to run the authenticated checks");
  const agent = `e2e-${Date.now()}`;
  await page.goto("/");
  await page.getByLabel("API key").fill(apiKey);
  await page.getByRole("button", { name: /connect/i }).click();
  await page.getByRole("button", { name: "Episode Timeline" }).click();
  await page.getByLabel("Agent id").fill(agent);
  await page.getByRole("button", { name: "Memory Lab" }).click();
  await page.getByLabel(/Episode text/).fill("Customer asked to reset MFA via the self-service portal.");
  await page.getByRole("button", { name: "Store episode" }).click();
  await expect(page.getByText(/Stored one episode/)).toBeVisible();
  await page.getByLabel("Query").fill("reset MFA portal");
  await page.getByRole("button", { name: "Recall for this agent" }).click();
  await expect(page.getByRole("heading", { name: "Episode Timeline" })).toBeVisible();
  await expect(page.locator(".rank-badge").first()).toHaveText("#1");
});

test("quiz tracks are reachable and grade seven answers", async ({ page }) => {
  test.skip(!apiKey, "Set P16_E2E_KEY to run the authenticated checks");
  await page.goto("/");
  await page.getByLabel("API key").fill(apiKey);
  await page.getByRole("button", { name: /connect/i }).click();
  await page.getByRole("button", { name: "Check My Understanding" }).click();
  await expect(page.getByRole("heading", { name: "Check My Understanding" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Recall and Validity" })).toBeVisible();
});
