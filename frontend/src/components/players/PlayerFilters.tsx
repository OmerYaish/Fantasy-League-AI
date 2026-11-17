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

const field = "w-full rounded-xl border border-white/10 bg-navy-950/80 px-3 py-2.5 text-sm focus:border-royal-400 focus:outline-none focus:ring-2 focus:ring-royal-500/30";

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
    <div className="grid grid-cols-2 gap-2">
      <label className="col-span-2">
        <span className="sr-only">חיפוש לפי שם</span>
        <input
          type="search"
          value={values.search}
          onChange={(e) => set("search", e.target.value)}
          placeholder="חיפוש שחקן לפי שם"
          className={field}
        />
      </label>
      <label>
        <span className="mb-1 block text-xs text-slate-400">עמדה</span>
        <select value={values.position} onChange={(e) => set("position", e.target.value as Position | "")} className={field}>
          <option value="">כל העמדות</option>
          {POSITIONS.map((p) => (
            <option key={p} value={p}>
              {POSITION_LABEL[p]}
            </option>
          ))}
        </select>
      </label>
      <label>
        <span className="mb-1 block text-xs text-slate-400">קבוצה</span>
        <select
          value={values.teamId}
          onChange={(e) => set("teamId", e.target.value === "" ? "" : Number(e.target.value))}
          className={field}
        >
          <option value="">כל הקבוצות</option>
          {teams.map((t) => (
            <option key={t.id} value={t.id}>
              {t.name ?? `קבוצה ${t.id}`}
            </option>
          ))}
        </select>
      </label>
      <label>
        <span className="mb-1 block text-xs text-slate-400">ממחיר</span>
        <select
          value={values.minPrice}
          onChange={(e) => set("minPrice", e.target.value === "" ? "" : Number(e.target.value))}
          className={field}
        >
          <option value="">ללא מינימום</option>
          {prices.map((p) => (
            <option key={p} value={p}>
              {formatPrice(p)}
            </option>
          ))}
        </select>
      </label>
      <label>
        <span className="mb-1 block text-xs text-slate-400">עד מחיר</span>
        <select
          value={values.maxPrice}
          onChange={(e) => set("maxPrice", e.target.value === "" ? "" : Number(e.target.value))}
          className={field}
        >
          <option value="">ללא מקסימום</option>
          {prices.map((p) => (
            <option key={p} value={p}>
              {formatPrice(p)}
            </option>
          ))}
        </select>
      </label>
    </div>
  );
}
