import Link from "next/link";

import { loginPageHref } from "@/lib/auth";
import type { LeagueApiError } from "@/lib/leaguesSource";

export default function LeagueErrorNotice({ error }: { error: LeagueApiError | null }) {
  if (!error) return null;
  return (
    <div role="alert" className="notice notice-error block space-y-2">
      <p>{error.message}</p>
      {error.code === "team_required" && <Link href="/" className="btn btn-ghost">בניית קבוצה ושמירה</Link>}
      {error.status === 401 && <a href={loginPageHref("/leagues")} className="font-bold underline">התחברות מחדש</a>}
    </div>
  );
}
