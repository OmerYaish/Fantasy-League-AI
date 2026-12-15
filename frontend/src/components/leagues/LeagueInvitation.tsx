"use client";

import { useState } from "react";

import { invitationLink } from "@/lib/leagueInvitation";
import type { PrivateLeague } from "@/lib/leaguesSource";

export default function LeagueInvitation({ league }: { league: PrivateLeague }) {
  const [notice, setNotice] = useState<string | null>(null);
  const [manual, setManual] = useState<string | null>(null);
  const code = league.invite_code;
  if (!league.is_admin || !code || league.status !== "active") return null;
  const copy = async (link: boolean) => {
    const value = link ? invitationLink(window.location.origin, code) : code;
    try {
      await navigator.clipboard.writeText(value);
      setManual(null);
      setNotice("הועתק ללוח.");
    } catch {
      setManual(value);
      setNotice("לא ניתן להעתיק אוטומטית. סמנו והעתיקו את הטקסט:");
    }
  };
  return (
    <section className="sheet space-y-3 p-4" aria-label="הזמנת חברים">
      <h3 className="font-bold">הזמנת חברים</h3>
      <p className="text-sm text-ink-300">קוד ההזמנה מוצג למנהל הליגה בלבד.</p>
      <p dir="ltr" className="num break-all text-center text-xl font-bold tracking-widest">{league.invite_code}</p>
      <div className="flex flex-wrap gap-2">
        <button type="button" className="btn btn-ghost flex-1" onClick={() => void copy(false)}>העתקת הקוד</button>
        <button type="button" className="btn btn-primary flex-1" onClick={() => void copy(true)}>העתקת קישור</button>
      </div>
      {notice && <p role="status" className="text-sm text-ink-300">{notice}</p>}
      {manual && <textarea aria-label="טקסט להעתקה" readOnly dir="ltr" value={manual} onFocus={(e) => e.target.select()} className="field break-all" />}
    </section>
  );
}
