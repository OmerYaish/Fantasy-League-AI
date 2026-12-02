"use client";

import { useEffect, useState } from "react";

import Icon from "@/components/ui/Icon";
import { formatDateTime, formatDurationHe } from "@/lib/time";
import { transferWindowState, type MatchdaySchedule, type TransferWindowState } from "@/lib/transferWindow";

/** Current time, refreshed every 30 s. null until mounted, so server and client render the same markup. */
export function useNow(intervalMs = 30_000): number | null {
  const [now, setNow] = useState<number | null>(null);
  useEffect(() => {
    const tick = () => setNow(Date.now());
    tick();
    const id = window.setInterval(tick, intervalMs);
    return () => window.clearInterval(id);
  }, [intervalMs]);
  return now;
}

function roundLabel(s: MatchdaySchedule | null) {
  return s?.index ? `מחזור ${s.index}` : "המחזור הבא";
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
        detail: `נעילה ל${roundLabel(state.matchday)}: ${formatDateTime(state.closesAtMs)} (שעה לפני שריקת הפתיחה הראשונה)`,
      };
    case "closed":
      return {
        tone: "closed",
        line: `חלון ההעברות סגור · נפתח בעוד ${formatDurationHe(state.opensAtMs - now)}`,
        targetMs: state.opensAtMs,
        timeLabel: null,
        timeMs: null,
        detail: `נפתח ב${formatDateTime(state.opensAtMs)}`,
      };
    case "closed_reopening_unknown":
      return {
        tone: "closed",
        line: "חלון ההעברות סגור · מועד הפתיחה טרם נקבע",
        targetMs: null,
        timeLabel: state.nextMatchday ? `נעילת ${roundLabel(state.nextMatchday)}` : null,
        timeMs: state.nextMatchday ? state.nextMatchday.locksAtMs : null,
        detail: state.nextMatchday
          ? `${roundLabel(state.lockedMatchday)} ננעל ב${formatDateTime(state.lockedMatchday.locksAtMs)}. הנעילה של ${roundLabel(state.nextMatchday)}: ${formatDateTime(state.nextMatchday.locksAtMs)}`
          : `${roundLabel(state.lockedMatchday)} ננעל ב${formatDateTime(state.lockedMatchday.locksAtMs)}`,
      };
    case "season_over":
      return { tone: "closed", line: "העונה הסתיימה · אין מחזורים נוספים", targetMs: null, timeLabel: null, timeMs: null, detail: null };
    case "no_schedule":
      return { tone: "unknown", line: "לוח המשחקים טרם פורסם, לכן מועד הנעילה אינו ידוע", targetMs: null, timeLabel: null, timeMs: null, detail: null };
  }
}

const TONE: Record<Tone, string> = { open: "bg-pass", closed: "bg-foul", unknown: "bg-ink-400" };

/** Deadline strip: one line with the state and the electric-blue clock; the fine print folds away. */
export default function TransferCountdown({ schedules }: { schedules: MatchdaySchedule[] }) {
  const now = useNow();
  if (now === null) {
    return <div className="skeleton h-14" aria-busy="true" />;
  }
  const info = describe(transferWindowState(schedules, now), now);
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
          הספירה לאחור מחושבת לפי מועדי המשחקים (שעון ישראל) ומוצגת לידיעה בלבד; נעילת ההעברות עדיין אינה נאכפת בשרת.
        </p>
      </div>
    </details>
  );
}
