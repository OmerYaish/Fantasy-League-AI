"use client";

import { useLeagueInvitation } from "@/lib/useLeagueInvitation";

export default function LeagueInvitationBanner({ saved }: { saved: boolean }) {
  const invitation = useLeagueInvitation();
  if (invitation.error) return <p role="alert" className="notice notice-error">{invitation.error}</p>;
  if (!invitation.code) return null;
  return (
    <aside className="notice notice-warn block space-y-2" aria-label="הזמנה לליגה">
      <p>{saved ? "הקבוצה שמורה. אפשר לחזור להזמנה ולהצטרף לליגה." : "ההזמנה לליגה נשמרה בדפדפן. התחברו ושמרו קבוצה, ואז חזרו להזמנה."}</p>
      <a href="/leagues" className="btn btn-ghost">{saved ? "חזרה להזמנה לליגה" : "פרטי ההזמנה"}</a>
    </aside>
  );
}
