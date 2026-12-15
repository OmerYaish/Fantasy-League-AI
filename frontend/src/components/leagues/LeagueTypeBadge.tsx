import { LEAGUE_TYPE_LABEL, type LeagueType } from "@/lib/leagues";

export function LockIcon({ className = "h-3.5 w-3.5" }: { className?: string }) {
  return (
    <svg viewBox="0 0 20 20" aria-hidden className={className} fill="none" stroke="currentColor" strokeWidth="1.8">
      <rect x="4" y="9" width="12" height="8" rx="2" />
      <path d="M7 9V6.5a3 3 0 0 1 6 0V9" />
    </svg>
  );
}

export default function LeagueTypeBadge({ type }: { type: LeagueType }) {
  return (
    <span
      className="tag text-snow-dim"
    >
      <LockIcon />
      {LEAGUE_TYPE_LABEL[type]}
    </span>
  );
}
