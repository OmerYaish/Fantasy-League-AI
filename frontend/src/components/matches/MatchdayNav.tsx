import Icon from "@/components/ui/Icon";
import type { Round } from "@/lib/types";

const arrowClass = "btn btn-ghost h-11 w-11 shrink-0 rounded-full p-0";

/** Matchday selector: previous/next arrows (RTL: previous on the right) over a strip of numbered matchdays. Played matchdays recede. */
export default function MatchdayNav({
  rounds,
  selectedId,
  currentId,
  dateRange,
  summary,
  finishedIds,
  onSelect,
}: {
  rounds: Round[];
  selectedId: number;
  currentId: number;
  dateRange: string | null;
  summary: string;
  /** Matchdays whose every match has finished: stamped as played. */
  finishedIds?: Set<number>;
  onSelect: (roundId: number) => void;
}) {
  const position = rounds.findIndex((r) => r.id === selectedId);
  const selected = rounds[position];
  const prev = position > 0 ? rounds[position - 1] : undefined;
  const next = position >= 0 && position < rounds.length - 1 ? rounds[position + 1] : undefined;

  return (
    <nav aria-label="בחירת מחזור" className="space-y-3">
      <div className="flex items-center gap-3">
        <button type="button" className={arrowClass} disabled={!prev} onClick={() => prev && onSelect(prev.id)} aria-label="המחזור הקודם">
          <Icon name="back" className="h-5 w-5" />
        </button>
        <div className="min-w-0 flex-1 text-center">
          <h2 className="text-2xl font-extrabold">
            מחזור <span className="num">{selected?.index ?? "—"}</span>
            <span className="ms-2 text-base font-semibold text-ink-300">
              מתוך <span className="num">{rounds.length}</span>
            </span>
          </h2>
          <p className="mt-1 flex flex-wrap items-center justify-center gap-x-2 text-sm text-ink-300">
            {dateRange && <span className="num font-semibold text-snow">{dateRange}</span>}
            {dateRange && <span aria-hidden className="text-ink-500">·</span>}
            <span>{summary}</span>
            {selectedId === currentId && (
              <>
                <span aria-hidden className="text-ink-500">·</span>
                <span className="font-semibold text-spark-hi">המחזור הנוכחי</span>
              </>
            )}
          </p>
        </div>
        <button type="button" className={arrowClass} disabled={!next} onClick={() => next && onSelect(next.id)} aria-label="המחזור הבא">
          <Icon name="back" className="h-5 w-5 rotate-180" />
        </button>
      </div>
      <ol className="grid grid-cols-8 border-b border-ink-700">
        {rounds.map((r) => {
          const isSelected = r.id === selectedId;
          const isCurrent = r.id === currentId;
          const done = finishedIds?.has(r.id) ?? false;
          return (
            <li key={r.id}>
              <button
                type="button"
                onClick={() => onSelect(r.id)}
                aria-current={isSelected ? "true" : undefined}
                aria-label={`מחזור ${r.index ?? ""}${isCurrent ? " (המחזור הנוכחי)" : ""}${done ? " (הסתיים)" : ""}`}
                className={`num relative flex h-12 w-full flex-col items-center justify-center text-lg font-bold transition-colors ${
                  isSelected ? "text-snow" : done ? "text-ink-400 hover:text-snow" : "text-ink-200 hover:text-snow"
                }`}
              >
                {r.index ?? "?"}
                {isCurrent && !isSelected && <span aria-hidden className="absolute bottom-1.5 h-1 w-1 rounded-full bg-spark" />}
                {isSelected && <span aria-hidden className="absolute inset-x-2 -bottom-px h-[3px] rounded-full bg-spark" />}
              </button>
            </li>
          );
        })}
      </ol>
    </nav>
  );
}
