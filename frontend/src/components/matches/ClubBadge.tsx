"use client";

import { useState } from "react";

import type { Team } from "@/lib/types";

/** Club crest shown directly on the card; the club's initial as plain type when Sport5 has no logo. */
export default function ClubBadge({ team, size = 40 }: { team: Team | undefined; size?: number }) {
  const [failed, setFailed] = useState(false);
  const style = { width: size, height: size };
  if (!team?.logo_url || failed) {
    return (
      <span aria-hidden style={{ ...style, fontSize: Math.max(10, Math.round(size * 0.5)) }} className="flex shrink-0 items-center justify-center font-extrabold text-snow/70">
        {team?.name?.trim().charAt(0) ?? "?"}
      </span>
    );
  }
  return (
    // eslint-disable-next-line @next/next/no-img-element
    <img src={team.logo_url} alt="" style={style} onError={() => setFailed(true)} className="shrink-0 object-contain drop-shadow-[0_2px_4px_rgba(0,0,0,0.5)]" />
  );
}
