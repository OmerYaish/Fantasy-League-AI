"use client";

import { useId, useState } from "react";

import { normalizeInviteCode, validateInviteCode } from "@/lib/leagues";
import { leaguesApi, type PrivateLeague } from "@/lib/leaguesSource";
import { useLeagueRequest } from "@/lib/useLeagueRequest";

import LeagueErrorNotice from "./LeagueErrorNotice";

export default function JoinLeagueForm({ initialCode, remember, onJoined, onClose, onExpired }: {
  initialCode: string | null; remember: (code: string) => string;
  onJoined: (league: PrivateLeague, code: string) => void; onClose: () => void; onExpired: () => void;
}) {
  const [value, setValue] = useState(initialCode ?? "");
  const [validation, setValidation] = useState<string | null>(null);
  const [storageError, setStorageError] = useState(false);
  const request = useLeagueRequest(onExpired);
  const id = useId();
  const submit = (event: React.FormEvent) => {
    event.preventDefault();
    const error = validateInviteCode(value);
    setValidation(error);
    if (error || request.busy) return;
    try {
      remember(value);
      setStorageError(false);
    } catch {
      setStorageError(true);
    }
    const code = normalizeInviteCode(value);
    void request.run((signal) => leaguesApi.join(code, signal), ({ league }) => onJoined(league, code));
  };
  return (
    <form onSubmit={submit} noValidate aria-labelledby="join-league-title" className="sheet space-y-4 p-4 sm:p-5">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h2 id="join-league-title" className="display text-xl">הצטרפות לליגה</h2>
          <p className="mt-1 text-sm text-ink-300">ההצטרפות מתבצעת רק לאחר אישור שלכם.</p>
        </div>
        <button type="button" className="btn btn-ghost" onClick={onClose} disabled={request.busy}>סגירה</button>
      </div>
      <div>
        <label htmlFor={id} className="mb-1 block text-sm font-bold">קוד הזמנה</label>
        <input id={id} value={value} onChange={(e) => { setValue(e.target.value); setValidation(null); }} disabled={request.busy}
          dir="ltr" autoComplete="off" autoCapitalize="characters" spellCheck={false} maxLength={100}
          className="field num min-h-12 text-center text-lg font-bold uppercase tracking-widest" placeholder="AB12CD34EF56"
          aria-invalid={Boolean(validation)} aria-describedby={`${id}-help${validation ? ` ${id}-error` : ""}`} />
        <p id={`${id}-help`} className="mt-1 text-xs text-ink-300">12 תווים. רווחים ומקפים אינם נחשבים; האותיות I, L, O, U אינן בשימוש.</p>
        {validation && <p id={`${id}-error`} role="alert" className="mt-1 text-sm text-foul">{validation}</p>}
      </div>
      {storageError && <p role="alert" className="notice notice-warn">לא ניתן לשמור את ההזמנה בדפדפן. לפני מעבר לבניית קבוצה, העתיקו את הקוד כדי להזין אותו שוב.</p>}
      <LeagueErrorNotice error={request.error} />
      <button type="submit" disabled={request.busy} className="btn btn-primary w-full">{request.busy ? "מצטרפים…" : request.error ? "ניסיון הצטרפות נוסף" : "אישור הצטרפות"}</button>
    </form>
  );
}
