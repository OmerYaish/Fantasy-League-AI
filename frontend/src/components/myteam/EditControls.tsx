import Icon from "@/components/ui/Icon";

/** Validation feedback plus the local save / cancel bar, which stays in reach while the squad scrolls. */
export default function EditControls({
  issues,
  dirty,
  everSaved,
  locked,
  onSave,
  onCancel,
}: {
  issues: string[];
  dirty: boolean;
  everSaved: boolean;
  locked: boolean;
  onSave: () => void;
  onCancel: () => void;
}) {
  const canSave = !locked && dirty && issues.length === 0;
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
        className={`${dirty ? "sticky bottom-[calc(3.5rem+1px+env(safe-area-inset-bottom))] z-20 border-ink-500 shadow-[0_-10px_28px_-12px_rgba(0,0,0,0.9)] lg:bottom-4" : "border-ink-700"} flex items-center gap-2 rounded-md border bg-ink-900 p-2.5`}
      >
        <button type="button" onClick={onSave} disabled={!canSave} className="btn btn-primary shrink-0 px-5 sm:px-8">
          שמירה מקומית
        </button>
        <button type="button" onClick={onCancel} disabled={!dirty} className="btn btn-ghost">
          ביטול
        </button>
        <span className="min-w-0 flex-1 text-xs font-semibold leading-snug text-ink-300 sm:ms-auto sm:flex-none" aria-live="polite">
          {dirty && issues.length > 0 ? (
            <span className="text-amber">{issues[0]}</span>
          ) : dirty ? (
            "יש שינויים שלא נשמרו"
          ) : everSaved ? (
            <span className="stamp text-snow">נשמר מקומית</span>
          ) : (
            <span className="hidden sm:inline">אין שינויים</span>
          )}
        </span>
      </section>
      <p className="text-xs leading-relaxed text-ink-400">
        השמירה מקומית בלבד: הקבוצה נשמרת בדף זה, לא נשלחת לשרת, אינה משויכת לחשבון ואינה הגשה רשמית. רענון הדף ימחק אותה.
      </p>
    </>
  );
}
