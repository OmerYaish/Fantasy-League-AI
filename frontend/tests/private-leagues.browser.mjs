// Run against tests.leagues.review_app only. PLAYWRIGHT_MODULE_PATH may point to an external installation.
import assert from "node:assert/strict";
import { mkdir, readFile } from "node:fs/promises";
import { createRequire } from "node:module";
import path from "node:path";

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_MODULE_PATH || "playwright");
const origin = "http://localhost:3001";
const browser = await chromium.launch({
  executablePath: process.env.CHROME_PATH || "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
  headless: true,
});
const contexts = [];
const pageErrors = [];
async function newPage(width = 1280) {
  const context = await browser.newContext({ viewport: { width, height: 900 }, permissions: ["clipboard-read", "clipboard-write"] });
  contexts.push(context);
  const page = await context.newPage();
  page.setDefaultTimeout(20000);
  page.on("pageerror", (error) => pageErrors.push(error.message));
  const probe = await context.request.get(`${origin}/api/auth/session`);
  assert.equal(probe.headers()["x-review-data"], "synthetic-in-memory", "Refusing mutations outside the isolated fixture app");
  return page;
}
async function signIn(page, name, fromInvitation = false) {
  if (fromInvitation) await page.getByRole("link", { name: "התחברות עם Google", exact: true }).click();
  else await page.goto(`${origin}/login?next=%2Fleagues`);
  await page.locator('a[href^="/api/auth/google/start"]').click();
  await page.getByRole("heading", { name: "Isolated review only — NOT Google" }).waitFor();
  await page.getByRole("button", { name, exact: true }).click();
  await page.waitForURL(`${origin}/leagues`);
  await page.getByRole("heading", { name: "הליגות שלי", exact: true }).waitFor();
}
async function check(name, run) {
  await run();
  console.log(`PASS ${name}`);
}

try {
  const alice = await newPage();
  await signIn(alice, "Alice");
  let invite;
  await check("administrator invitation code and fragment link", async () => {
    await alice.getByRole("button", { name: "פתיחת הליגה", exact: true }).first().click();
    const region = alice.getByRole("region", { name: "הזמנת חברים", exact: true });
    await region.waitFor();
    await region.getByRole("button", { name: "העתקת קישור", exact: true }).click();
    invite = await alice.evaluate(() => navigator.clipboard.readText());
    assert.match(new URL(invite).hash, /^#join=[0123456789ABCDEFGHJKMNPQRSTVWXYZ]{12}$/);
    assert.equal(new URL(invite).search, "");
  });

  await check("invitation survives login and saved-team onboarding; joining stays explicit", async () => {
    const page = await newPage(375);
    let joins = 0;
    page.on("request", (request) => {
      if (request.method() === "POST" && new URL(request.url()).pathname === "/api/leagues/join") joins++;
    });
    await page.goto(invite);
    await page.waitForFunction(() => sessionStorage.getItem("fl_league_invitation_v1") !== null);
    assert.equal(new URL(page.url()).hash, "");
    assert.equal(joins, 0);
    await signIn(page, "New manager", true);
    assert.equal(joins, 0);
    await page.getByRole("button", { name: "פתיחת ההזמנה", exact: true }).click();
    assert.equal(await page.getByLabel("קוד הזמנה", { exact: true }).inputValue(), new URL(invite).hash.slice(6));
    await page.getByRole("button", { name: "אישור הצטרפות", exact: true }).click();
    await page.getByRole("link", { name: "בניית קבוצה ושמירה", exact: true }).waitFor();
    assert.equal(joins, 1);
    const shared = JSON.parse(await readFile(new URL("../../shared/squad-validation-cases.json", import.meta.url), "utf8"));
    await page.evaluate((squad) => sessionStorage.setItem("fl_guest_draft_v1", JSON.stringify({
      starters: squad.starters, bench: squad.bench, captainId: squad.captain_id, viceCaptainId: squad.vice_captain_id,
    })), shared.base);
    await page.getByRole("link", { name: "בניית קבוצה ושמירה", exact: true }).click();
    await page.getByRole("complementary", { name: "הזמנה לליגה", exact: true }).waitFor();
    const saved = page.waitForResponse((response) => response.request().method() === "PUT" && response.url().endsWith("/api/me/team"));
    await page.getByRole("button", { name: "שמירה", exact: true }).click();
    assert.equal((await saved).status(), 200);
    await page.getByRole("link", { name: "חזרה להזמנה לליגה", exact: true }).click();
    await page.getByRole("button", { name: "פתיחת ההזמנה", exact: true }).click();
    assert.equal(joins, 1);
    await page.getByRole("button", { name: "אישור הצטרפות", exact: true }).click();
    await page.getByText("ההצטרפות לליגה הושלמה.", { exact: true }).waitFor();
    assert.equal(joins, 2);
    assert.equal(await page.evaluate(() => sessionStorage.getItem("fl_league_invitation_v1")), null);
    assert.equal(await page.getByRole("region", { name: "הזמנת חברים", exact: true }).count(), 0);
  });

  await check("ambiguous create retry reuses one intent and creates one league", async () => {
    const keys = [];
    let first = true;
    await alice.route("**/api/leagues", async (route) => {
      if (route.request().method() !== "POST") return route.continue();
      keys.push(route.request().headers()["idempotency-key"]);
      if (first) {
        first = false;
        const response = await route.fetch();
        assert.equal(response.status(), 201);
        await route.abort("connectionreset");
      } else await route.continue();
    });
    await alice.getByRole("button", { name: "יצירת ליגה", exact: true }).click();
    const form = alice.getByRole("form", { name: "יצירת ליגה פרטית", exact: true });
    await form.getByLabel("שם הליגה", { exact: true }).fill("בדיקת יצירה עם ניסיון חוזר");
    await form.getByRole("button", { name: "יצירת הליגה", exact: true }).click();
    await form.getByRole("button", { name: "ניסיון יצירה נוסף", exact: true }).click();
    await alice.getByText("הליגה נוצרה. אפשר להזמין חברים.", { exact: true }).waitFor();
    assert.equal(keys.length, 2);
    assert.equal(keys[0], keys[1]);
    const result = await alice.evaluate(async () => (await fetch("/api/me/leagues")).json());
    assert.equal(result.leagues.filter((league) => league.name === "בדיקת יצירה עם ניסיון חוזר").length, 1);
    await alice.unroute("**/api/leagues");
  });

  await check("local validation never submits malformed invitations", async () => {
    let joins = 0;
    alice.on("request", (request) => {
      if (request.method() === "POST" && request.url().endsWith("/api/leagues/join")) joins++;
    });
    await alice.getByRole("button", { name: "הצטרפות לליגה", exact: true }).click();
    await alice.getByLabel("קוד הזמנה", { exact: true }).fill("IIIIIIIIIIII");
    await alice.getByRole("button", { name: "אישור הצטרפות", exact: true }).click();
    await alice.getByText("קוד ההזמנה מכיל תווים שאינם נתמכים.", { exact: true }).waitFor();
    assert.equal(joins, 0);
  });

  await check("RTL layout fits 320px, 375px, tablet and desktop", async () => {
    if (process.env.SCREENSHOT_DIR) await mkdir(process.env.SCREENSHOT_DIR, { recursive: true });
    for (const width of [320, 375, 768, 1440]) {
      await alice.setViewportSize({ width, height: 900 });
      assert.equal(await alice.locator("html").getAttribute("dir"), "rtl");
      const bounds = await alice.evaluate(() => ({ content: document.documentElement.scrollWidth, viewport: innerWidth }));
      assert.ok(bounds.content <= bounds.viewport, `Horizontal overflow at ${width}px: ${JSON.stringify(bounds)}`);
      if (process.env.SCREENSHOT_DIR) await alice.screenshot({ path: path.join(process.env.SCREENSHOT_DIR, `leagues-${width}.png`), fullPage: true });
    }
  });

  await check("logout removes protected leagues and administrator invitation data", async () => {
    await alice.getByRole("button", { name: "Alice", exact: true }).click();
    await alice.getByRole("menuitem", { name: "התנתקות", exact: true }).click();
    await alice.getByRole("heading", { name: "מתחרים יחד עם החברים", exact: true }).waitFor();
    assert.equal(await alice.getByRole("region", { name: "הזמנת חברים", exact: true }).count(), 0);
    assert.equal(await alice.getByText("בדיקת יצירה עם ניסיון חוזר", { exact: true }).count(), 0);
  });
  assert.deepEqual(pageErrors, [], "Browser runtime errors");
} finally {
  for (const context of contexts) await context.close();
  await browser.close();
}
