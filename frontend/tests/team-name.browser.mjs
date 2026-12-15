// Requires a fresh tests.leagues.review_app with REVIEW_APP_ORIGIN matching this origin.
import assert from "node:assert/strict";
import { randomUUID } from "node:crypto";
import { mkdir } from "node:fs/promises";
import { createRequire } from "node:module";
import path from "node:path";

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_MODULE_PATH || "playwright");
const origin = process.env.TEAM_NAME_REVIEW_ORIGIN || "http://127.0.0.1:3002";
const url = new URL(origin);
assert.ok(url.protocol === "http:" && ["localhost", "127.0.0.1"].includes(url.hostname));
assert.ok(!["", "3000"].includes(url.port), "Never run this test against the real review app");
const browser = await chromium.launch({
  executablePath: process.env.CHROME_PATH || "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
  headless: true,
});
const contexts = [];
const errors = [];
async function newPage() {
  const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
  contexts.push(context);
  const probe = await context.request.get(`${origin}/api/health`);
  assert.equal(probe.headers()["x-review-data"], "synthetic-in-memory",
    "Refusing to authenticate or mutate data outside the isolated fixture app");
  const page = await context.newPage();
  page.setDefaultTimeout(20000);
  page.on("pageerror", (error) => errors.push(error.message));
  return page;
}
async function signIn(page, name) {
  await page.goto(`${origin}/login?next=%2F`);
  await page.locator('a[href^="/api/auth/google/start"]').click();
  await page.getByRole("heading", { name: "Isolated review only — NOT Google" }).waitFor();
  await page.getByRole("button", { name, exact: true }).click();
  await page.waitForURL(`${origin}/`);
  await page.getByRole("heading", { level: 1 }).waitFor();
}
async function api(page, pathname, method = "GET", body, headers = {}) {
  return page.evaluate(async ({ pathname, method, body, headers }) => {
    const response = await fetch(pathname, { method, credentials: "same-origin", cache: "no-store",
      ...(body === undefined ? {} : { headers: { "Content-Type": "application/json", ...headers }, body: JSON.stringify(body) }) });
    return { status: response.status, data: response.status === 204 ? null : await response.json() };
  }, { pathname, method, body, headers });
}
async function capture(page, name) {
  if (!process.env.BROWSER_ARTIFACTS_DIR) return;
  await mkdir(process.env.BROWSER_ARTIFACTS_DIR, { recursive: true });
  await page.screenshot({ path: path.join(process.env.BROWSER_ARTIFACTS_DIR, `${name}.png`), fullPage: true });
}
async function saveName(page, value) {
  await page.getByLabel("שם הקבוצה", { exact: true }).fill(value);
  const response = page.waitForResponse((res) => res.url().endsWith("/api/me/team/name") && res.request().method() === "PUT");
  await page.getByRole("button", { name: "שמירת שם הקבוצה", exact: true }).click();
  assert.equal((await response).status(), 200);
  await page.getByRole("heading", { name: value.trim(), exact: true }).waitFor();
}

try {
  const first = await newPage();
  await first.context().addInitScript(({ origin, draft }) => {
    if (location.origin === origin && !sessionStorage.getItem("team-name-fixture-ready")) {
      sessionStorage.setItem("fl_guest_draft_v1", JSON.stringify(draft));
      sessionStorage.setItem("team-name-fixture-ready", "true");
    }
  }, { origin, draft: {
    starters: { GK: [1], DEF: [10, 11, 12, 13], MID: [20, 21, 22, 23], FWD: [30, 31] },
    bench: { GK: 2, DEF: 14, MID: 24, FWD: 32 }, captainId: 30, viceCaptainId: 20,
  } });
  await signIn(first, "New manager");
  const save = first.getByRole("button", { name: "שמירה", exact: true });
  const input = first.getByLabel("שם הקבוצה", { exact: true });
  await input.waitFor();
  for (const invalid of ["", "  ", "קבוצה ללא שם", "x".repeat(31)]) {
    await input.fill(invalid);
    assert.equal(await save.isDisabled(), true);
  }
  const chosen = "אלופות אירופה";
  await input.fill(`  ${chosen}  `);
  await first.waitForFunction(() => {
    const buttons = [...document.querySelectorAll("button")];
    return buttons.some((button) => button.textContent === "שמירה" && !button.disabled);
  });
  const saved = first.waitForResponse((res) => res.url().endsWith("/api/me/team") && res.request().method() === "PUT");
  await save.click();
  assert.equal((await saved).status(), 200);
  await first.getByRole("heading", { name: chosen, exact: true }).waitFor();
  const initial = await api(first, "/api/me/team");
  assert.equal(initial.data.team.name, chosen);
  await first.reload();
  await first.getByRole("heading", { name: chosen, exact: true }).waitFor();
  assert.equal(await first.getByLabel("שם הקבוצה", { exact: true }).count(), 0);
  assert.ok(await first.getByRole("link", { name: "הקבוצה שלי", exact: true }).count());
  assert.equal((await api(first, "/api/me/team/name", "PUT", { name: "Other" })).status, 409);
  assert.equal((await api(first, "/api/me/team", "PUT", {
    squad: initial.data.team.squad, expected_version: initial.data.team.version, name: "Other",
  })).status, 409);
  assert.deepEqual((await api(first, "/api/me/team")).data.team, initial.data.team);
  console.log("PASS first-save gating, persistence, immutable name, and unchanged navigation");

  const created = await api(first, "/api/leagues", "POST", {
    name: "Naming review league", description: "Synthetic only",
  }, { "Idempotency-Key": randomUUID() });
  assert.equal(created.status, 201);
  const league = created.data.league;
  const legacy = await newPage();
  await signIn(legacy, "Unnamed manager");
  await legacy.getByLabel("שם הקבוצה", { exact: true }).waitFor();
  assert.equal(await legacy.getByRole("heading", { level: 1 }).innerText(), "הקבוצה שלי");
  const old = await api(legacy, "/api/me/team");
  assert.equal(old.data.team.name, null);
  const locks = await api(legacy, "/api/me/locks");
  assert.equal((await api(legacy, "/api/leagues/join", "POST", { code: league.invite_code })).status, 200);
  const standingsUrl = `/api/leagues/${league.id}/standings`;
  const before = (await api(legacy, standingsUrl)).data;
  const round = before.available_rounds[0].round_id;
  const roundUrl = `/api/leagues/${league.id}/rounds/${round}/standings`;
  const previousRound = (await api(legacy, roundUrl)).data;
  for (const width of [320, 375, 768, 1440]) {
    await legacy.setViewportSize({ width, height: 1000 });
    const bounds = await legacy.getByLabel("שם הקבוצה", { exact: true }).boundingBox();
    assert.ok(bounds && bounds.x >= 0 && bounds.x + bounds.width <= width + 1);
    assert.equal(await legacy.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), true);
    assert.equal(await legacy.locator("html").getAttribute("dir"), "rtl");
    if (width === 320 || width === 1440) await capture(legacy, `team-name-${width}`);
  }
  console.log("PASS legacy naming layout at 320px, 375px, tablet and desktop in RTL");

  await legacy.getByLabel("שם הקבוצה", { exact: true }).fill("<b>Champions</b>");
  await legacy.route("**/api/me/team/name", (route) => route.fulfill({
    status: 503, contentType: "application/json",
    body: JSON.stringify({ detail: { message: "לא ניתן לשמור את שם הקבוצה. נסו שוב." } }),
  }));
  await legacy.getByRole("button", { name: "שמירת שם הקבוצה", exact: true }).click();
  await legacy.getByRole("alert").filter({ hasText: "לא ניתן לשמור את שם הקבוצה" }).waitFor();
  assert.equal(await legacy.getByLabel("שם הקבוצה", { exact: true }).inputValue(), "<b>Champions</b>");
  await legacy.unroute("**/api/me/team/name");
  await saveName(legacy, "<b>Champions</b>");
  assert.equal(await legacy.locator("h1 b").count(), 0);
  assert.deepEqual((await api(legacy, "/api/me/team")).data.team, { ...old.data.team, name: "<b>Champions</b>" });
  assert.deepEqual((await api(legacy, "/api/me/locks")).data, locks.data);
  await legacy.reload();
  await legacy.getByRole("heading", { name: "<b>Champions</b>", exact: true }).waitFor();
  assert.equal(await legacy.getByLabel("שם הקבוצה", { exact: true }).count(), 0);
  console.log("PASS name-only retry, plain-text rendering, refresh and unchanged squad/history metadata");

  for (const [pathname, prior] of [[standingsUrl, before], [roundUrl, previousRound]]) {
    const after = (await api(legacy, pathname)).data;
    for (const entry of prior.entries) {
      const current = after.entries.find((row) => row.member_id === entry.member_id);
      assert.deepEqual(current, entry.is_current_user ? { ...entry, team_name: "<b>Champions</b>" } : entry);
    }
  }
  await legacy.goto(`${origin}/leagues`);
  const card = legacy.getByRole("article").filter({ has: legacy.getByRole("heading", { name: "Naming review league", exact: true }) });
  await card.getByRole("button", { name: "פתיחת הליגה", exact: true }).click();
  const table = legacy.getByRole("table", { name: "טבלת הדירוג", exact: true });
  await table.getByText("<b>Champions</b>", { exact: true }).waitFor();
  const perRound = legacy.waitForResponse((response) => response.url().endsWith(roundUrl));
  await legacy.getByLabel("תצוגת הטבלה", { exact: true }).selectOption(String(round));
  assert.equal((await perRound).status(), 200);
  await table.getByText("<b>Champions</b>", { exact: true }).waitFor();
  assert.equal(await table.locator("b").count(), 0);
  console.log("PASS authoritative name in overall/per-round league UI without score or rank changes");

  assert.equal((await api(legacy, "/api/auth/logout", "POST")).status, 204);
  assert.equal((await api(legacy, "/api/me/team/name", "PUT", { name: "Other" })).status, 401);
  await legacy.goto(`${origin}/`);
  await legacy.getByRole("heading", { name: "הקבוצה שלי", exact: true }).waitFor();
  await signIn(legacy, "Alice");
  await legacy.getByRole("heading", { name: "אריות הצפון", exact: true }).waitFor();
  assert.equal(await legacy.getByText("<b>Champions</b>", { exact: true }).count(), 0);
  assert.equal(await legacy.getByLabel("שם הקבוצה", { exact: true }).count(), 0);
  console.log("PASS logout authorization and account-switch isolation");
  assert.deepEqual(errors, []);
} finally {
  await Promise.all(contexts.map((context) => context.close()));
  await browser.close();
}
