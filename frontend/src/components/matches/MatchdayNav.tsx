import type { Round } from "@/lib/types";

function Chevron({ dir }: { dir: "right" | "left" }) {
  return (
    <svg viewBox="0 0 20 20" aria-hidden className="h-5 w-5">
      <path
        d={dir === "right" ? "M7.5 4.5 13 10l-5.5 5.5" : "M12.5 4.5 7 10l5.5 5.5"}
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

const arrowClass =
  "flex h-11 w-11 shrink-0 items-center justify-center rounded-2xl bg-white/5 text-white ring-1 ring-white/10 transition-colors hover:bg-white/10 disabled:cursor-not-allowed disabled:opacity-30";

/** Matchday switcher: previous/next arrows (RTL: previous on the right) and one tab per matchday. */
export default function MatchdayNav({
  rounds,
  selectedId,
  currentId,
  dateRange,
  summary,
  onSelect,
}: {
  rounds: Round[];
  selectedId: number;
  currentId: number;
  dateRange: string | null;
  summary: string;
  onSelect: (roundId: number) => void;
}) {
  const position = rounds.findIndex((r) => r.id === selectedId);
  const selected = rounds[position];
  const prev = position > 0 ? rounds[position - 1] : undefined;
  const next = position >= 0 && position < rounds.length - 1 ? rounds[position + 1] : undefined;

  return (
    <nav aria-label="בחירת מחזור" className="panel overflow-hidden rounded-3xl">
      <div className="flex items-center gap-3 bg-gradient-to-bl from-royal-600/35 via-transparent to-transparent p-3 sm:p-4">
        <button type="button" className={arrowClass} disabled={!prev} onClick={() => prev && onSelect(prev.id)} aria-label="המחזור הקודם">
          <Chevron dir="right" />
        </button>
        <div className="min-w-0 flex-1 text-center">
          <p className="text-xs font-semibold text-royal-400">ליגת האלופות · שלב הליגה</p>
          <h2 className="mt-0.5 text-2xl font-extrabold leading-tight sm:text-3xl">
            מחזור <span className="tabular-nums">{selected?.index ?? "—"}</span>
            <span className="ms-1 text-base font-semibold text-slate-400">
              / <span className="tabular-nums">{rounds.length}</span>
            </span>
          </h2>
          <p className="mt-1 flex flex-wrap items-center justify-center gap-x-2 gap-y-1 text-xs text-slate-300 sm:text-sm">
            {dateRange && <span className="rounded-full bg-white/10 px-2 py-0.5 font-semibold tabular-nums text-white">{dateRange}</span>}
            <span>{summary}</span>
            {selectedId === currentId && (
              <span className="rounded-full bg-accent/15 px-2 py-0.5 text-[11px] font-bold text-accent">המחזור הנוכחי</span>
            )}
          </p>
        </div>
        <button type="button" className={arrowClass} disabled={!next} onClick={() => next && onSelect(next.id)} aria-label="המחזור הבא">
          <Chevron dir="left" />
        </button>
      </div>
      <ol className="grid grid-cols-8 gap-1.5 border-t border-white/10 p-2 sm:gap-2 sm:p-3">
        {rounds.map((r) => {
          const isSelected = r.id === selectedId;
          const isCurrent = r.id === currentId;
          return (
            <li key={r.id}>
              <button
                type="button"
                onClick={() => onSelect(r.id)}
                aria-current={isSelected ? "true" : undefined}
                aria-label={`מחזור ${r.index ?? ""}${isCurrent ? " (המחזור הנוכחי)" : ""}`}
                className={`relative flex h-11 w-full items-center justify-center rounded-xl text-sm font-bold tabular-nums transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-royal-400 ${
                  isSelected
                    ? "bg-royal-500 text-white shadow-lg shadow-royal-600/40"
                    : "bg-white/[0.04] text-slate-300 ring-1 ring-white/10 hover:bg-white/10 hover:text-white"
                }`}
              >
                {r.index ?? "?"}
                {isCurrent && (
                  <span aria-hidden className={`absolute top-1.5 end-1.5 h-1.5 w-1.5 rounded-full ${isSelected ? "bg-white" : "bg-accent"}`} />
                )}
              </button>
            </li>
          );
        })}
      </ol>
    </nav>
  );
}
