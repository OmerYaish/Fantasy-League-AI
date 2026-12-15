"use client";

import { useId, useRef, useState } from "react";

import { EMPTY_DRAFT, normalizeText, validateLeagueDraft } from "@/lib/leagues";
import { leaguesApi, type PrivateLeague } from "@/lib/leaguesSource";
import { useLeagueRequest } from "@/lib/useLeagueRequest";

import LeagueErrorNotice from "./LeagueErrorNotice";

export default function CreateLeagueForm({ onCreated, onClose, onExpired }: {
  onCreated: (league: PrivateLeague) => void; onClose: () => void; onExpired: () => void;
}) {
  const [draft, setDraft] = useState(EMPTY_DRAFT);
  const [submitted, setSubmitted] = useState(false);
  const intent = useRef<{ payload: string; key: string } | null>(null);
  const request = useLeagueRequest(onExpired);
  const nameId = useId();
  const descriptionId = useId();
  const errors = validateLeagueDraft(draft);
  const submit = (event: React.FormEvent) => {
    event.preventDefault();
    setSubmitted(true);
    if (Object.keys(errors).length || request.busy) return;
    const payload = JSON.stringify([normalizeText(draft.name), normalizeText(draft.description)]);
    if (intent.current?.payload !== payload) intent.current = { payload, key: crypto.randomUUID() };
    const key = intent.current.key;
    void request.run((signal) => leaguesApi.create(draft.name, draft.description, key, signal), ({ league }) => onCreated(league));
  };
  return (
    <form onSubmit={submit} noValidate aria-labelledby="create-league-title" className="sheet space-y-4 p-4 sm:p-5">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h2 id="create-league-title" className="display text-xl">יצירת ליגה פרטית</h2>
          <p className="mt-1 text-sm text-ink-300">קבוצה אחת לעונה, תחרות מול חברים בכל הליגות שלכם.</p>
        </div>
        <button type="button" className="btn btn-ghost" onClick={onClose} disabled={request.busy}>סגירה</button>
      </div>
      <fieldset disabled={request.busy} className="min-w-0 space-y-4">
        <div>
          <label htmlFor={nameId} className="mb-1 block text-sm font-bold">שם הליגה</label>
          <input id={nameId} value={draft.name} maxLength={400} autoComplete="off" className="field" placeholder="ליגת החברים"
            onChange={(e) => setDraft({ ...draft, name: e.target.value })}
            aria-invalid={submitted && Boolean(errors.name)} aria-describedby={submitted && errors.name ? `${nameId}-error` : undefined} />
          {submitted && errors.name && <p id={`${nameId}-error`} className="mt-1 text-sm text-foul">{errors.name}</p>}
        </div>
        <div>
          <label htmlFor={descriptionId} className="mb-1 block text-sm font-bold">תיאור (לא חובה)</label>
          <textarea id={descriptionId} value={draft.description} maxLength={2000} rows={3} className="field resize-none"
            onChange={(e) => setDraft({ ...draft, description: e.target.value })}
            aria-invalid={submitted && Boolean(errors.description)} aria-describedby={submitted && errors.description ? `${descriptionId}-error` : undefined} />
          {submitted && errors.description && <p id={`${descriptionId}-error`} className="mt-1 text-sm text-foul">{errors.description}</p>}
        </div>
        <p className="text-xs text-ink-300">שם: 3–40 תווים · תיאור: עד 200 תווים. ההצטרפות באמצעות הזמנה בלבד.</p>
        <button type="submit" className="btn btn-primary w-full">{request.busy ? "יוצרים ליגה…" : request.error ? "ניסיון יצירה נוסף" : "יצירת הליגה"}</button>
      </fieldset>
      <LeagueErrorNotice error={request.error} />
    </form>
  );
}
