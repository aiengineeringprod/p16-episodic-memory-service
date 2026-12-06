// Captures the running UI into docs/screenshots. Run with: node scripts/screenshots.mjs
// Requires the stack on P16_BASE_URL (default http://127.0.0.1:5216) and P16_E2E_KEY (local operator key).
import { mkdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "@playwright/test";

const frontend = join(dirname(fileURLToPath(import.meta.url)), "..");
const out = process.env.P16_SCREENSHOT_DIR || join(frontend, "..", "docs", "screenshots");
const base = process.env.P16_BASE_URL || "http://127.0.0.1:5216";
const apiKey = process.env.P16_API_KEY || process.env.P16_E2E_KEY || "";
if (!apiKey) throw new Error("Set P16_API_KEY to the local operator key");
mkdirSync(out, { recursive: true });

const browser = await chromium.launch();
try {
const context = await browser.newContext({ viewport: { width: 1440, height: 1100 }, reducedMotion: "reduce" });
const page = await context.newPage();
const shots = [];
const shot = async (name, full = true) => {
  await page.screenshot({ path: join(out, `${name}.png`), fullPage: full });
  shots.push(name);
};
const go = async (label) => page.locator(".sidebar .nav-item", { hasText: label }).first().click();

// Seed one agent's history through the API so the timeline has real content.
const seedAgent = "triage-agent";
const headers = { "X-API-Key": apiKey, "Content-Type": "application/json" };
const seeds = [
  ["Customer asked to reset MFA. Agent suggested the self-service portal.", "2026-12-03T09:00:00Z"],
  ["Refund of 40 EUR approved for a duplicate invoice.", "2026-12-03T09:20:00Z"],
  ["Customer confirmed the MFA reset worked after the portal update.", "2026-12-03T09:45:00Z"],
];
for (const [index, [content, validFrom]] of seeds.entries()) {
  const response = await context.request.post(`${base}/api/v1/episodes`, {
    headers: { ...headers, "Idempotency-Key": `shot-seed-${index}` },
    data: {
      tenant_id: "learning-lab", caller_id: "local-engineer", purpose: "screenshot-seed", agent_id: seedAgent,
      session_id: "session-1", content, source: "agent", source_ref: `ticket-1042#step-${index + 1}`,
      valid_from: validFrom, retention_days: 30, metadata: { channel: "lab" },
    },
  });
  if (![200, 201].includes(response.status())) throw new Error(`Episode seed failed: HTTP ${response.status()}`);
}
const recalled = await context.request.post(`${base}/api/v1/recall`, {
  headers,
  data: { tenant_id: "learning-lab", caller_id: "local-engineer", purpose: "screenshot-seed", agent_id: seedAgent,
    session_id: "session-1", query: "reset MFA self-service portal", top_k: 3 },
});
if (!recalled.ok()) throw new Error(`Recall seed failed: HTTP ${recalled.status()}`);

await page.goto(base);
await shot("login", false);
await page.getByLabel("API key").fill(apiKey);
await page.getByRole("button", { name: /connect/i }).click();
await page.waitForSelector(".sidebar");
await shot("knowledge-base");

await go("Code Explained");
await page.waitForSelector(".source-code code");
await shot("code-explained");

await go("Tools & Frameworks");
await shot("tools-frameworks");

await go("Term Glossary");
await shot("glossary");

await go("API Explorer");
await page.waitForSelector(".api-row");
await shot("api-explorer");

await go("Memory Lab");
await page.getByRole("button", { name: "Recall for this agent" }).click();
await page.waitForSelector(".rank-badge");
await shot("timeline-recall");

await go("Memory Lab");
await page.getByLabel(/Fault injection/).selectOption("embedding_unavailable");
await page.getByRole("button", { name: "Store episode" }).click();
await page.waitForSelector(".receipt .error-line");
await shot("memory-lab-failure-receipt");
await page.getByLabel(/Fault injection/).selectOption("none");
await page.getByRole("button", { name: "Store episode" }).click();
await page.getByText(/Stored one episode/).waitFor();
await page.getByRole("button", { name: "Recall for this agent" }).click();
await page.waitForSelector(".rank-badge");
await shot("memory-lab");

await go("Audit Trail");
await page.waitForSelector(".history-table tbody tr");
await shot("audit-trail");

await go("Check My Understanding");
await shot("understanding");

const mobile = await browser.newContext({ viewport: { width: 390, height: 844 }, reducedMotion: "reduce", isMobile: true, hasTouch: true });
const phone = await mobile.newPage();
await phone.goto(base);
await phone.getByLabel("API key").fill(apiKey);
await phone.getByRole("button", { name: /connect/i }).click();
await phone.waitForSelector(".sidebar");
await phone.locator(".sidebar .nav-item", { hasText: "Episode Timeline" }).first().click();
await phone.waitForSelector(".tl-item");
await phone.screenshot({ path: join(out, "mobile-timeline.png"), fullPage: true });
shots.push("mobile-timeline");
const overflow = await phone.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
await mobile.close();
if (overflow > 1) throw new Error(`Mobile horizontal overflow: ${overflow}px`);
console.log(JSON.stringify({ screenshots: shots.length, names: shots, horizontalOverflowPx: overflow }));
} finally {
  await browser.close();
}
