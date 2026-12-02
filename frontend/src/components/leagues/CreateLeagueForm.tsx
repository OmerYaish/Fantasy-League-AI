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
import Icon from "@/components/ui/Icon";
import { LEAGUES_UNAVAILABLE_REASON } from "@/lib/leaguesSource";
import type { Round } from "@/lib/types";

import LeagueDetails from "./LeagueDetails";
import { GlobeIcon, LockIcon } from "./LeagueTypeBadge";

const inputClass = "field";

function Counter({ value, max }: { value: string; max: number }) {
  const n = visibleLength(normalizeText(value));
  return (
    <span className={`num text-sm ${n > max ? "text-foul" : "text-ink-400"}`}>
      {n}/{max}
    </span>
  );
}

export const DraftBadge = () => (
  <span className="stamp text-snow">טיוטה מקומית · לא נשמרה</span>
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
      <form onSubmit={submit} noValidate className="sheet anim-fade space-y-5 p-4 sm:p-5" aria-labelledby="create-league-title">
        <div className="flex items-start justify-between gap-3">
          <div>
            <h2 id="create-league-title" className="display text-xl">יצירת ליגה</h2>
            <p className="mt-1 text-sm text-ink-300">הפרטים נשמרים בדף זה בלבד ומשמשים לתצוגה מקדימה.</p>
          </div>
          <button type="button" onClick={onClose} className="btn btn-ghost min-h-9 px-3 py-1 text-sm">
            <Icon name="close" className="h-4 w-4" />
            סגירה
          </button>
        </div>

        <div>
          <div className="mb-1 flex items-center justify-between text-sm">
            <label htmlFor={ids.name} className="font-bold">
              שם הליגה <span className="text-foul">*</span>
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
            className={`${inputClass} ${show("name") ? "border-foul" : ""}`}
          />
          {show("name") && (
            <p id={ids.nameError} className="mt-1.5 text-sm text-foul">
              {show("name")}
            </p>
          )}
        </div>

        <div>
          <div className="mb-1 flex items-center justify-between text-sm">
            <label htmlFor={ids.description} className="font-bold">
              תיאור <span className="text-xs font-normal text-ink-300">(לא חובה)</span>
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
            className={`${inputClass} resize-none ${show("description") ? "border-foul" : ""}`}
          />
          {show("description") && (
            <p id={ids.descriptionError} className="mt-1.5 text-sm text-foul">
              {show("description")}
            </p>
          )}
        </div>

        <fieldset>
          <legend className="mb-2 text-sm font-bold">סוג הליגה</legend>
          <div className="grid gap-2 sm:grid-cols-2">
            {(["private", "public"] as LeagueType[]).map((type) => (
              <label
                key={type}
                className={`flex cursor-pointer items-start gap-3 rounded-md border p-3 transition-colors has-[:focus-visible]:outline has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-spark ${
                  draft.type === type ? "border-snow bg-ink-800" : "border-ink-600 hover:border-ink-400"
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
                <span className={`mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-sm border ${type === "private" ? "text-snow-dim" : "text-snow"}`}>
                  {type === "private" ? <LockIcon className="h-4 w-4" /> : <GlobeIcon className="h-4 w-4" />}
                </span>
                <span>
                  <span className="block text-sm font-bold">{LEAGUE_TYPE_LABEL[type]}</span>
                  <span className="block text-xs text-ink-300">{LEAGUE_TYPE_HINT[type]}</span>
                </span>
              </label>
            ))}
          </div>
        </fieldset>

        <button type="submit" className="btn btn-primary w-full">
          תצוגה מקדימה
        </button>
      </form>

      {preview && (
        <div className="anim-fade space-y-3" aria-live="polite">
          <div className="notice notice-warn block">
            <p className="font-bold">זוהי תצוגה מקדימה בלבד — הליגה לא נוצרה.</p>
            <p className="mt-1 text-xs opacity-85">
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
          <div className="sheet p-3">
            <button
              type="button"
              disabled
              aria-describedby="create-unavailable"
              className="btn btn-primary w-full"
            >
              יצירת הליגה
            </button>
            <p id="create-unavailable" className="mt-2 text-center text-xs text-ink-300">
              יצירת ליגות תתאפשר לאחר הוספת חשבונות משתמש ושמירת ליגות בשרת.
            </p>
          </div>
        </div>
      )}
    </div>
  );
}
