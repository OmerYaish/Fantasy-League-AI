"use client";

import { useCallback, useId, useState } from "react";

import Modal from "@/components/ui/Modal";
import { participantsLabel } from "@/lib/leagues";
import { LeagueApiError, leaguesApi, type LeagueDetailsDto, type LeagueMember } from "@/lib/leaguesSource";
import { useLeagueRequest } from "@/lib/useLeagueRequest";

import LeagueErrorNotice from "./LeagueErrorNotice";
import LeagueInvitation from "./LeagueInvitation";
import LeagueRead from "./LeagueRead";
import LeagueStandings from "./LeagueStandings";
import LeagueTypeBadge from "./LeagueTypeBadge";

type Action = { kind: "leave" } | { kind: "remove"; member: LeagueMember };

function MembershipControls({ data, onChanged, onLeft, onExpired, onRevoked }: {
  data: LeagueDetailsDto; onChanged: () => void; onLeft: () => void; onExpired: () => void; onRevoked: () => void;
}) {
  const [action, setAction] = useState<Action | null>(null);
  const request = useLeagueRequest(onExpired);
  const titleId = useId();
  const { league, members } = data;
  const adminMustStay = league.is_admin && league.participant_count > 1;
  const confirm = () => {
    if (!action) return;
    if (action.kind === "leave") void request.run((signal) => leaguesApi.leave(league.id, signal), onLeft);
    else void request.run((signal) => leaguesApi.remove(league.id, action.member.member_id, signal), () => {
      setAction(null);
      onChanged();
    });
  };
  return (
    <div className="space-y-6">
      <LeagueStandings leagueId={league.id} seasonId={league.season_id} onExpired={onExpired} onRevoked={onRevoked}
        memberActions={league.is_admin ? { members, busy: request.busy, onRemove: (member) => setAction({ kind: "remove", member }) } : undefined} />
      <section aria-label="פעולות הליגה" className="space-y-2 border-t border-ink-700 pt-4">
        <button type="button" className="btn btn-ghost" disabled={adminMustStay || request.busy} onClick={() => setAction({ kind: "leave" })}>
          {league.is_admin ? "עזיבה וסגירת הליגה" : "עזיבת הליגה"}
        </button>
        {adminMustStay && <p className="text-sm text-ink-300">מנהל הליגה אינו יכול לעזוב כל עוד יש בה חברים נוספים.</p>}
        {!action && <LeagueErrorNotice error={request.error} />}
      </section>
      {action && (
        <Modal label={action.kind === "remove" ? "אישור הסרת משתתף" : league.is_admin ? "אישור סגירת הליגה" : "אישור עזיבת הליגה"}
          onClose={() => { if (!request.busy) setAction(null); }}>
          <div className="space-y-4 p-5 pt-16" aria-labelledby={titleId} aria-describedby={`${titleId}-description`}>
            <h4 id={titleId} className="font-bold">{action.kind === "remove" ? "אישור הסרת משתתף" : league.is_admin ? "אישור סגירת הליגה" : "אישור עזיבת הליגה"}</h4>
            <p id={`${titleId}-description`} className="break-words text-sm text-ink-300 [overflow-wrap:anywhere]">
              {action.kind === "remove" ? `להסיר את ${action.member.team_name ?? action.member.manager_name ?? "המשתתף"}? לאחר ההסרה לא ניתן להצטרף מחדש לליגה.`
                : league.is_admin ? "העזיבה תסגור את הליגה ותבטל את קוד ההזמנה."
                  : "לאחר העזיבה אפשר להצטרף מחדש באמצעות קוד הזמנה."}
            </p>
            <div className="flex flex-wrap gap-2">
              <button type="button" className="btn btn-primary" disabled={request.busy} onClick={confirm}>{request.busy ? "מבצעים…" : "אישור הפעולה"}</button>
              <button type="button" className="btn btn-ghost" disabled={request.busy} onClick={() => setAction(null)}>ביטול הפעולה</button>
            </div>
            <LeagueErrorNotice error={request.error} />
          </div>
        </Modal>
      )}
    </div>
  );
}

export default function LeagueDetails({ leagueId, seasonId, onChanged, onExit, onExpired, onClose }: {
  leagueId: string; seasonId: number; onChanged: () => void; onExit: (message: string) => void; onExpired: () => void; onClose: () => void;
}) {
  const [revision, setRevision] = useState(0);
  const [notice, setNotice] = useState<string | null>(null);
  const load = useCallback(async (signal: AbortSignal) => {
    const data = await leaguesApi.details(leagueId, signal);
    if (!data || !data.league || data.league.id !== leagueId || data.league.season_id !== seasonId || !Array.isArray(data.members)) {
      throw new LeagueApiError("לא ניתן לאמת את פרטי הליגה שהתבקשה.", null);
    }
    return data;
  }, [leagueId, seasonId]);
  const revoked = useCallback(() => onExit("הליגה או החברות בה אינן זמינות עוד."), [onExit]);
  const left = useCallback(() => onExit("עזבתם את הליגה."), [onExit]);
  const changed = () => {
    setNotice("המשתתף הוסר מהליגה.");
    setRevision((n) => n + 1);
    onChanged();
  };
  return (
    <section aria-label="פרטי הליגה" className="min-w-0 overflow-hidden rounded-md border border-ink-700 bg-ink-850">
      <div className="flex flex-wrap justify-end gap-2 p-3">
        <button type="button" className="btn btn-ghost" onClick={() => { setRevision((n) => n + 1); onChanged(); }}>רענון פרטי הליגה</button>
        <button type="button" className="btn btn-ghost" onClick={onClose}>סגירת פרטי הליגה</button>
      </div>
      {notice && <p role="status" className="notice notice-success mx-4 mb-4">{notice}</p>}
      <LeagueRead key={revision} load={load} onExpired={onExpired} onRevoked={revoked}>
        {(data) => (
          <>
            <header className="band space-y-2 p-4 sm:p-5">
              <h2 className="display break-words text-2xl [overflow-wrap:anywhere]">{data.league.name}</h2>
              <LeagueTypeBadge type={data.league.type} />
              {data.league.description && <p className="break-words text-sm [overflow-wrap:anywhere]">{data.league.description}</p>}
              <p className="text-sm text-ink-300">{participantsLabel(data.league.participant_count)}</p>
            </header>
            <div className="space-y-6 p-3 sm:p-5">
              <LeagueInvitation league={data.league} />
              <MembershipControls data={data} onChanged={changed} onLeft={left} onExpired={onExpired} onRevoked={revoked} />
            </div>
          </>
        )}
      </LeagueRead>
    </section>
  );
}
