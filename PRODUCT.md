# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

Hebrew-speaking football fans who play Champions League fantasy football. (Inferred, not confirmed:
they mostly play on phones around matchdays, checking points, fixing the squad before the transfer
deadline and comparing standings with friends.)

## Product Purpose

Fantasy League AI is an independent UEFA Champions League fantasy football game with its own squads,
transfers, leagues, standings and (planned) user accounts. Success: playing it feels like a complete,
premium standalone fantasy game, not a companion to another product.

## Positioning

A standalone game whose key differentiators, later, are AI-powered point predictions and squad
optimization. Sport5 is the football data and scoring-rules source, not the product users play;
UEFA ten-season club coefficients feed team strength.

## Operating Context

- Matchday rhythm: a transfer window opens after a matchday and closes before the next first kickoff
  (times in Israel time); points arrive after matches finish.
- Squad: 15 players (11 starters, 4 substitutes, exactly one substitute per position), budget and
  per-club limits from the season data; formation follows from the chosen starters.
- Transfers count against the previous matchday's baseline squad; re-adding an original player does
  not count as a transfer.

## Capabilities and Constraints

- Implemented: My Team (squad building, captain/vice-captain, bench, transfer counting, countdown),
  Matches (fixtures, results, lineups, per-player points), Leagues (create/join forms with local
  preview only, standings layout), Rules (verified scoring values).
- Not yet implemented: accounts/authentication, saved squads, league persistence, predictions,
  optimization. Local-only features must be labelled as such.
- Undecided rules: captain multiplier, vice-captain fallback, chip effects, extra-transfer penalty,
  tie-breakers.
- UI language is Hebrew, right-to-left, throughout.

## Brand Commitments

- Name: Fantasy League AI. Independent identity: inspired by, but never copying, Sport5 or UEFA
  Fantasy layouts, artwork or branding.
- Dark theme is the primary presentation (user requirement).

## Evidence on Hand

- Real data: Sport5 players, prices, fixtures, results and per-match points in MongoDB; Sport5 player
  photos and club crests by URL (some photos missing or stale).
- Absent and never to be fabricated: users, leagues, members, standings, scores, player faces,
  predictions.

## Product Principles

1. Data honesty first: show only real data; empty and unavailable states say so plainly.
2. The squad is the centrepiece: building and reading the team must feel like a real game.
3. Matchday clarity: deadlines, points and status are always obvious at a glance.
4. Hebrew-native: RTL and Hebrew typography are designed in, not translated.

## Accessibility & Inclusion

WCAG AA contrast minimum; touch-friendly targets on mobile; respect reduced-motion preferences.
