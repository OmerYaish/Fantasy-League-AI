"use client";

import { useState } from "react";

import type { Team } from "@/lib/types";

/** Club crest on a white disc; the club's initial when Sport5 has no logo or it fails to load. */
export default function ClubBadge({ team, size = 40 }: { team: Team | undefined; size?: number }) {
  const [failed, setFailed] = useState(false);
  const style = { width: size, height: size };
  if (!team?.logo_url || failed) {
    return (
      <span
        aria-hidden
        style={style}
        className="flex shrink-0 items-center justify-center rounded-full bg-white/10 text-sm font-bold text-white/70 ring-1 ring-white/15"
      >
        {team?.name?.trim().charAt(0) ?? "?"}
      </span>
    );
  }
  return (
    // eslint-disable-next-line @next/next/no-img-element
    <img
      src={team.logo_url}
      alt=""
      style={{ ...style, padding: Math.max(2, Math.round(size * 0.12)) }}
      onError={() => setFailed(true)}
      className="shrink-0 rounded-full bg-white object-contain shadow-md shadow-black/40 ring-1 ring-white/20"
    />
  );
}
