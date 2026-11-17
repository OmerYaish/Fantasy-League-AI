"use client";

import { useEffect, useState } from "react";

import { api } from "@/lib/api";
import { formatPrice, POSITION_LABEL } from "@/lib/format";
import { DEFAULT_RULES, rulesFromSeason, type SquadRules } from "@/lib/lineup";
import { chipsFromSeason, rangeLabel, validFormations } from "@/lib/rulesPage";
import {
  cleanSheetPoints,
  formatSigned,
  goalPoints,
  goalsConcededPoints,
  minutesPoints,
  SCORING,
  UNVERIFIED_CARD_COMBOS,
} from "@/lib/scoringRules";
import { LOCK_MINUTES_BEFORE_FIRST_KICKOFF } from "@/lib/transferWindow";
import { POSITIONS, type Season } from "@/lib/types";

import { Calc, Example, Rule, RuleSection, STATUS_LEGEND, StatusBadge } from "./RuleBlocks";
import ScoringTable from "./ScoringTable";

const SECTIONS = [
  { id: "squad", letter: "א", title: "בניית סגל" },
  { id: "scoring", letter: "ב", title: "ניקוד" },
  { id: "captain", letter: "ג", title: "קפטן וסגן קפטן" },
  { id: "subs", letter: "ד", title: "מחליפים" },
  { id: "transfers", letter: "ה", title: "העברות ונעילה" },
  { id: "chips", letter: "ו", title: "צ׳יפים" },
  { id: "leagues", letter: "ז", title: "ליגות ודירוג" },
] as const;

type SeasonState = { status: "loading" } | { status: "ready"; season: Season } | { status: "error" };

/** A season value, or a clear "unavailable" (never a guessed number). */
function SeasonValue({ state, render }: { state: SeasonState; render: (s: Season) => React.ReactNode }) {
  if (state.status === "ready") return <>{render(state.season)}</>;
  if (state.status === "loading") return <span className="inline-block h-4 w-16 animate-pulse rounded bg-white/10 align-middle" />;
  return <span className="text-slate-400">לא זמין כרגע</span>;
}

function openSection(id: string) {
  const el = document.getElementById(id);
  if (el instanceof HTMLDetailsElement) el.open = true;
}

const pts = (n: number) => formatSigned(n);

export default function Rules() {
  const [state, setState] = useState<SeasonState>({ status: "loading" });

  useEffect(() => {
    const controller = new AbortController();
    api.season(controller.signal).then(
      (season) => setState({ status: "ready", season }),
      () => !controller.signal.aborted && setState({ status: "error" }),
    );
    return () => controller.abort();
  }, []);

  const rules: SquadRules = state.status === "ready" ? rulesFromSeason(state.season) : DEFAULT_RULES;
  const season = state.status === "ready" ? state.season : null;
  const chips = chipsFromSeason(season?.rules.bonus_types);
  const reserves = season?.rules.reserves ?? null;

  // Worked examples, computed with the same formulas as the scoring engine.
  const fwd = { minutes: minutesPoints(90), goals: goalPoints(2, "FWD"), yellow: SCORING.yellowCard };
  const defConceded = { minutes: minutesPoints(90), clean: cleanSheetPoints(90, 3, "DEF"), conceded: goalsConcededPoints(3, "DEF") };
  const gkClean = { minutes: minutesPoints(75), clean: cleanSheetPoints(75, 0, "GK"), saved: SCORING.penaltySaved };

  return (
    <div className="space-y-4">
      <header className="panel relative overflow-hidden rounded-3xl p-5 sm:p-6">
        <div aria-hidden className="pointer-events-none absolute inset-x-0 -top-20 mx-auto h-48 w-[30rem] max-w-full rounded-full bg-royal-500/20 blur-3xl" />
        <p className="relative text-xs font-semibold text-royal-400">ליגת האלופות · פנטזי</p>
        <h1 className="relative mt-1 text-3xl font-extrabold tracking-tight">חוקי המשחק</h1>
        <p className="relative mt-2 max-w-2xl text-sm text-slate-300">
          כל מה שצריך לדעת כדי לבנות סגל, לצבור נקודות ולנהל העברות. הערכים מבוססים על נתוני העונה מספורט 5 ועל מנוע הניקוד של
          האפליקציה, וכל כלל מסומן לפי מידת הוודאות שלו.
        </p>
        <ul className="relative mt-4 grid gap-1.5 sm:grid-cols-2" aria-label="מקרא סימונים">
          {STATUS_LEGEND.map((l) => (
            <li key={l.status} className="flex items-center gap-2 text-xs text-slate-300">
              <StatusBadge status={l.status} />
              {l.text}
            </li>
          ))}
        </ul>
      </header>

      <nav aria-label="פרקי החוקים" className="panel rounded-2xl p-2">
        <ol className="flex flex-wrap gap-1.5">
          {SECTIONS.map((s) => (
            <li key={s.id}>
              <a
                href={`#${s.id}`}
                onClick={() => openSection(s.id)}
                className="flex items-center gap-1.5 rounded-xl bg-white/[0.04] px-3 py-2 text-sm font-semibold text-slate-200 ring-1 ring-white/10 hover:bg-royal-500/20 hover:text-white focus:outline-none focus-visible:ring-2 focus-visible:ring-royal-400"
              >
                <span aria-hidden className="text-xs text-royal-400">{s.letter}</span>
                {s.title}
              </a>
            </li>
          ))}
        </ol>
      </nav>

      {/* A. Squad */}
      <RuleSection id="squad" letter="א" title="בניית סגל" summary="15 שחקנים, תקציב ומגבלת שחקנים לקבוצה">
        <Rule status="verified" title={`${rules.starters + (reserves ?? 4)} שחקנים: ${rules.starters} בהרכב הפותח ו־${reserves ?? 4} מחליפים`}>
          <p>מגבלות העמדות בהרכב הפותח לקוחות מנתוני העונה. בספסל יש בדיוק מחליף אחד לכל עמדה.</p>
          <div className="overflow-hidden rounded-xl ring-1 ring-white/10">
            <table className="w-full text-sm">
              <caption className="sr-only">מספר שחקנים לפי עמדה</caption>
              <thead className="bg-navy-950/70 text-xs text-slate-400">
                <tr>
                  <th scope="col" className="px-3 py-2 text-start">עמדה</th>
                  <th scope="col" className="px-3 py-2 text-center">בהרכב הפותח</th>
                  <th scope="col" className="px-3 py-2 text-center">בספסל</th>
                </tr>
              </thead>
              <tbody>
                {POSITIONS.map((p) => (
                  <tr key={p} className="border-t border-white/5">
                    <th scope="row" className="px-3 py-2 text-start font-semibold">{POSITION_LABEL[p]}</th>
                    <td className="px-3 py-2 text-center font-bold tabular-nums" dir="ltr">{rangeLabel(rules.lines[p].min, rules.lines[p].max)}</td>
                    <td className="px-3 py-2 text-center font-bold tabular-nums">1</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="text-xs text-slate-400">
            מערכים אפשריים (מגנים-קשרים-חלוצים):{" "}
            {validFormations(rules).map((f, i) => (
              <span key={f}>
                {i > 0 && " · "}
                <span dir="ltr" className="font-semibold tabular-nums text-slate-200">{f}</span>
              </span>
            ))}
          </p>
        </Rule>
        <div className="grid gap-3 sm:grid-cols-2">
          <Rule status="verified" title="תקציב">
            <p>
              <SeasonValue state={state} render={(s) => <span className="text-lg font-extrabold text-white">{formatPrice(s.rules.starting_budget)}</span>} /> לכל
              הסגל (15 השחקנים יחד). מחירי השחקנים נקבעים בספורט 5.
            </p>
          </Rule>
          <Rule status="verified" title="מגבלת שחקנים מאותה קבוצה">
            <p>
              עד <SeasonValue state={state} render={(s) => <span className="text-lg font-extrabold text-white">{s.rules.max_players_per_team ?? "—"}</span>} />{" "}
              שחקנים מאותו מועדון, בהרכב ובספסל יחד.
            </p>
          </Rule>
        </div>
        <Rule status="approved" title="שחקן אחד — מקום אחד">
          <p>אי אפשר לבחור את אותו שחקן פעמיים. המערך נקבע לפי השחקנים בהרכב ואינו נבחר בנפרד.</p>
        </Rule>
      </RuleSection>

      {/* B. Scoring */}
      <RuleSection id="scoring" letter="ב" title="ניקוד" summary="נקודות לפי אירועי המשחק ועמדת השחקן">
        <p>
          כל שחקן צובר נקודות לפי אירועי המשחקים שבהם השתתף. הערכים זהים לאלה של מנוע הניקוד, שנבדק מול הניקוד הרשמי של ספורט 5. ערך
          שמופיע פעם אחת חל על כל העמדות.
        </p>
        <div className="flex items-center gap-2 text-xs text-slate-400">
          <StatusBadge status="verified" /> טבלת הניקוד
        </div>
        <ScoringTable />
        <div className="grid gap-3 lg:grid-cols-3">
          <Example title="חלוץ עם צמד">
            <p>חלוץ שיחק 90 דקות, כבש פעמיים וקיבל כרטיס צהוב:</p>
            <Calc
              rows={[
                ["60 דקות ומעלה", pts(fwd.minutes)],
                [`2 שערים (${SCORING.goal.FWD}+${SCORING.goal.FWD}) ובונוס צמד`, pts(fwd.goals)],
                ["כרטיס צהוב", pts(fwd.yellow)],
              ]}
              total={pts(fwd.minutes + fwd.goals + fwd.yellow)}
            />
          </Example>
          <Example title="מגן בערב קשה">
            <p>מגן שיחק 90 דקות וקבוצתו ספגה 3 שערים בזמן שהיה על המגרש:</p>
            <Calc
              rows={[
                ["60 דקות ומעלה", pts(defConceded.minutes)],
                ["שער נקי", pts(defConceded.clean)],
                ["ספיגות (השני והשלישי)", pts(defConceded.conceded)],
              ]}
              total={pts(defConceded.minutes + defConceded.clean + defConceded.conceded)}
            />
          </Example>
          <Example title="שוער שעצר פנדל">
            <p>שוער שיחק 75 דקות בלי לספוג ועצר פנדל:</p>
            <Calc
              rows={[
                ["60 דקות ומעלה", pts(gkClean.minutes)],
                ["שער נקי", pts(gkClean.clean)],
                ["עצירת פנדל", pts(gkClean.saved)],
              ]}
              total={pts(gkClean.minutes + gkClean.clean + gkClean.saved)}
            />
          </Example>
        </div>
        <Rule status="verified" title="הבהרות">
          <ul className="list-disc space-y-1 ps-5">
            <li>קשרים וחלוצים אינם מקבלים נקודות על שער נקי ואינם מאבדים נקודות על ספיגות.</li>
            <li>שער נקי וספיגות נספרים רק לפי הדקות שבהן השחקן היה על המגרש.</li>
            <li>שחקן שלא עלה למגרש אינו מקבל נקודות כלל.</li>
            <li>בעיטות בדו־קרב פנדלים אינן מזכות או מפחיתות נקודות.</li>
          </ul>
        </Rule>
        <Rule status="confirm" title="שני כרטיסים צהובים, או צהוב ואדום">
          <p>
            לפי עמוד החוקים של ספורט 5, שני צהובים שווים <bdi>{formatSigned(UNVERIFIED_CARD_COMBOS.twoYellows)}</bdi> וצהוב ואדום שווים{" "}
            <bdi>{formatSigned(UNVERIFIED_CARD_COMBOS.yellowAndRed)}</bdi>. אופן הרישום של מקרים
            אלה בנתוני ספורט 5 טרם נצפה, ולכן החישוב במקרים אלה טרם אומת.
          </p>
        </Rule>
      </RuleSection>

      {/* C. Captain */}
      <RuleSection id="captain" letter="ג" title="קפטן וסגן קפטן" summary="בחירה, הגבלות ומה שעדיין טעון אישור">
        <Rule status="approved" title="בחירת קפטן וסגן קפטן">
          <ul className="list-disc space-y-1 ps-5">
            <li>חובה לבחור קפטן וסגן קפטן לפני שמירת הקבוצה.</li>
            <li>שניהם חייבים להיות שחקנים מההרכב הפותח, ושני שחקנים שונים.</li>
            <li>שחקן שהוסר מהקבוצה או הועבר לספסל מאבד את תפקיד הקפטן או הסגן, ויש לבחור מחליף לתפקיד.</li>
          </ul>
        </Rule>
        <Rule status="confirm" title="מכפיל הנקודות של הקפטן">
          <p>מכפיל הנקודות של הקפטן אינו מוגדר בנתוני העונה או במנוע הניקוד, ולכן אינו מוצג כאן.</p>
        </Rule>
        <Rule status="confirm" title="מתי סגן הקפטן נכנס לתפקיד">
          <p>התנאים שבהם סגן הקפטן מקבל את תפקיד הקפטן (למשל, כשהקפטן לא שיחק) טרם הוגדרו.</p>
        </Rule>
      </RuleSection>

      {/* D. Substitutes */}
      <RuleSection id="subs" letter="ד" title="מחליפים" summary="חילוף רק באותה עמדה, ורק אם המחליף שיחק">
        <Rule status="approved" title="כל מחליף מחליף רק שחקן פותח מאותה עמדה שלא שיחק">
          <p>
            אם שחקן מההרכב הפותח לא עלה למגרש, המחליף מאותה עמדה נכנס במקומו — בתנאי שהמחליף עצמו שיחק. אין סדר עדיפויות בין המחליפים:
            לכל עמדה יש מחליף אחד בלבד.
          </p>
        </Rule>
        <div className="grid gap-3 sm:grid-cols-3">
          {[
            ["קשר מחליף", "יכול להחליף רק קשר מההרכב הפותח."],
            ["מגן מחליף", "אינו יכול להחליף חלוץ, גם אם החלוץ לא שיחק."],
            ["מחליף שלא שיחק", "אינו תורם נקודות, ואינו מחליף אף שחקן."],
          ].map(([title, text]) => (
            <div key={title} className="rounded-2xl bg-white/[0.03] p-3 ring-1 ring-white/10">
              <p className="font-bold text-white">{title}</p>
              <p className="mt-0.5 text-slate-300">{text}</p>
            </div>
          ))}
        </div>
        <Example title="חלוץ פותח שלא שיחק">
          <p>
            החלוץ הפותח לא עלה למגרש. החלוץ המחליף שיחק 20 דקות — הוא נכנס במקומו וצובר {formatSigned(minutesPoints(20))} על הופעה. אילו
            החלוץ המחליף לא שיחק, אף שחקן לא היה נכנס במקום החלוץ, גם אם הקשר המחליף שיחק.
          </p>
        </Example>
        <Rule status="planned" title="חישוב ניקוד הקבוצה">
          <p>חישוב הניקוד הקבוצתי למחזור, כולל ביצוע החילופים האוטומטיים, טרם מומש באפליקציה.</p>
        </Rule>
      </RuleSection>

      {/* E. Transfers */}
      <RuleSection id="transfers" letter="ה" title="העברות ונעילה" summary="ספירת העברות מול הסגל הנעול של המחזור הקודם">
        <Rule status="approved" title="הוספה והסרה של שחקנים">
          <p>
            אפשר להסיר כל שחקן ולהוסיף אחר, גם מעמדה אחרת (למשל, להחליף מגן בקשר), כל עוד ההרכב עומד במגבלות העמדות, בתקציב ובמגבלת
            המועדון.
          </p>
        </Rule>
        <Rule status="approved" title="איך נספרות העברות">
          <ul className="list-disc space-y-1 ps-5">
            <li>מספר ההעברות הוא מספר השחקנים בסגל שלא היו בסגל הנעול של המחזור הקודם — לא מספר הלחיצות.</li>
            <li>החזרת שחקן מהסגל הקודם מבטלת את ההעברה, גם אם נשמרו טיוטות בינתיים.</li>
            <li>העברת שחקנים בין ההרכב הפותח לספסל אינה נחשבת העברה.</li>
            <li>בבניית הסגל הראשונה אין ספירת העברות.</li>
          </ul>
        </Rule>
        <Example title="הסרה והחזרה">
          <ol className="list-decimal space-y-1 ps-5">
            <li>מוציאים מגן מהסגל הקודם ומכניסים מגן חדש, ושומרים — העברה אחת.</li>
            <li>מאוחר יותר מוציאים את המגן החדש ומחזירים את המגן המקורי, ושומרים — אפס העברות.</li>
          </ol>
        </Example>
        <div className="grid gap-3 sm:grid-cols-2">
          <Rule status="verified" title="העברות חינם בכל מחזור">
            <p>
              <SeasonValue state={state} render={(s) => <span className="text-lg font-extrabold text-white">{s.rules.substitutions_per_round ?? "—"}</span>} />{" "}
              העברות בכל מחזור, לפי נתוני העונה.
            </p>
          </Rule>
          <Rule status="approved" title="נעילת הסגל">
            <p>
              הסגל ננעל <span className="font-bold text-white">{LOCK_MINUTES_BEFORE_FIRST_KICKOFF} דקות</span> לפני שריקת הפתיחה המתוכננת של
              המשחק הראשון במחזור (שעון ישראל).
            </p>
          </Rule>
        </div>
        <Rule status="confirm" title="העברות מעבר למכסה">
          <p>
            כרגע לא ניתן לשמור סגל עם יותר העברות מהמותר. האם יתאפשרו העברות נוספות תמורת הורדת נקודות — ובכמה — טרם הוחלט.
          </p>
        </Rule>
        <Rule status="confirm" title="פתיחה מחדש של חלון ההעברות">
          <p>מועד הפתיחה מחדש של חלון ההעברות אחרי הנעילה טרם נקבע.</p>
        </Rule>
      </RuleSection>

      {/* F. Chips */}
      <RuleSection id="chips" letter="ו" title="צ׳יפים" summary="הצ׳יפים שבנתוני העונה — ההגדרות טעונות אישור">
        <p>נתוני העונה של ספורט 5 כוללים את הצ׳יפים הבאים. הנתונים כוללים את שמם בלבד, ולכן השפעתם, זמינותם ועיתוי ההפעלה טעונים אישור.</p>
        {state.status === "ready" ? (
          chips.length ? (
            <ul className="grid gap-2 sm:grid-cols-2">
              {chips.map((c) => (
                <li key={c.code} className="flex items-start justify-between gap-2 rounded-2xl bg-white/[0.03] p-3 ring-1 ring-white/10">
                  <span>
                    <span className="block font-bold text-white">{c.hebrew ?? c.name}</span>
                    <span className="block text-xs text-slate-400">
                      <bdi>{c.name}</bdi>
                    </span>
                    <span className="mt-1 block text-xs text-slate-400">השפעה: טעונה אישור</span>
                  </span>
                  <StatusBadge status="confirm" />
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-slate-400">נתוני העונה אינם כוללים צ׳יפים.</p>
          )
        ) : state.status === "loading" ? (
          <div className="h-20 animate-pulse rounded-2xl bg-white/5" />
        ) : (
          <p className="text-slate-400">רשימת הצ׳יפים אינה זמינה כרגע.</p>
        )}
        <p className="text-xs text-slate-500">השמות בעברית הם תרגום של שמות הצ׳יפים בלבד, ואינם מתארים את השפעתם.</p>
      </RuleSection>

      {/* G. Leagues */}
      <RuleSection id="leagues" letter="ז" title="ליגות ודירוג" summary="השתתפות בליגות, טבלה כללית וטבלת מחזור">
        <Rule status="planned" title="השתתפות בליגות">
          <p>
            ניתן יהיה ליצור ליגה פרטית או ציבורית ולהצטרף לליגה באמצעות קוד הזמנה. ממשק הליגות קיים, אך שמירת ליגות, חשבונות משתמש
            והצטרפות בפועל טרם מומשו.
          </p>
        </Rule>
        <div className="grid gap-3 sm:grid-cols-2">
          <Rule status="planned" title="טבלה כללית">
            <p>דירוג הקבוצות בליגה לפי סך הנקודות מתחילת העונה.</p>
          </Rule>
          <Rule status="planned" title="טבלת מחזור">
            <p>דירוג הקבוצות לפי הנקודות שצברו במחזור שנבחר.</p>
          </Rule>
        </div>
        <Rule status="confirm" title="שוויון בנקודות, פרסים וכללי תחרות">
          <p>
            שובר שוויון טרם נקבע; בממשק, קבוצות עם אותו מספר נקודות מוצגות באותו מקום. פרסים וכללי תחרות נוספים לא הוגדרו.
          </p>
        </Rule>
      </RuleSection>
    </div>
  );
}
