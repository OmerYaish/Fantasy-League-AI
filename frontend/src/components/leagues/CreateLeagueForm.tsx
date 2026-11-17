"use client";

import { useId, useState } from "react";

import {
  DESCRIPTION_MAX,
  EMPTY_DRAFT,
  LEAGUE_TYPE_HINT,
  LEAGUE_TYPE_LABEL,
  NAME_MAX,
  normalizeText,
  validateLeagueDraft,
  visibleLength,
  type LeagueDraft,
  type LeagueType,
} from "@/lib/leagues";
import { LEAGUES_UNAVAILABLE_REASON } from "@/lib/leaguesSource";
import type { Round } from "@/lib/types";

import LeagueDetails from "./LeagueDetails";
import { GlobeIcon, LockIcon } from "./LeagueTypeBadge";

const inputClass =
  "w-full rounded-xl bg-navy-950/70 px-3 py-2.5 text-sm text-white ring-1 placeholder:text-slate-500 focus:outline-none focus:ring-2 focus:ring-royal-400";

function Counter({ value, max }: { value: string; max: number }) {
  const n = visibleLength(normalizeText(value));
  return (
    <span className={`tabular-nums ${n > max ? "text-rose-300" : "text-slate-500"}`}>
      {n}/{max}
    </span>
  );
}

export const DraftBadge = () => (
  <span className="rounded-full bg-amber-400/15 px-2 py-0.5 text-[11px] font-bold text-amber-200">טיוטה מקומית · לא נשמרה</span>
);

/** League details form with a local preview. Nothing is sent anywhere: there is no league backend yet. */
export default function CreateLeagueForm({
  rounds,
  currentRoundId,
  onClose,
}: {
  rounds: Round[] | null;
  currentRoundId: number | null;
  onClose: () => void;
}) {
  const [draft, setDraft] = useState<LeagueDraft>(EMPTY_DRAFT);
  const [touched, setTouched] = useState({ name: false, description: false });
  const [preview, setPreview] = useState<LeagueDraft | null>(null);
  const ids = { name: useId(), description: useId(), nameError: useId(), descriptionError: useId() };
  const errors = validateLeagueDraft(draft);
  const show = (field: "name" | "description") => (touched[field] ? errors[field] : undefined);

  const update = (patch: Partial<LeagueDraft>) => {
    setDraft((d) => ({ ...d, ...patch }));
    setPreview(null); // a preview always reflects the submitted values
  };

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    setTouched({ name: true, description: true });
    if (Object.keys(errors).length) return;
    setPreview({ name: normalizeText(draft.name), description: draft.description.trim(), type: draft.type });
  };

  return (
    <div className="space-y-4">
      <form onSubmit={submit} noValidate className="panel space-y-4 rounded-3xl p-4 sm:p-5" aria-labelledby="create-league-title">
        <div className="flex items-start justify-between gap-3">
          <div>
            <h2 id="create-league-title" className="text-xl font-extrabold">יצירת ליגה</h2>
            <p className="mt-0.5 text-xs text-slate-400">הפרטים נשמרים בדף זה בלבד ומשמשים לתצוגה מקדימה.</p>
          </div>
          <button type="button" onClick={onClose} className="rounded-xl px-3 py-1.5 text-sm text-slate-300 hover:bg-white/10">
            סגירה ✕
          </button>
        </div>

        <div>
          <div className="mb-1 flex items-center justify-between text-sm">
            <label htmlFor={ids.name} className="font-semibold">
              שם הליגה <span className="text-rose-300">*</span>
            </label>
            <Counter value={draft.name} max={NAME_MAX} />
          </div>
          <input
            id={ids.name}
            value={draft.name}
            onChange={(e) => update({ name: e.target.value })}
            onBlur={() => setTouched((t) => ({ ...t, name: true }))}
            placeholder="לדוגמה: ליגת החברים מהעבודה"
            autoComplete="off"
            aria-invalid={Boolean(show("name"))}
            aria-describedby={show("name") ? ids.nameError : undefined}
            className={`${inputClass} ${show("name") ? "ring-rose-400/70" : "ring-white/10"}`}
          />
          {show("name") && (
            <p id={ids.nameError} className="mt-1 text-xs text-rose-300">
              {show("name")}
            </p>
          )}
        </div>

        <div>
          <div className="mb-1 flex items-center justify-between text-sm">
            <label htmlFor={ids.description} className="font-semibold">
              תיאור <span className="text-xs font-normal text-slate-400">(לא חובה)</span>
            </label>
            <Counter value={draft.description} max={DESCRIPTION_MAX} />
          </div>
          <textarea
            id={ids.description}
            value={draft.description}
            onChange={(e) => update({ description: e.target.value })}
            onBlur={() => setTouched((t) => ({ ...t, description: true }))}
            rows={3}
            placeholder="כמה מילים על הליגה"
            aria-invalid={Boolean(show("description"))}
            aria-describedby={show("description") ? ids.descriptionError : undefined}
            className={`${inputClass} resize-none ${show("description") ? "ring-rose-400/70" : "ring-white/10"}`}
          />
          {show("description") && (
            <p id={ids.descriptionError} className="mt-1 text-xs text-rose-300">
              {show("description")}
            </p>
          )}
        </div>

        <fieldset>
          <legend className="mb-1.5 text-sm font-semibold">סוג הליגה</legend>
          <div className="grid gap-2 sm:grid-cols-2">
            {(["private", "public"] as LeagueType[]).map((type) => (
              <label
                key={type}
                className={`flex cursor-pointer items-start gap-3 rounded-2xl p-3 ring-1 transition-colors has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-royal-400 ${
                  draft.type === type ? "bg-royal-500/15 ring-royal-400/60" : "bg-white/[0.03] ring-white/10 hover:bg-white/[0.06]"
                }`}
              >
                <input
                  type="radio"
                  name="league-type"
                  value={type}
                  checked={draft.type === type}
                  onChange={() => update({ type })}
                  className="sr-only"
                />
                <span className={`mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-xl ${type === "private" ? "bg-gold/15 text-gold" : "bg-accent/15 text-accent"}`}>
                  {type === "private" ? <LockIcon className="h-4 w-4" /> : <GlobeIcon className="h-4 w-4" />}
                </span>
                <span>
                  <span className="block text-sm font-bold">{LEAGUE_TYPE_LABEL[type]}</span>
                  <span className="block text-xs text-slate-400">{LEAGUE_TYPE_HINT[type]}</span>
                </span>
              </label>
            ))}
          </div>
        </fieldset>

        <button type="submit" className="w-full rounded-xl bg-royal-500 py-3 text-sm font-bold text-white shadow-lg shadow-royal-600/30 hover:bg-royal-400">
          תצוגה מקדימה
        </button>
      </form>

      {preview && (
        <div className="space-y-3" aria-live="polite">
          <div className="rounded-2xl bg-amber-400/10 p-3 text-sm text-amber-100 ring-1 ring-amber-300/25">
            <p className="font-bold">זוהי תצוגה מקדימה בלבד — הליגה לא נוצרה.</p>
            <p className="mt-0.5 text-xs text-amber-100/80">
              {LEAGUES_UNAVAILABLE_REASON} לא הונפקו קוד הזמנה או מזהה ליגה, והטיוטה תימחק ברענון הדף.
            </p>
          </div>
          <LeagueDetails
            name={preview.name}
            description={preview.description || null}
            type={preview.type}
            participantCount={null}
            standings={{ status: "unavailable", reason: LEAGUES_UNAVAILABLE_REASON }}
            rounds={rounds}
            currentRoundId={currentRoundId}
            badge={<DraftBadge />}
          />
          <div className="panel rounded-2xl p-3">
            <button
              type="button"
              disabled
              aria-describedby="create-unavailable"
              className="w-full cursor-not-allowed rounded-xl bg-white/10 py-2.5 text-sm font-bold text-slate-400"
            >
              יצירת הליגה
            </button>
            <p id="create-unavailable" className="mt-1.5 text-center text-xs text-slate-400">
              יצירת ליגות תתאפשר לאחר הוספת חשבונות משתמש ושמירת ליגות בשרת.
            </p>
          </div>
        </div>
      )}
    </div>
  );
}
