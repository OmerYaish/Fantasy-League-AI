import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

// Product decision: the site never says whether scoring is provisional, temporary or final. The backend's
// `provisional` / `final` statuses stay (data, API contracts); only their presentation is gone. Missing data is
// still named ("לא נקלט", "לא דווח", "חסרים נתונים"). This guard scans every user-facing source file.
const SRC = fileURLToPath(new URL("..", import.meta.url));

function sources(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return sources(path);
    return /\.(ts|tsx)$/.test(name) && !/\.test\.tsx?$/.test(name) ? [path] : [];
  });
}

/** Source text without comments (they explain the data, they are not shown). */
const code = (path: string) => readFileSync(path, "utf-8").replace(/\/\*[\s\S]*?\*\//g, "").replace(/(^|[^:])\/\/.*$/gm, "$1");

// Whole Hebrew words only: "זמנית" (temporarily blocked) and "סופית" (a match finished) are not about scoring.
const HEBREW = /(?<![א-ת])(?:זמני|סופי|זמניות|סופיים|זמניים)(?![א-ת])|לפרסום הסופי|ממתין לאישור סופי/;
// Capitalised English labels (lowercase "provisional"/"final" are the API's status values, never displayed).
const ENGLISH = /\b(?:Provisional|PROVISIONAL)\b|["'>`]\s*Final\s*["'<`]/;

describe("no scoring-finality labels anywhere on the site", () => {
  const files = sources(SRC);

  it("scans the whole frontend", () => {
    expect(files.some((f) => f.endsWith("TeamHeader.tsx"))).toBe(true);
    expect(files.some((f) => f.endsWith("OfficialMatchday.tsx"))).toBe(true);
    expect(files.length).toBeGreaterThan(40);
  });

  it("has no provisional, temporary or final wording for scores", () => {
    const hits = files.flatMap((f) =>
      code(f).split("\n").flatMap((line, i) => (HEBREW.test(line) || ENGLISH.test(line) ? [`${f.slice(SRC.length)}:${i + 1}: ${line.trim()}`] : [])),
    );
    expect(hits).toEqual([]);
  });

  it("no longer offers a finality label helper", async () => {
    const officialPoints = await import("./officialPoints");
    expect("finalityView" in officialPoints).toBe(false);
  });
});
