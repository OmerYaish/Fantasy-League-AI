import Icon from "@/components/ui/Icon";

import { SLOT_ART, SLOT_WIDTH } from "./PlayerCard";

/**
 * An empty shirt (original drawing): set-in sleeves, a V collar and a soft fold down the body, filled
 * with a cool translucent white so it reads as a place on the pitch waiting for a player.
 */
function EmptyShirt() {
  return (
    <svg viewBox="0 0 60 72" aria-hidden className="h-full w-full overflow-visible">
      <defs>
        <linearGradient id="shirt-fill" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#e6efff" stopOpacity="0.34" />
          <stop offset="1" stopColor="#e6efff" stopOpacity="0.12" />
        </linearGradient>
        <linearGradient id="shirt-edge" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#ffffff" stopOpacity="0.7" />
          <stop offset="1" stopColor="#ffffff" stopOpacity="0.25" />
        </linearGradient>
      </defs>
      {/* ground shadow */}
      <ellipse cx="30" cy="69" rx="17" ry="2.6" fill="#000" opacity="0.35" />
      {/* body and sleeves */}
      <path
        d="M22 14.5 30 19l8-4.5 13.5 5.5 5 14.5-8.5 3.5-2.5-6.5V66.5H15.5V35.5L13 42l-8.5-3.5 5-14.5z"
        fill="url(#shirt-fill)"
        stroke="url(#shirt-edge)"
        strokeWidth="1.3"
        strokeLinejoin="round"
      />
      {/* collar */}
      <path d="M22 14.5 30 24l8-9.5" fill="none" stroke="#ffffff" strokeOpacity="0.55" strokeWidth="1.3" strokeLinejoin="round" />
      {/* sleeve seams */}
      <path d="M15.5 35.5 15 22.5M44.5 35.5 45 22.5" fill="none" stroke="#ffffff" strokeOpacity="0.2" strokeWidth="1" />
    </svg>
  );
}

/** An open slot: an empty shirt with an add button on its chest and the position below. `optional` marks an extra place the formation allows. */
export default function EmptySlot({
  label,
  optional = false,
  disabled = false,
  showLabel = true,
  onAdd,
}: {
  label: string;
  /** The bench prints positions above its slots, so it hides this one. */
  showLabel?: boolean;
  optional?: boolean;
  disabled?: boolean; // squad locked: the slot is shown but cannot be filled
  onAdd: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onAdd}
      disabled={disabled}
      aria-label={`הוספת ${label}${optional ? " (אופציונלי)" : ""}`}
      className={`group flex ${SLOT_WIDTH} flex-col items-center disabled:cursor-not-allowed disabled:opacity-40 ${optional ? "opacity-55 hover:opacity-100" : ""}`}
    >
      <span className={`relative aspect-[5/6] ${SLOT_ART.shirt} transition-transform duration-200 ease-out group-hover:-translate-y-0.5`}>
        <EmptyShirt />
        <span className="absolute left-1/2 top-[56%] flex h-7 w-7 -translate-x-1/2 -translate-y-1/2 items-center justify-center rounded-full bg-royal-600 text-white shadow-[0_3px_10px_-2px_rgba(0,0,0,0.65)] ring-[1.5px] ring-white/85 transition-[transform,background-color] group-hover:scale-110 group-hover:bg-royal-500 group-disabled:bg-ink-600 sm:h-8 sm:w-8">
          <Icon name="plus" className="h-4 w-4" />
        </span>
      </span>
      {showLabel && (
        <span className="mt-1 text-xs font-bold leading-tight text-white/85 [text-shadow:0_1px_3px_rgba(0,0,0,0.85)] sm:text-xs">{label}</span>
      )}
    </button>
  );
}
