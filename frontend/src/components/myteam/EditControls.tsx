import Icon from "@/components/ui/Icon";

export type SaveMode = "member" | "guest";

/** Validation feedback plus the save / cancel bar, which stays in reach while the squad scrolls. */
export default function EditControls({
  mode,
  issues,
  dirty,
  hasSavedTeam,
  saving,
  locked,
  signInHref,
  onSave,
  onCancel,
}: {
  mode: SaveMode;
  issues: string[];
  dirty: boolean;
  hasSavedTeam: boolean;
  saving: boolean;
  locked: boolean;
  signInHref: string;
  onSave: () => void;
  onCancel: () => void;
}) {
  const canSave = mode === "member" && !locked && !saving && dirty && issues.length === 0;
  return (
    <>
      {issues.length > 0 ? (
        <div className="notice notice-warn" role="status">
          <Icon name="alert" className="mt-0.5 h-5 w-5 text-amber" />
          <div>
            <p className="font-bold">כדי לשמור יש להשלים:</p>
            <ul className="mt-1 list-disc space-y-0.5 ps-5">
              {issues.map((issue) => (
                <li key={issue}>{issue}</li>
              ))}
            </ul>
          </div>
        </div>
      ) : (
        dirty && (
          <p className="notice notice-ok font-semibold" role="status">
            <Icon name="check" className="h-5 w-5 text-pass" />
            הקבוצה תקינה ומוכנה לשמירה.
          </p>
        )
      )}
      <section
        aria-label="פעולות עריכה"
        aria-busy={saving}
        className={`${dirty ? "sticky bottom-[calc(3.5rem+1px+env(safe-area-inset-bottom))] z-20 border-ink-500 shadow-[0_-10px_28px_-12px_rgba(0,0,0,0.9)] lg:bottom-4" : "border-ink-700"} flex items-center gap-2 rounded-md border bg-ink-900 p-2.5`}
      >
        {mode === "member" ? (
          <button type="button" onClick={onSave} disabled={!canSave} className="btn btn-primary shrink-0 px-5 sm:px-8">
            {saving ? "שומר…" : "שמירה"}
          </button>
        ) : (
          <a href={signInHref} className="btn btn-primary shrink-0 px-5 sm:px-8">
            התחברו כדי לשמור
          </a>
        )}
        <button type="button" onClick={onCancel} disabled={!dirty || saving} className="btn btn-ghost">
          ביטול
        </button>
        <span className="min-w-0 flex-1 text-xs font-semibold leading-snug text-ink-300 sm:ms-auto sm:flex-none" aria-live="polite">
          {saving ? (
            "שומר בשרת…"
          ) : dirty && issues.length > 0 ? (
            <span className="text-amber">{issues[0]}</span>
          ) : dirty ? (
            "יש שינויים שלא נשמרו"
          ) : mode === "member" && hasSavedTeam ? (
            <span className="stamp text-snow">נשמר בחשבון</span>
          ) : (
            <span className="hidden sm:inline">אין שינויים</span>
          )}
        </span>
      </section>
      <p className="text-xs leading-relaxed text-ink-400">
        {mode === "member"
          ? "הקבוצה נשמרת בחשבון ה־Google שלך ונטענת בכל מכשיר. השמירה מאושרת רק אחרי שהשרת בודק את חוקי המשחק ואת חלון ההעברות; ביטול מחזיר לגרסה השמורה האחרונה."
          : "אתם גולשים כאורחים: הקבוצה נשמרת זמנית בלשונית זו בלבד ואינה שמורה לצמיתות. התחברו כדי לשמור אותה בחשבון; הטיוטה תחכה לכם אחרי ההתחברות."}
      </p>
    </>
  );
}
