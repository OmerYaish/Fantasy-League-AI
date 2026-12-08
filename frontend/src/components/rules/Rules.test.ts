import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import Rules from "./Rules";

describe("player-facing rules", () => {
  it("renders current chapters without status badges, a legend or roadmap sections", () => {
    const html = renderToStaticMarkup(createElement(Rules));
    const chapters = [...html.matchAll(/href="#([^"]+)"/g)].map((match) => match[1]);
    expect(chapters).toEqual(["squad", "scoring", "captain", "subs", "transfers"]);
    for (const chapter of chapters) expect(html).toContain(`id="${chapter}"`);
    expect(html).not.toMatch(/מאומת|החלטה מאושרת|טעון אישור|טעונה אישור|מתוכנן|מקרא סימונים|טרם מומש|טרם הוגדר/);
    expect(html).not.toContain('class="stamp');
    expect(html).not.toMatch(/id="(?:chips|leagues)"/);
  });

  it("explains existing captain and same-position bench scoring instead of claiming they are missing", () => {
    const html = renderToStaticMarkup(createElement(Rules));
    expect(html).toContain("פי 2 מהניקוד הרשמי שלו במחזור, כולל נקודות שליליות");
    expect(html).toContain("קפטן ששיחק וסיים עם אפס נקודות נשאר הקפטן");
    expect(html).toContain("אם הקפטן לא שיחק כלל במחזור וסגן הקפטן שיחק");
    expect(html).toContain("מחליף שעולה מהספסל אינו יורש את תפקיד הקפטן או את המכפיל");
    expect(html).toContain("מוחלף רק הראשון מביניהם לפי סדרם בהרכב השמור");
    expect(html).toContain("שחקני ספסל שלא נכנסו אינם מוסיפים נקודות");
  });

  it("states official-point authority and the approved limits without promising chips or future allowances", () => {
    const html = renderToStaticMarkup(createElement(Rules));
    expect(html).toContain("הניקוד הרשמי שנקלט מספורט 5 הוא הקובע");
    expect(html).toContain("נקודות חסרות או השתתפות לא ידועה אינן נחשבות לאפס");
    expect(html).toContain("המשחק אינו כולל צ׳יפים או בונוסים מיוחדים");
    expect(html).toContain("העברות שלא נוצלו אינן נצברות למחזור הבא");
    expect(html).toContain("אין אפשרות לקבל העברות נוספות תמורת הורדת נקודות");
    expect(html).toContain("עד לנעילה הראשונה שלה");
    expect(html).not.toMatch(/טעונות אישור|האפשרות תופעל|ניתן יהיה ליצור ליגה|החריגה היחידה/);
  });
});
