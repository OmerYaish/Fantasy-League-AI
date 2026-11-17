/** Validation feedback plus local save / cancel. Saves stay in this page only. */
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
    <section aria-label="פעולות עריכה" className="panel space-y-3 rounded-3xl p-3 sm:p-4">
      {issues.length > 0 ? (
        <div className="rounded-2xl bg-amber-400/10 p-3 ring-1 ring-amber-300/25">
          <p className="mb-1 text-sm font-bold text-amber-200">כדי לשמור יש להשלים:</p>
          <ul className="list-disc space-y-0.5 ps-5 text-sm text-amber-100/90">
            {issues.map((issue) => (
              <li key={issue}>{issue}</li>
            ))}
          </ul>
        </div>
      ) : (
        dirty && <p className="rounded-2xl bg-accent/10 px-3 py-2 text-sm font-semibold text-accent ring-1 ring-accent/25">הקבוצה תקינה ומוכנה לשמירה.</p>
      )}
      <div className="flex flex-wrap items-center gap-2">
        <button
          type="button"
          onClick={onSave}
          disabled={!canSave}
          className="rounded-xl bg-royal-500 px-5 py-2.5 text-sm font-bold text-white shadow-md shadow-royal-600/30 hover:bg-royal-400 disabled:cursor-not-allowed disabled:bg-royal-500/30 disabled:text-white/50 disabled:shadow-none"
        >
          שמירה מקומית
        </button>
        <button
          type="button"
          onClick={onCancel}
          disabled={!dirty}
          className="rounded-xl bg-white/5 px-4 py-2.5 text-sm font-semibold ring-1 ring-white/10 hover:bg-white/10 disabled:cursor-not-allowed disabled:opacity-40"
        >
          ביטול שינויים
        </button>
        <span className="text-xs text-slate-400">
          {dirty ? "יש שינויים שלא נשמרו." : everSaved ? "הקבוצה נשמרה מקומית." : "אין שינויים."}
        </span>
      </div>
      <p className="text-[11px] text-slate-500">
        השמירה מקומית בלבד: הקבוצה נשמרת בדף זה, לא נשלחת לשרת, אינה משויכת לחשבון ואינה הגשה רשמית. רענון הדף ימחק אותה.
      </p>
    </section>
  );
}
