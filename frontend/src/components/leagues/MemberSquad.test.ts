import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import type { LeagueSquadDto } from "@/lib/leaguesSource";

import { MemberSquadContent } from "./MemberSquad";

function fixture(): LeagueSquadDto {
  const starters = { GK: [1], DEF: [10, 11, 12, 13], MID: [20, 21, 22, 23], FWD: [30, 31] };
  const bench = { GK: 2, DEF: 14, MID: 24, FWD: 32 };
  return {
    league_id: "league", member_id: "member", season_id: 77, round_id: 802, round_index: 2,
    server_time: "2026-10-02T12:00:00Z", locked_at: "2026-09-30T16:15:00Z", carried_from_round_id: 801,
    team_name: "Historical team", manager_name: "Historical manager", is_current_user: false, formation: "4-4-2",
    squad: { starters, bench, captain_id: 30, vice_captain_id: 20 },
    players: [...Object.values(starters).flat(), ...Object.values(bench)].map((id) => ({
      id, name: `Player ${id}`, team_id: null, image_url: null, portrait_url: null, metadata_available: true,
    })),
    clubs: [],
    result: { state: "scored", total_points: 48, players: [
      { player_id: 1, official_points: 0, contribution: 0 },
      { player_id: 30, official_points: -3, contribution: -6 },
    ] },
  };
}
const render = (data: LeagueSquadDto) => renderToStaticMarkup(createElement(MemberSquadContent, { data }));

describe("read-only historical squad presentation", () => {
  it("reuses the pitch, bench and captain markers without any editing controls or score reconstruction", () => {
    const html = render(fixture());
    expect(html).toContain("Historical team");
    expect(html).toContain("Historical manager");
    expect(html).toContain("מחזור 2");
    expect(html).toContain("4-4-2");
    expect(html).toContain('aria-label="Player 30, קפטן, -3 נקודות"');
    expect(html).toContain('class="num" dir="ltr">-3</span>');
    expect(html).toContain('aria-label="Player 20, סגן קפטן, — נקודות"');
    expect(html).toContain("ספסל");
    expect(html).toContain('class="num text-xl text-spark-hi">48</b>');
    expect(html).not.toContain("<button");
    expect(html).not.toContain("<input");
  });

  it("preserves reported zero, negatives and missing player/team points independently", () => {
    const data = fixture();
    data.result.total_points = 0;
    expect(render(data)).toContain('class="num text-xl text-spark-hi">0</b>');
    data.result.total_points = -7;
    expect(render(data)).toContain('class="num text-xl text-spark-hi">-7</b>');
    data.result = { state: "not_scored", total_points: null, players: [] };
    const html = render(data);
    expect(html).toContain("אין עדיין תוצאה שמורה למחזור זה.");
    expect(html).toContain('aria-label="Player 1, — נקודות"');
    expect(html).toContain('class="num text-xl text-spark-hi">—</b>');
    expect(html).not.toContain(", 0 נקודות");
  });

  it("keeps unavailable historical players visible in their exact slots", () => {
    const data = fixture();
    data.players[0] = { ...data.players[0], name: null, metadata_available: false };
    data.result.state = "incomplete";
    data.result.total_points = null;
    const html = render(data);
    expect(html).toContain('aria-label="שחקן 1, 0 נקודות"');
    expect(html).toContain("לשחקנים ללא פרטים מוצג המזהה השמור");
    expect(html).toContain("תוצאת הקבוצה אינה מלאה.");
    expect(html).toContain("ההרכב הועבר מהרכב שמור זכאי קודם");
  });
});
