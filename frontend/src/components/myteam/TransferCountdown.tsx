"use client";

import { useEffect, useState } from "react";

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

function describe(state: TransferWindowState, now: number): { tone: Tone; badge: string; text: string; detail: string | null; targetMs: number | null } {
  switch (state.kind) {
    case "open":
      return {
        tone: "open",
        badge: "חלון ההעברות פתוח",
        text: `חלון ההעברות נסגר בעוד ${formatDurationHe(state.closesAtMs - now)}`,
        detail: `נעילה ל${roundLabel(state.matchday)}: ${formatDateTime(state.closesAtMs)} (שעה לפני שריקת הפתיחה הראשונה)`,
        targetMs: state.closesAtMs,
      };
    case "closed":
      return {
        tone: "closed",
        badge: "חלון ההעברות סגור",
        text: `חלון ההעברות ייפתח בעוד ${formatDurationHe(state.opensAtMs - now)}`,
        detail: `נפתח ב${formatDateTime(state.opensAtMs)}`,
        targetMs: state.opensAtMs,
      };
    case "closed_reopening_unknown":
      return {
        tone: "closed",
        badge: "חלון ההעברות סגור",
        text: "מועד פתיחת חלון ההעברות הבא טרם נקבע",
        detail: state.nextMatchday
          ? `${roundLabel(state.lockedMatchday)} ננעל ב${formatDateTime(state.lockedMatchday.locksAtMs)}. הנעילה של ${roundLabel(state.nextMatchday)}: ${formatDateTime(state.nextMatchday.locksAtMs)}`
          : `${roundLabel(state.lockedMatchday)} ננעל ב${formatDateTime(state.lockedMatchday.locksAtMs)}`,
        targetMs: null,
      };
    case "season_over":
      return { tone: "closed", badge: "העונה הסתיימה", text: "אין מחזורים נוספים העונה", detail: null, targetMs: null };
    case "no_schedule":
      return { tone: "unknown", badge: "לא ידוע", text: "לוח המשחקים טרם פורסם, לכן לא ניתן לחשב את מועד הנעילה", detail: null, targetMs: null };
  }
}

const TONE: Record<Tone, { dot: string; badge: string }> = {
  open: { dot: "bg-accent", badge: "text-accent" },
  closed: { dot: "bg-rose-400", badge: "text-rose-300" },
  unknown: { dot: "bg-slate-400", badge: "text-slate-300" },
};

function Tile({ value, label }: { value: number; label: string }) {
  return (
    <div className="w-16 rounded-xl bg-navy-950/70 py-2 text-center ring-1 ring-white/10 sm:w-20">
      <div className="num text-2xl font-extrabold text-white sm:text-3xl">{String(value).padStart(2, "0")}</div>
      <div className="text-[11px] text-slate-400">{label}</div>
    </div>
  );
}

/** Informational countdown derived from fixture times; the server does not enforce it yet. */
export default function TransferCountdown({ schedules }: { schedules: MatchdaySchedule[] }) {
  const now = useNow();
  if (now === null) {
    return <div className="panel h-28 animate-pulse rounded-3xl" aria-busy="true" />;
  }
  const info = describe(transferWindowState(schedules, now), now);
  const remaining = info.targetMs === null ? null : Math.max(0, Math.floor((info.targetMs - now) / 60_000));
  return (
    <section aria-live="polite" className="panel rounded-3xl p-4 sm:p-5">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="min-w-0 space-y-1">
          <p className={`flex items-center gap-2 text-xs font-bold ${TONE[info.tone].badge}`}>
            <span aria-hidden className={`h-2 w-2 rounded-full ${TONE[info.tone].dot}`} />
            {info.badge}
          </p>
          <p className="text-lg font-bold">{info.text}</p>
          {info.detail && <p className="text-sm text-slate-400">{info.detail}</p>}
        </div>
        {remaining !== null && (
          <div className="flex gap-2" aria-hidden>
            <Tile value={Math.floor(remaining / 1440)} label="ימים" />
            <Tile value={Math.floor((remaining % 1440) / 60)} label="שעות" />
            <Tile value={remaining % 60} label="דקות" />
          </div>
        )}
      </div>
      <p className="mt-3 border-t border-white/5 pt-2 text-[11px] text-slate-500">
        הספירה לאחור מחושבת לפי מועדי המשחקים (שעון ישראל) ומוצגת לידיעה בלבד; נעילת ההעברות עדיין אינה נאכפת בשרת.
      </p>
    </section>
  );
}
