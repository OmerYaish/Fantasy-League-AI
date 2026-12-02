import { POSITION_LABEL } from "@/lib/format";
import { formatSigned, SCORING_GROUPS } from "@/lib/scoringRules";
import { POSITIONS } from "@/lib/types";

function Value({ value }: { value: number }) {
  return (
    <span
      dir="ltr"
      className={`num inline-block min-w-[2.25rem] text-center text-lg font-extrabold ${value > 0 ? "text-pass" : value < 0 ? "text-foul" : "text-ink-500"}`}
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
    <div className="overflow-hidden rounded-md border border-ink-700">
      <table className="w-full text-sm">
        <caption className="sr-only">טבלת ניקוד לפי אירוע ועמדה</caption>
        <thead className="bg-ink-950 text-xs font-bold text-ink-300">
          <tr>
            <th scope="col" className="px-2 py-2.5 text-start sm:px-3">
              אירוע
            </th>
            {POSITIONS.map((p) => (
              <th key={p} scope="col" className="w-12 px-1 py-2.5 text-center sm:w-20">
                {POSITION_LABEL[p]}
              </th>
            ))}
          </tr>
        </thead>
        {SCORING_GROUPS.map((group) => (
          <tbody key={group.title}>
            <tr>
              <th scope="colgroup" colSpan={5} className="bg-royal-900 px-2 py-2 text-start text-sm font-extrabold text-spark-hi sm:px-3">
                {group.title}
              </th>
            </tr>
            {group.rows.map((row) => (
              <tr key={row.key} className="border-t border-ink-700">
                <th scope="row" className="px-2 py-2.5 text-start font-semibold sm:px-3">
                  {row.label}
                  {row.note && <span className="mt-0.5 block text-xs font-normal leading-snug text-ink-300">{row.note}</span>}
                </th>
                {typeof row.values === "number" ? (
                  <td colSpan={4} className="px-1 py-2 text-center">
                    <Value value={row.values} />
                    <span className="ms-1.5 text-xs text-ink-400">כל העמדות</span>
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
