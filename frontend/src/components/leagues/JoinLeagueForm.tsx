"use client";

import { useId, useState } from "react";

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
    <form onSubmit={submit} noValidate className="panel space-y-4 rounded-3xl p-4 sm:p-5" aria-labelledby="join-league-title">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h2 id="join-league-title" className="text-xl font-extrabold">הצטרפות לליגה</h2>
          <p className="mt-0.5 text-xs text-slate-400">הזינו את קוד ההזמנה שקיבלתם ממנהל הליגה.</p>
        </div>
        <button type="button" onClick={onClose} className="rounded-xl px-3 py-1.5 text-sm text-slate-300 hover:bg-white/10">
          סגירה ✕
        </button>
      </div>

      <div>
        <label htmlFor={ids.input} className="mb-1 block text-sm font-semibold">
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
          className={`w-full rounded-xl bg-navy-950/70 px-3 py-3 text-center font-mono text-lg font-bold uppercase tracking-[0.3em] text-white ring-1 placeholder:text-slate-600 placeholder:tracking-[0.3em] focus:outline-none focus:ring-2 focus:ring-royal-400 ${
            result?.kind === "error" ? "ring-rose-400/70" : "ring-white/10"
          }`}
        />
        <p id={ids.help} className="mt-1 text-xs text-slate-500">
          אותיות באנגלית וספרות, <span className="tabular-nums">{CODE_MIN}</span>–<span className="tabular-nums">{CODE_MAX}</span> תווים. רווחים ומקפים אינם נחשבים.
        </p>
      </div>

      {result?.kind === "error" && (
        <p id={ids.message} role="alert" className="rounded-xl bg-rose-500/15 px-3 py-2 text-sm font-semibold text-rose-100">
          {result.message}
        </p>
      )}
      {result?.kind === "format-ok" && (
        <div id={ids.message} role="status" className="rounded-xl bg-amber-400/10 p-3 text-sm text-amber-100 ring-1 ring-amber-300/25">
          <p className="font-bold">
            הקלט תקין מבחינת הפורמט: <span dir="ltr" className="font-mono tracking-widest">{result.code}</span>
          </p>
          <p className="mt-0.5 text-xs text-amber-100/80">
            הקוד לא נבדק ולא בוצעה הצטרפות. אימות קודים והצטרפות לליגות יתאפשרו לאחר הוספת חשבונות משתמש ושמירת ליגות בשרת.
          </p>
        </div>
      )}

      <button type="submit" className="w-full rounded-xl bg-royal-500 py-3 text-sm font-bold text-white shadow-lg shadow-royal-600/30 hover:bg-royal-400">
        בדיקת הקלט
      </button>
    </form>
  );
}
