// Shapes returned by the FastAPI backend (backend/app/models/fantasy.py). `null` means "not available".
// Sport5 timestamps arrive without a time zone; see lib/time.ts.

export type Position = "GK" | "DEF" | "MID" | "FWD";
export const POSITIONS: readonly Position[] = ["GK", "DEF", "MID", "FWD"];

export interface StatComponent {
  count: number | null;
  points: number | null;
}

export interface PositionRule {
  position: Position | null;
  position_code: number;
  min_starters: number | null;
  max_starters: number | null;
  min_reserves: number | null;
  max_reserves: number | null;
}

export interface Round {
  id: number;
  index: number | null;
  start: string | null;
  end: string | null;
  is_current: boolean;
}

export interface Season {
  id: number;
  name: string | null;
  total_rounds: number | null;
  current_round_id: number;
  rules: {
    starting_budget: number | null;
    starters: number | null;
    reserves: number | null;
    max_players_per_team: number | null;
    substitutions_per_round: number | null;
    positions: PositionRule[];
    bonus_types?: Record<string, string>; // Sport5 chip code -> Sport5 chip name
  };
  rounds: Round[];
}

export interface Team {
  id: number;
  name: string | null;
  logo_url: string | null;
  shirt_url: string | null;
}

export interface Fixture {
  id: number;
  round_id: number;
  team_a_id: number; // Sport5's host (home) team
  team_b_id: number;
  kickoff: string | null;
  status_code: number | null; // raw Sport5 gameStatus: observed 1 scheduled, 6 finished
  is_finished: boolean;
  team_a_goals: number | null;
  team_b_goals: number | null;
  team_a_shootout_goals?: number | null;
  team_b_shootout_goals?: number | null;
}

/** A participant of a finished match. Counts are null when they cannot be recovered from the data. */
export interface MatchPlayer {
  player_id: number;
  team_id: number | null;
  name: string | null;
  position: Position | null;
  shirt_number: number | null;
  image_url: string | null;
  started: boolean;
  minutes: number | null;
  goals: number | null;
  own_goals: number | null;
  assists: number | null;
  yellow_cards: number | null;
  red_cards: number | null;
  penalties_missed: number | null;
  penalties_saved: number | null;
  appearance_status: AppearanceStatus | null;
}

export interface MatchDetail {
  fixture: Fixture;
  lineups_available: boolean;
  players: MatchPlayer[];
  goals_match_score: boolean | null;
}

export interface PlayerRoundPoints {
  round_id: number;
  round_index?: number | null;
  official_points: number | null;
  reconstructed_points?: number | null;
  matches_played?: number | null;
  minutes?: number | null;
  reconstruction_status?: "ok" | "uncertain" | "unresolved" | null;
}

export interface PlayerSeasonStats {
  appearances: number;
  appearances_source: "official" | "reconstructed";
  starts: number;
  minutes: number;
  official_points: number | null;
  average_points: number | null;
}

export interface Player {
  id: number;
  team_id: number;
  name: string | null;
  position: Position | null;
  price: number | null;
  shirt_number?: number | null; // absent from the squad list (api.squadPlayers), like the statistics below
  image_url: string | null;
  /** Local-only UEFA portrait for a verified player match; absent or null otherwise. */
  portrait_url?: string | null;
  official_points: number | null;
  official_stats?: Record<string, StatComponent> | null;
  last_round?: PlayerRoundPoints | null;
  season_stats?: PlayerSeasonStats | null;
  /** Sport5 team-builder selectability: false for a stored player Sport5 does not currently offer (never addable). */
  selectable?: boolean | null;
  /** `selectable`, `not_in_roster`, `club_not_in_round`, `not_in_sport5_pool` or `no_sport5_snapshot`. */
  selection_status?: string | null;
  /** UEFA List A/B registration evidence: informational only, never decides selectability. */
  uefa_registration_status?: string | null;
}

export type AppearanceStatus = "official" | "rejected" | "verified" | "uncertain" | "unverified";

export interface PlayerMatch {
  fixture_id: number;
  round_id: number | null;
  team_id: number | null;
  opponent_team_id: number | null;
  has_played: boolean | null;
  official_points: number | null;
  official_stats: Record<string, StatComponent> | null;
  started?: boolean | null;
  minutes?: number | null;
  reconstructed_points?: number | null;
  reconstructed_components?: Record<string, number | null> | null;
  reconstruction_status?: "ok" | "uncertain" | "unresolved" | null;
  appearance_status?: AppearanceStatus | null;
}

export interface PlayerDetail {
  player: Player;
  statistics: {
    official_points: number | null;
    appearances: number | null;
    average_points: number | null;
    official_stats: Record<string, StatComponent> | null;
    rounds: PlayerRoundPoints[];
    matches: PlayerMatch[];
  };
  upcoming_fixtures: { fixture: Fixture; opponent_team_id: number; is_home: boolean }[];
}
