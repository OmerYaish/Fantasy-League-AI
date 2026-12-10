"use client";

import { useEffect, useState } from "react";

import Icon from "@/components/ui/Icon";
import { formatDateTime, formatDurationHe } from "@/lib/time";
import { lockLeadMinutes, REOPEN_LOCAL_TIME, type MatchdaySchedule, type TransferWindowState } from "@/lib/transferWindow";

const MAX_TIMEOUT_MS = 2_147_483_647;

/**
 * Current time, refreshed every 30 s and also exactly at `boundaryMs` (e.g. the server's lock time), so
 * what depends on that boundary changes at the instant itself, not up to 30 s later. null until mounted,
 * so server and client render the same markup.
 */
export function useNow(intervalMs = 30_000, boundaryMs: number | null = null): number | null {
  const [now, setNow] = useState<number | null>(null);
  useEffect(() => {
    const tick = () => setNow(Date.now());
    tick();
    const id = window.setInterval(tick, intervalMs);
    return () => window.clearInterval(id);
  }, [intervalMs]);
  useEffect(() => {
    if (boundaryMs === null) return;
    const delay = boundaryMs - Date.now();
    if (delay <= 0 || delay > MAX_TIMEOUT_MS) return;
    // Never report a time before the boundary, even if the timer fires a moment early.
    const id = window.setTimeout(() => setNow(Math.max(Date.now(), boundaryMs)), delay);
    return () => window.clearTimeout(id);
  }, [boundaryMs]);
  return now;
}

function roundLabel(s: MatchdaySchedule | null) {
  return s?.index ? `מחזור ${s.index}` : "המחזור הבא";
}

/** "(30 דקות לפני שריקת הפתיחה הראשונה)", from the server's own lock and kickoff times. */
function leadNote(s: MatchdaySchedule | null) {
  const lead = lockLeadMinutes(s);
  return lead === null ? "" : ` (${lead} דקות לפני שריקת הפתיחה הראשונה)`;
}

type Tone = "open" | "closed" | "unknown";

interface Info {
  tone: Tone;
  /** One line: state plus what happens next. */
  line: string;
  /** Countdown target, or a known time to print instead. */
  targetMs: number | null;
  timeLabel: string | null;
  timeMs: number | null;
  detail: string | null;
}

function describe(state: TransferWindowState, now: number): Info {
  switch (state.kind) {
    case "open":
      return {
        tone: "open",
        line: `חלון ההעברות פתוח · נסגר בעוד ${formatDurationHe(state.closesAtMs - now)}`,
        targetMs: state.closesAtMs,
        timeLabel: null,
        timeMs: null,
        detail: `נעילה ל${roundLabel(state.matchday)}: ${formatDateTime(state.closesAtMs)}${leadNote(state.matchday)}`,
      };
    case "closed":
      return state.opensAtMs !== null
        ? {
            tone: "closed",
            line: `חלון ההעברות סגור · נפתח בעוד ${formatDurationHe(state.opensAtMs - now)}`,
            targetMs: state.opensAtMs,
            timeLabel: null,
            timeMs: null,
            detail: `נפתח ב${formatDateTime(state.opensAtMs)} (${REOPEN_LOCAL_TIME} ביום שאחרי המשחק האחרון של ${roundLabel(state.lockedMatchday)})`,
          }
        : {
            tone: "closed",
            line: "חלון ההעברות סגור עד המחזור הבא",
            targetMs: null,
            timeLabel: state.nextMatchday ? `נעילת ${roundLabel(state.nextMatchday)}` : null,
            timeMs: state.nextMatchday ? state.nextMatchday.locksAtMs : null,
            detail: state.message,
          };
    case "in_progress":
      return {
        tone: "closed",
        line: `חלון ההעברות סגור · ${roundLabel(state.lockedMatchday)} בעיצומו`,
        targetMs: null,
        timeLabel: null,
        timeMs: null,
        detail: `${state.message} העריכה תיפתח ב־08:00 ביום שאחרי שכל משחקי המחזור יסתיימו סופית.`,
      };
    case "season_over":
      return { tone: "closed", line: "העונה הסתיימה · אין מחזורים נוספים", targetMs: null, timeLabel: null, timeMs: null, detail: null };
    case "unavailable":
      return { tone: "unknown", line: "מועד הנעילה אינו ידוע כרגע, לכן העריכה חסומה", targetMs: null, timeLabel: null, timeMs: null, detail: state.message };
    case "loading":
      return { tone: "unknown", line: "טוען את מצב חלון ההעברות…", targetMs: null, timeLabel: null, timeMs: null, detail: null };
  }
}

const TONE: Record<Tone, string> = { open: "bg-pass", closed: "bg-foul", unknown: "bg-ink-400" };

/** Deadline strip: one line with the state and the electric-blue clock; the fine print folds away. */
export default function TransferCountdown({ state, now }: { state: TransferWindowState; now: number | null }) {
  if (now === null || state.kind === "loading") {
    return <div className="skeleton h-14" aria-busy="true" />;
  }
  const info = describe(state, now);
  const remaining = info.targetMs === null ? null : Math.max(0, Math.floor((info.targetMs - now) / 60_000));
  const pad = (n: number) => String(n).padStart(2, "0");
  return (
    <details aria-live="polite" className="group border-y border-ink-700">
      <summary className="flex min-h-14 cursor-pointer list-none items-center gap-3 py-2.5 hover:bg-ink-850/60 [&::-webkit-details-marker]:hidden">
        <span aria-hidden className={`h-2.5 w-2.5 shrink-0 rounded-full ${TONE[info.tone]}`} />
        <span className="min-w-0 flex-1 text-sm font-bold leading-snug sm:text-base">{info.line}</span>
        {remaining !== null ? (
          <span className="num shrink-0 text-2xl font-extrabold leading-none text-spark" dir="ltr" aria-hidden>
            {Math.floor(remaining / 1440)}:{pad(Math.floor((remaining % 1440) / 60))}:{pad(remaining % 60)}
          </span>
        ) : (
          info.timeMs !== null && (
            <span className="shrink-0 text-end">
              <span className="block text-2xs font-semibold text-ink-300">{info.timeLabel}</span>
              <span className="num block text-xl font-extrabold leading-none text-spark">{formatDateTime(info.timeMs)}</span>
            </span>
          )
        )}
        <Icon name="chevron" className="h-4 w-4 text-ink-400 transition-transform group-open:rotate-180" />
      </summary>
      <div className="space-y-1.5 pb-3 text-sm text-ink-300">
        {info.detail && <p>{info.detail}</p>}
        <p className="text-xs text-ink-400">
          מועדי הנעילה והפתיחה נקבעים ונאכפים בשרת לפי מועדי המשחקים ושעון ישראל: נעילה במועד הסגירה של ספורט 5 לפני שריקת הפתיחה הראשונה של המחזור, ופתיחה מחדש ב־{REOPEN_LOCAL_TIME} ביום שאחרי יום המשחקים האחרון של המחזור, לאחר שכל משחקיו הסתיימו סופית.
        </p>
      </div>
    </details>
  );
}
