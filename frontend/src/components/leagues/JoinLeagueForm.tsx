"use client";

import { useId, useState } from "react";

import Icon from "@/components/ui/Icon";
import { CODE_MAX, CODE_MIN, normalizeInviteCode, validateInviteCode } from "@/lib/leagues";

type Result = { kind: "error"; message: string } | { kind: "format-ok"; code: string } | null;

/**
 * Invitation-code entry. Only the shape of the input is checked locally: no code is looked up,
 * and no membership is created, because leagues are not stored anywhere yet.
 */
export default function JoinLeagueForm({ onClose }: { onClose: () => void }) {
  const [value, setValue] = useState("");
  const [result, setResult] = useState<Result>(null);
  const ids = { input: useId(), message: useId(), help: useId() };

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    const error = validateInviteCode(value);
    setResult(error ? { kind: "error", message: error } : { kind: "format-ok", code: normalizeInviteCode(value) });
  };

  return (
    <form onSubmit={submit} noValidate className="sheet anim-fade space-y-4 p-4 sm:p-5" aria-labelledby="join-league-title">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h2 id="join-league-title" className="display text-xl">הצטרפות לליגה</h2>
          <p className="mt-1 text-sm text-ink-300">הזינו את קוד ההזמנה שקיבלתם ממנהל הליגה.</p>
        </div>
        <button type="button" onClick={onClose} className="btn btn-ghost min-h-9 px-3 py-1 text-sm">
          <Icon name="close" className="h-4 w-4" />
          סגירה
        </button>
      </div>

      <div>
        <label htmlFor={ids.input} className="mb-1.5 block text-sm font-bold">
          קוד הזמנה
        </label>
        <input
          id={ids.input}
          value={value}
          onChange={(e) => {
            setValue(e.target.value);
            setResult(null);
          }}
          dir="ltr"
          inputMode="text"
          autoCapitalize="characters"
          autoComplete="off"
          spellCheck={false}
          maxLength={32}
          placeholder="ABC123"
          aria-invalid={result?.kind === "error"}
          aria-describedby={`${ids.help}${result ? ` ${ids.message}` : ""}`}
          className={`field num min-h-14 text-center text-2xl font-bold uppercase tracking-[0.3em] placeholder:tracking-[0.3em] ${result?.kind === "error" ? "border-foul" : ""}`}
        />
        <p id={ids.help} className="mt-1.5 text-xs text-ink-400">
          אותיות באנגלית וספרות, <span className="tabular-nums">{CODE_MIN}</span>–<span className="tabular-nums">{CODE_MAX}</span> תווים. רווחים ומקפים אינם נחשבים.
        </p>
      </div>

      {result?.kind === "error" && (
        <p id={ids.message} role="alert" className="notice notice-error font-semibold">
          {result.message}
        </p>
      )}
      {result?.kind === "format-ok" && (
        <div id={ids.message} role="status" className="notice notice-warn block">
          <p className="font-bold">
            הקלט תקין מבחינת הפורמט: <span dir="ltr" className="num tracking-widest">{result.code}</span>
          </p>
          <p className="mt-1 text-xs opacity-85">
            הקוד לא נבדק ולא בוצעה הצטרפות. אימות קודים והצטרפות לליגות יתאפשרו לאחר הוספת חשבונות משתמש ושמירת ליגות בשרת.
          </p>
        </div>
      )}

      <button type="submit" className="btn btn-primary w-full">
        בדיקת הקלט
      </button>
    </form>
  );
}
