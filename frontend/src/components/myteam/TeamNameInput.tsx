import { MAX_TEAM_NAME, teamNameError } from "@/lib/teamName";

export default function TeamNameInput({
  value, onChange, onSave, busy,
}: {
  value: string;
  onChange: (value: string) => void;
  onSave?: () => void;
  busy: boolean;
}) {
  const error = teamNameError(value);
  return (
    <section aria-label="בחירת שם הקבוצה" className="sheet space-y-3 p-4 sm:p-5" aria-busy={busy}>
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <label htmlFor="fantasy-team-name" className="font-bold text-snow">שם הקבוצה</label>
        <span className="text-xs font-semibold text-ink-300">בחירה חד־פעמית</span>
      </div>
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start">
        <div className="min-w-0 flex-1">
          <input
            id="fantasy-team-name" type="text" required autoComplete="off" dir="auto"
            value={value} onChange={(event) => onChange(event.target.value)} disabled={busy}
            aria-invalid={Boolean(value && error)} aria-describedby="fantasy-team-name-hint fantasy-team-name-error"
            placeholder="בחרו שם לקבוצה שלכם"
            className="field text-right disabled:opacity-60"
          />
          <div className="mt-1 flex justify-end text-xs text-ink-400">
            <span className="num">{Array.from(value.trim()).length}/{MAX_TEAM_NAME}</span>
          </div>
        </div>
        {onSave && (
          <button type="button" className="btn btn-primary shrink-0" disabled={busy || error !== null} onClick={onSave}>
            {busy ? "שומר שם…" : "שמירת שם הקבוצה"}
          </button>
        )}
      </div>
      <p id="fantasy-team-name-hint" className="text-sm leading-relaxed text-ink-300">
        {onSave ? "שמירת השם אינה משנה את ההרכב, ההעברות או הניקוד. " : "השם יישמר יחד עם ההרכב הראשון. "}
        לאחר השמירה לא ניתן לשנות את השם.
      </p>
      <p id="fantasy-team-name-error" className="text-sm text-foul" aria-live="polite">{value && error ? error : null}</p>
    </section>
  );
}
