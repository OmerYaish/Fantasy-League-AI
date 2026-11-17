/** An open slot drawn as an empty shirt. `optional` marks an extra place the formation rules allow. */
export default function EmptySlot({
  label,
  optional = false,
  disabled = false,
  onAdd,
}: {
  label: string;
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
      className={`group flex w-[3.75rem] flex-col items-center rounded-xl disabled:cursor-not-allowed disabled:opacity-40 focus:outline-none focus-visible:ring-2 focus-visible:ring-royal-400 sm:w-[5.25rem] ${
        optional ? "opacity-55 hover:opacity-100" : ""
      }`}
    >
      <span className="relative flex h-12 w-12 items-center justify-center">
        <svg viewBox="0 0 48 48" aria-hidden className="absolute inset-0 h-full w-full">
          <path
            d="M16 6 6 11l3.5 9H13v22h22V20h3.5L42 11 32 6c-1.2 3.2-4.4 5.2-8 5.2S17.2 9.2 16 6z"
            className={`transition-colors ${optional ? "fill-white/5 stroke-white/40" : "fill-white/10 stroke-white/70 group-hover:fill-royal-500/30"}`}
            strokeWidth="1.5"
            strokeDasharray={optional ? "3 3" : undefined}
          />
        </svg>
        <span className="relative mt-1 flex h-5 w-5 items-center justify-center rounded-full bg-white text-sm font-bold leading-none text-navy-950">+</span>
      </span>
      <span className="mt-1 rounded-md bg-navy-950/75 px-1.5 py-0.5 text-[11px] font-medium text-slate-200 sm:text-xs">{label}</span>
    </button>
  );
}
