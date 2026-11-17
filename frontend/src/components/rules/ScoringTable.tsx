import { POSITION_LABEL } from "@/lib/format";
import { formatSigned, SCORING_GROUPS } from "@/lib/scoringRules";
import { POSITIONS } from "@/lib/types";

function Value({ value }: { value: number }) {
  return (
    <span
      dir="ltr"
      className={`inline-block min-w-[2.25rem] rounded-md px-1 py-0.5 text-center font-extrabold tabular-nums ${
        value > 0 ? "bg-accent/15 text-accent" : value < 0 ? "bg-rose-500/15 text-rose-300" : "text-slate-500"
      }`}
    >
      {formatSigned(value)}
    </span>
  );
}

/**
 * Points per event and position, built from SCORING_GROUPS (lib/scoringRules.ts). A row with one value
 * applies to every position and spans the position columns; per-position rows show each value.
 */
export default function ScoringTable() {
  return (
    <div className="overflow-hidden rounded-2xl ring-1 ring-white/10">
      <table className="w-full text-sm">
        <caption className="sr-only">טבלת ניקוד לפי אירוע ועמדה</caption>
        <thead className="bg-navy-950/70 text-[11px] font-semibold text-slate-400 sm:text-xs">
          <tr>
            <th scope="col" className="px-2 py-2 text-start sm:px-3">אירוע</th>
            {POSITIONS.map((p) => (
              <th key={p} scope="col" className="w-12 px-1 py-2 text-center sm:w-20">{POSITION_LABEL[p]}</th>
            ))}
          </tr>
        </thead>
        {SCORING_GROUPS.map((group) => (
          <tbody key={group.title}>
            <tr>
              <th scope="colgroup" colSpan={5} className="bg-royal-500/10 px-2 py-1.5 text-start text-xs font-bold text-royal-400 sm:px-3">
                {group.title}
              </th>
            </tr>
            {group.rows.map((row) => (
              <tr key={row.key} className="border-t border-white/5">
                <th scope="row" className="px-2 py-2 text-start font-medium sm:px-3">
                  {row.label}
                  {row.note && <span className="mt-0.5 block text-[11px] font-normal leading-snug text-slate-400">{row.note}</span>}
                </th>
                {typeof row.values === "number" ? (
                  <td colSpan={4} className="px-1 py-2 text-center">
                    <Value value={row.values} />
                    <span className="ms-1.5 text-[11px] text-slate-500">כל העמדות</span>
                  </td>
                ) : (
                  POSITIONS.map((p) => (
                    <td key={p} className="px-1 py-2 text-center">
                      <Value value={(row.values as Record<string, number>)[p]} />
                    </td>
                  ))
                )}
              </tr>
            ))}
          </tbody>
        ))}
      </table>
    </div>
  );
}
