import Icon from "@/components/ui/Icon";
import { formatPrice, POSITION_LABEL } from "@/lib/format";
import { POSITIONS, type Player, type Position, type Team } from "@/lib/types";

export interface PlayerFilterValues {
  search: string;
  position: Position | "";
  teamId: number | "";
  minPrice: number | "";
  maxPrice: number | "";
}

export const EMPTY_FILTERS: PlayerFilterValues = { search: "", position: "", teamId: "", minPrice: "", maxPrice: "" };

/** Players matching the filters, always ordered by price, highest first (ties by id, for a stable order). */
export function filterPlayers(players: Player[], f: PlayerFilterValues): Player[] {
  const query = f.search.trim().toLocaleLowerCase("he");
  return players
    .filter((p) => !query || (p.name ?? "").toLocaleLowerCase("he").includes(query))
    .filter((p) => !f.position || p.position === f.position)
    .filter((p) => f.teamId === "" || p.team_id === f.teamId)
    .filter((p) => f.minPrice === "" || (p.price !== null && p.price >= f.minPrice))
    .filter((p) => f.maxPrice === "" || (p.price !== null && p.price <= f.maxPrice))
    .sort((a, b) => (b.price ?? -1) - (a.price ?? -1) || a.id - b.id);
}

const label = "mb-1 block text-xs font-bold text-ink-300";

export default function PlayerFilters({
  values,
  onChange,
  teams,
  prices,
}: {
  values: PlayerFilterValues;
  onChange: (values: PlayerFilterValues) => void;
  teams: Team[];
  prices: number[]; // distinct prices, ascending
}) {
  const set = <K extends keyof PlayerFilterValues>(key: K, value: PlayerFilterValues[K]) => onChange({ ...values, [key]: value });
  return (
    <div className="grid grid-cols-2 gap-x-2 gap-y-2.5">
      <label className="relative col-span-2">
        <span className="sr-only">חיפוש לפי שם</span>
        <Icon name="search" className="pointer-events-none absolute start-3 top-1/2 h-4 w-4 -translate-y-1/2 text-ink-400" />
        <input type="search" value={values.search} onChange={(e) => set("search", e.target.value)} placeholder="חיפוש שחקן לפי שם" className="field ps-9" />
      </label>
      <label>
        <span className={label}>עמדה</span>
        <select value={values.position} onChange={(e) => set("position", e.target.value as Position | "")} className="field">
          <option value="">כל העמדות</option>
          {POSITIONS.map((p) => (
            <option key={p} value={p}>
              {POSITION_LABEL[p]}
            </option>
          ))}
        </select>
      </label>
      <label>
        <span className={label}>קבוצה</span>
        <select value={values.teamId} onChange={(e) => set("teamId", e.target.value === "" ? "" : Number(e.target.value))} className="field">
          <option value="">כל הקבוצות</option>
          {teams.map((t) => (
            <option key={t.id} value={t.id}>
              {t.name ?? `קבוצה ${t.id}`}
            </option>
          ))}
        </select>
      </label>
      {prices.length > 1 && (
        <PriceRange
          prices={prices}
          min={values.minPrice}
          max={values.maxPrice}
          onChange={(minPrice, maxPrice) => onChange({ ...values, minPrice, maxPrice })}
        />
      )}
    </div>
  );
}

/**
 * Dual-handle price range over the actual player prices. Right-to-left like the page: the cheapest
 * price sits on the right. A handle at either end means "no limit" on that side.
 */
function PriceRange({
  prices,
  min,
  max,
  onChange,
}: {
  prices: number[];
  min: number | "";
  max: number | "";
  onChange: (min: number | "", max: number | "") => void;
}) {
  const last = prices.length - 1;
  const indexOf = (value: number | "", fallback: number) => {
    if (value === "") return fallback;
    const i = prices.indexOf(value);
    return i === -1 ? fallback : i;
  };
  const lo = indexOf(min, 0);
  const hi = indexOf(max, last);
  const emit = (nextLo: number, nextHi: number) => onChange(nextLo <= 0 ? "" : prices[nextLo], nextHi >= last ? "" : prices[nextHi]);
  const pct = (i: number) => (i / last) * 100;

  return (
    <div className="col-span-2 pt-1">
      <div className="mb-1 flex items-baseline justify-between gap-2">
        <span className={label.replace("mb-1 block ", "")}>טווח מחיר</span>
        <span className="text-sm font-bold">
          <span className="num">{formatPrice(prices[lo])}</span>
          <span className="mx-1.5 text-ink-400">עד</span>
          <span className="num">{formatPrice(prices[hi])}</span>
        </span>
      </div>
      <div className="relative h-9">
        <div className="absolute inset-x-0 top-1/2 h-1.5 -translate-y-1/2 rounded-full bg-ink-700" />
        <div className="absolute top-1/2 h-1.5 -translate-y-1/2 rounded-full bg-royal-600" style={{ insetInlineStart: `${pct(lo)}%`, insetInlineEnd: `${100 - pct(hi)}%` }} />
        <input
          type="range"
          min={0}
          max={last}
          step={1}
          value={lo}
          onChange={(e) => emit(Math.min(Number(e.target.value), hi), hi)}
          aria-label="מחיר מינימלי"
          aria-valuetext={formatPrice(prices[lo])}
          className="range-thumb absolute inset-0 h-full w-full"
          style={{ zIndex: lo >= last - 1 ? 2 : 1 }}
        />
        <input
          type="range"
          min={0}
          max={last}
          step={1}
          value={hi}
          onChange={(e) => emit(lo, Math.max(Number(e.target.value), lo))}
          aria-label="מחיר מקסימלי"
          aria-valuetext={formatPrice(prices[hi])}
          className="range-thumb absolute inset-0 h-full w-full"
        />
      </div>
    </div>
  );
}
