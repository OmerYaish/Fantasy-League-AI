import { LEAGUE_TYPE_LABEL, type LeagueType } from "@/lib/leagues";

export function LockIcon({ className = "h-3.5 w-3.5" }: { className?: string }) {
  return (
    <svg viewBox="0 0 20 20" aria-hidden className={className} fill="none" stroke="currentColor" strokeWidth="1.8">
      <rect x="4" y="9" width="12" height="8" rx="2" />
      <path d="M7 9V6.5a3 3 0 0 1 6 0V9" />
    </svg>
  );
}

export function GlobeIcon({ className = "h-3.5 w-3.5" }: { className?: string }) {
  return (
    <svg viewBox="0 0 20 20" aria-hidden className={className} fill="none" stroke="currentColor" strokeWidth="1.8">
      <circle cx="10" cy="10" r="7" />
      <path d="M3 10h14M10 3c2 2.2 2.8 4.5 2.8 7S12 14.8 10 17M10 3C8 5.2 7.2 7.5 7.2 10S8 14.8 10 17" />
    </svg>
  );
}

export default function LeagueTypeBadge({ type }: { type: LeagueType }) {
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-semibold ${
        type === "private" ? "bg-gold/15 text-gold" : "bg-accent/15 text-accent"
      }`}
    >
      {type === "private" ? <LockIcon /> : <GlobeIcon />}
      {LEAGUE_TYPE_LABEL[type]}
    </span>
  );
}
