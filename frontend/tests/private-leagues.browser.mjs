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
async function bounded(promise) {
  let timer;
  try {
    return await Promise.race([promise, new Promise((_, reject) => {
      timer = setTimeout(() => reject(new Error("Timed out waiting for an intercepted fixture request")), 20000);
    })]);
  } finally { clearTimeout(timer); }
}
async function api(page, pathname, method = "GET", body) {
  return page.evaluate(async ({ pathname, method, body }) => {
    const response = await fetch(pathname, { method, credentials: "same-origin", cache: "no-store",
      ...(body === undefined ? {} : { headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }) });
    return { status: response.status, data: response.status === 204 ? null : await response.json() };
  }, { pathname, method, body });
}
async function openFixtureLeague(page) {
  const card = page.getByRole("article").filter({ has: page.getByRole("heading", { name: "ליגת החברים לבדיקה", exact: true }) });
  await card.getByRole("button", { name: "פתיחת הליגה", exact: true }).click();
  await page.getByRole("region", { name: "פרטי הליגה", exact: true }).getByRole("heading", { name: "ליגת החברים לבדיקה", exact: true }).waitFor();
}
async function assertServerRows(page, leagueId, roundId = null) {
  const suffix = roundId === null ? "" : `/rounds/${roundId}`;
  const response = await api(page, `/api/leagues/${leagueId}${suffix}/standings`);
  assert.equal(response.status, 200);
  const entries = response.data.entries;
  const table = page.getByRole("table", { name: "טבלת הדירוג", exact: true });
  await table.waitFor();
  const rows = table.locator("tbody tr");
  assert.equal(await rows.count(), entries.length);
  for (let index = 0; index < entries.length; index++) {
    const entry = entries[index];
    const cells = rows.nth(index).locator("td");
    assert.equal((await cells.nth(0).innerText()).trim(), entry.rank === null ? "—" : `${entry.tied ? "=" : ""}${entry.rank}`);
    assert.ok((await cells.nth(1).innerText()).includes(entry.team_name ?? "קבוצה ללא שם"));
    const points = entry.points ?? (roundId === null ? entry.known_total : null);
    assert.equal((await cells.nth(2).innerText()).split("\n")[0].trim(), points === null ? "—" : String(points));
  }
  return entries;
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

  const leagueId = (await api(alice, "/api/me/leagues")).data.leagues.find((league) => league.name === "ליגת החברים לבדיקה").id;
  await check("overall standings preserve official totals, shared ranks, partial data and late joining", async () => {
    await alice.getByRole("button", { name: "רענון פרטי הליגה", exact: true }).click();
    const entries = await assertServerRows(alice, leagueId);
    assert.deepEqual(entries.filter((entry) => entry.rank !== null).map((entry) => entry.rank), [1, 1, 3]);
    assert.equal(entries.find((entry) => entry.manager_name === "Alice").points, 24);
    assert.equal(entries.find((entry) => entry.manager_name === "Bob").points, 24);
    const partial = entries.find((entry) => entry.manager_name === "Dave");
    assert.equal(partial.points, null);
    assert.equal(partial.known_total, 20);
    const table = alice.getByRole("table", { name: "טבלת הדירוג", exact: true });
    const partialRow = table.getByRole("row").filter({ hasText: "Dave" });
    assert.match(await partialRow.innerText(), /סכום חלקי.*ללא דירוג/s);
    assert.equal(await table.locator('tbody tr[aria-current="true"]').count(), 1);
    assert.ok(!(await alice.getByRole("region", { name: "פרטי הליגה", exact: true }).innerText()).includes("@review.invalid"));
    assert.equal(entries.find((entry) => entry.manager_name === "New manager").points, null);
  });

  await check("standings and long member names fit 320px, 375px, tablet and desktop", async () => {
    if (process.env.SCREENSHOT_DIR) await mkdir(process.env.SCREENSHOT_DIR, { recursive: true });
    for (const width of [320, 375, 768, 1440]) {
      await alice.setViewportSize({ width, height: 900 });
      await alice.getByRole("region", { name: "דירוג הליגה", exact: true }).scrollIntoViewIfNeeded();
      const bounds = await alice.evaluate(() => ({ content: document.documentElement.scrollWidth, viewport: innerWidth }));
      assert.ok(bounds.content <= bounds.viewport, `Standings overflow at ${width}px: ${JSON.stringify(bounds)}`);
      if (process.env.SCREENSHOT_DIR) await alice.screenshot({ path: path.join(process.env.SCREENSHOT_DIR, `standings-${width}.png`) });
    }
    await alice.setViewportSize({ width: 1280, height: 900 });
  });

  await check("round selector distinguishes zero, negative, incomplete and non-participation", async () => {
    await alice.getByLabel("תצוגת הטבלה", { exact: true }).selectOption("801");
    const first = await assertServerRows(alice, leagueId, 801);
    assert.equal(first.find((entry) => entry.manager_name === "Carol").points, 0);
    const absent = first.find((entry) => entry.manager_name === "New manager");
    assert.equal(absent.points, null);
    const row = alice.getByRole("table", { name: "טבלת הדירוג", exact: true }).getByRole("row").filter({ hasText: "New manager" });
    assert.ok((await row.innerText()).includes("ללא קבוצה למחזור זה"));
    await alice.getByLabel("תצוגת הטבלה", { exact: true }).selectOption("802");
    const second = await assertServerRows(alice, leagueId, 802);
    assert.equal(second.find((entry) => entry.manager_name === "Carol").points, -3);
    const incomplete = alice.getByRole("table", { name: "טבלת הדירוג", exact: true }).getByRole("row").filter({ hasText: "Dave" });
    assert.ok((await incomplete.innerText()).includes("חסרים נתונים למחזור"));
  });

  await check("late round responses cannot replace a newer selection", async () => {
    let release, started, completed;
    const gate = new Promise((resolve) => { release = resolve; });
    const requested = new Promise((resolve) => { started = resolve; });
    const finished = new Promise((resolve) => { completed = resolve; });
    const pattern = "**/rounds/801/standings";
    await alice.route(pattern, async (route) => {
      const response = await route.fetch();
      started();
      await gate;
      await route.fulfill({ response });
      completed();
    });
    await alice.getByLabel("תצוגת הטבלה", { exact: true }).selectOption("801");
    await bounded(requested);
    await alice.getByLabel("תצוגת הטבלה", { exact: true }).selectOption("802");
    await assertServerRows(alice, leagueId, 802);
    release();
    await bounded(finished);
    assert.equal(await alice.getByLabel("תצוגת הטבלה", { exact: true }).inputValue(), "802");
    await assertServerRows(alice, leagueId, 802);
    await alice.unroute(pattern);
  });

  await check("failed round read retries against the real backend; future rounds never show zero", async () => {
    let fail = true;
    const pattern = "**/rounds/803/standings";
    await alice.route(pattern, async (route) => {
      if (fail) {
        await route.fulfill({ status: 503, contentType: "application/json",
          body: JSON.stringify({ detail: { code: "standings_unavailable", message: "לא ניתן לאמת כרגע את נתוני הטבלה." } }) });
      }
      else await route.continue();
    });
    await alice.getByLabel("תצוגת הטבלה", { exact: true }).selectOption("803");
    const retry = alice.getByRole("region", { name: "דירוג הליגה", exact: true }).getByRole("button", { name: "ניסיון טעינה נוסף", exact: true });
    await retry.waitFor();
    fail = false;
    await retry.click();
    const entries = await assertServerRows(alice, leagueId, 803);
    assert.ok(entries.every((entry) => entry.points === null && entry.rank === null));
    await alice.unroute(pattern);
  });

  await check("stored-result corrections appear after refresh without a scoring calculation", async () => {
    await alice.getByLabel("תצוגת הטבלה", { exact: true }).selectOption("");
    assert.equal((await api(alice, "/api/review/correction", "POST", { total: 25 })).status, 200);
    await alice.getByRole("button", { name: "רענון הטבלה", exact: true }).click();
    const entries = await assertServerRows(alice, leagueId);
    assert.equal(entries.find((entry) => entry.manager_name === "Alice").points, 31);
    assert.equal((await api(alice, "/api/review/correction", "POST", { total: 18 })).status, 200);
    await alice.getByRole("button", { name: "רענון הטבלה", exact: true }).click();
    await assertServerRows(alice, leagueId);
  });

  await check("member permissions, voluntary leave/rejoin and administrator removal stay server-enforced", async () => {
    const bob = await newPage();
    await signIn(bob, "Bob");
    await openFixtureLeague(bob);
    await assertServerRows(bob, leagueId);
    const details = bob.getByRole("region", { name: "פרטי הליגה", exact: true });
    assert.equal(await details.getByRole("region", { name: "הזמנת חברים", exact: true }).count(), 0);
    assert.equal(await details.getByRole("button", { name: /^הסרת / }).count(), 0);
    const roster = (await api(bob, `/api/leagues/${leagueId}`)).data.members;
    const owner = roster.find((member) => member.is_admin);
    assert.equal((await api(bob, `/api/leagues/${leagueId}/members/${owner.member_id}`, "DELETE")).status, 403);
    await details.getByRole("button", { name: "עזיבת הליגה", exact: true }).click();
    await bob.getByRole("button", { name: "ביטול הפעולה", exact: true }).click();
    assert.equal((await api(bob, `/api/leagues/${leagueId}`)).status, 200);
    await details.getByRole("button", { name: "עזיבת הליגה", exact: true }).click();
    await bob.getByRole("button", { name: "אישור הפעולה", exact: true }).click();
    await bob.getByText("עזבתם את הליגה.", { exact: true }).waitFor();
    assert.equal((await api(bob, `/api/leagues/${leagueId}`)).status, 404);
    await bob.getByRole("button", { name: "הצטרפות לליגה", exact: true }).click();
    await bob.getByLabel("קוד הזמנה", { exact: true }).fill(new URL(invite).hash.slice(6));
    await bob.getByRole("button", { name: "אישור הצטרפות", exact: true }).click();
    await bob.getByText("ההצטרפות לליגה הושלמה.", { exact: true }).waitFor();
    const again = await assertServerRows(bob, leagueId);
    assert.equal(again.find((entry) => entry.manager_name === "Bob").points, 24);
    await alice.getByRole("button", { name: "רענון פרטי הליגה", exact: true }).click();
    const remove = alice.getByRole("button", { name: "הסרת כוכבי הדרום", exact: true });
    await remove.click();
    await alice.getByText(/לאחר ההסרה לא ניתן להצטרף מחדש לליגה/).waitFor();
    await alice.getByRole("button", { name: "אישור הפעולה", exact: true }).click();
    await alice.getByText("המשתתף הוסר מהליגה.", { exact: true }).waitFor();
    await bob.getByRole("button", { name: "רענון הטבלה", exact: true }).click();
    await bob.getByText("הליגה או החברות בה אינן זמינות עוד.", { exact: true }).waitFor();
    assert.equal(await bob.getByRole("region", { name: "פרטי הליגה", exact: true }).count(), 0);
    await bob.getByRole("button", { name: "הצטרפות לליגה", exact: true }).click();
    await bob.getByLabel("קוד הזמנה", { exact: true }).fill(new URL(invite).hash.slice(6));
    await bob.getByRole("button", { name: "אישור הצטרפות", exact: true }).click();
    await bob.getByText("הוסרתם מהליגה ולא ניתן להצטרף אליה מחדש.", { exact: true }).waitFor();
    assert.equal(await alice.getByRole("button", { name: "עזיבה וסגירת הליגה", exact: true }).isDisabled(), true);
    assert.equal((await api(alice, `/api/leagues/${leagueId}/members/me`, "DELETE")).status, 409);
  });

  await check("returning to a tab revalidates account changes and discards the old user's league data", async () => {
    const page = await newPage();
    await signIn(page, "Carol");
    await openFixtureLeague(page);
    await assertServerRows(page, leagueId);
    const other = await page.context().newPage();
    other.setDefaultTimeout(20000);
    other.on("pageerror", (error) => pageErrors.push(error.message));
    await other.goto(`${origin}/leagues`);
    await other.getByRole("button", { name: "Carol", exact: true }).click();
    await other.getByRole("menuitem", { name: "התנתקות", exact: true }).click();
    await other.getByRole("heading", { name: "מתחרים יחד עם החברים", exact: true }).waitFor();
    await signIn(other, "Bob");
    await page.bringToFront();
    await page.evaluate(() => window.dispatchEvent(new Event("focus")));
    await page.getByRole("button", { name: "Bob", exact: true }).waitFor();
    await page.getByText("עדיין אין לכם ליגות. צרו ליגה פרטית או הצטרפו באמצעות הזמנה.", { exact: true }).waitFor();
    assert.equal(await page.getByRole("region", { name: "פרטי הליגה", exact: true }).count(), 0);
    assert.equal(await page.getByRole("table", { name: "טבלת הדירוג", exact: true }).count(), 0);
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
    await form.getByRole("button", { name: "ניסיון יצירה נוסף", exact: true }).waitFor();
    await alice.evaluate(() => window.dispatchEvent(new Event("focus")));
    await form.getByRole("button", { name: "ניסיון יצירה נוסף", exact: true }).click();
    await alice.getByText("הליגה נוצרה. אפשר להזמין חברים.", { exact: true }).waitFor();
    assert.equal(keys.length, 2);
    assert.equal(keys[0], keys[1]);
    const result = await alice.evaluate(async () => (await fetch("/api/me/leagues")).json());
    assert.equal(result.leagues.filter((league) => league.name === "בדיקת יצירה עם ניסיון חוזר").length, 1);
    await alice.unroute("**/api/leagues");
  });

  await check("sole administrator departure closes the league and invalidates its invitation", async () => {
    const leagues = (await api(alice, "/api/me/leagues")).data.leagues;
    const created = leagues.find((league) => league.name === "בדיקת יצירה עם ניסיון חוזר");
    const leave = alice.getByRole("button", { name: "עזיבה וסגירת הליגה", exact: true });
    await leave.waitFor();
    assert.equal(await leave.isEnabled(), true);
    await leave.click();
    await alice.getByRole("button", { name: "אישור הפעולה", exact: true }).click();
    await alice.getByText("עזבתם את הליגה.", { exact: true }).waitFor();
    assert.equal((await api(alice, `/api/leagues/${created.id}`)).status, 404);
    assert.equal((await api(alice, "/api/leagues/join", "POST", { code: created.invite_code })).status, 404);
    await openFixtureLeague(alice);
    await assertServerRows(alice, leagueId);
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
    let release, started, completed;
    const gate = new Promise((resolve) => { release = resolve; });
    const requested = new Promise((resolve) => { started = resolve; });
    const finished = new Promise((resolve) => { completed = resolve; });
    const pattern = `**/api/leagues/${leagueId}/standings`;
    await alice.route(pattern, async (route) => {
      const response = await route.fetch();
      started();
      await gate;
      await route.fulfill({ response });
      completed();
    });
    await alice.getByRole("button", { name: "רענון הטבלה", exact: true }).click();
    await bounded(requested);
    let releaseSession, sessionStarted, sessionCompleted;
    const sessionGate = new Promise((resolve) => { releaseSession = resolve; });
    const sessionRequested = new Promise((resolve) => { sessionStarted = resolve; });
    const sessionFinished = new Promise((resolve) => { sessionCompleted = resolve; });
    await alice.route("**/api/auth/session", async (route) => {
      const response = await route.fetch();
      sessionStarted();
      await sessionGate;
      await route.fulfill({ response });
      sessionCompleted();
    });
    await alice.evaluate(() => window.dispatchEvent(new Event("focus")));
    await bounded(sessionRequested);
    await alice.getByRole("button", { name: "Alice", exact: true }).click();
    await alice.getByRole("menuitem", { name: "התנתקות", exact: true }).click();
    await alice.getByRole("heading", { name: "מתחרים יחד עם החברים", exact: true }).waitFor();
    release();
    releaseSession();
    await bounded(finished);
    await bounded(sessionFinished);
    assert.equal(await alice.getByRole("region", { name: "הזמנת חברים", exact: true }).count(), 0);
    assert.equal(await alice.getByText("בדיקת יצירה עם ניסיון חוזר", { exact: true }).count(), 0);
    assert.equal(await alice.getByRole("table", { name: "טבלת הדירוג", exact: true }).count(), 0);
    await alice.unroute(pattern);
    await alice.unroute("**/api/auth/session");
    await signIn(alice, "Bob");
    assert.equal(await alice.getByRole("region", { name: "פרטי הליגה", exact: true }).count(), 0);
    assert.equal(await alice.getByRole("region", { name: "הזמנת חברים", exact: true }).count(), 0);
  });
  assert.deepEqual(pageErrors, [], "Browser runtime errors");
} finally {
  for (const context of contexts) await context.close();
  await browser.close();
}
