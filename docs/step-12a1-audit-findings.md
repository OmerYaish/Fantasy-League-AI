# Step 12A.1 — interim audit findings (2026-11-04)

Status: roster audit partly complete (corrections deferred to a separate step). UI redesign and
portrait component completed on 2026-11-05 (see "Portrait component" below). No database changes.

## Roster accuracy

### Root cause of the Salah discrepancy
- Sport5's live `Players/GetTeamsAndPlayers?seasonId=12` still lists Mohamed Salah (Sport5 id 2953)
  under Liverpool (team 199), price 15.0M, `missingStatus = 2`.
- MongoDB (season 12, last synced 2026-11-04 15:34 UTC) and `/api/players` pass this through
  unchanged: the error is **upstream (Sport5)**; ingestion and team mapping did not introduce it.
- **Local issue:** our app stores `missing_status_code` but ignores it, so flagged players are shown
  as selectable.
- Evidence of the transfer: [Ahram Online](https://english.ahram.org.eg/News/574082.aspx),
  [Al Jazeera](https://www.aljazeera.com/sports/2026/8/5/salah-in-with-trabzonspor-as-egypt-forward-set-for-turkiye-move),
  [The Namibian / AFP](https://www.namibian.com.na/salah-completes-move-to-turkeys-trabzonspor/).

### All 36 clubs, using Sport5's own 2026/27 matchday squads (63 finished matches)
| Group | Players |
|---|---|
| Named in a matchday squad (XI or bench) for their own club | 781 (all `missingStatus 0`) |
| Never in a matchday squad, `missingStatus 2` | 603 |
| Never in a matchday squad, `missingStatus 0` | 244 |
| Named for a different club than their pool club | 0 |
| Matchday-squad players missing from the pool | 2 (ids 6746, 7009) |

`missingStatus 2` coincides exactly with "never in a matchday squad". The prominent flagged players
include former, retired or departed players (e.g. Salah, Núñez, Jota, Robertson, Kroos, Müller, Reus,
Varane), i.e. stale pool entries Sport5 has marked but not removed.

### External check: Liverpool vs the official UEFA squad list
Source: <https://www.uefa.com/uefachampionsleague/clubs/7889--liverpool/squad/> (49 players, List A + B).
- In a matchday squad: 24/24 on the official list.
- `missingStatus 0`, never in a matchday squad (7): 4 registered (Ekitiké, Bradley, Leoni, Jaroš);
  2 left out of the UEFA squad (Chiesa, Endo —
  [Republic World](https://www.republicworld.com/sports/football/wataru-endo-federico-chiesa-left-out-of-liverpool-s-uefa-champions-league-squad-2026-09-04-136276));
  1 is a duplicate Harvey Elliott record.
- `missingStatus 2` (16): 15 not on the official list; 1 (Wellity Lucky) is on List B → the flag is a
  strong signal, not proof.
- 20 official players (mostly List B youth) are absent from Sport5's pool.

### Identity issues
16 duplicate names in the pool. Likely duplicate records of one person at the same club (e.g. Harvey
Elliott 2956/6702, Otávio, Lindstrøm, Lotka, Stafford); others are different people sharing a name
(Alisson ×3) or a former-club leftover (McTominay at Man Utd, flagged, vs Napoli, active).

### Not yet done
External official-list checks for the other 35 clubs; per-player evidence for the 244 unflagged
non-squad players.

### Proposed correction (not implemented)
Keep all Sport5 data untouched. Add a separate, provenance-tagged eligibility layer
(`roster_eligibility`: season, player id, status, source, evidence URL, verified_at) that defaults to
Sport5's own signals (`missingStatus 2` → not selectable, flagged in the UI) and accepts reviewed
manual overrides. Historical statistics, team memberships, prices and ids stay unchanged.

## Player portraits
- 932 of 1,628 players have no photo: their `image_url` is Sport5's site root.
- 696 have real image URLs. In the browser, 284 loaded on a bulk pass and 128 of the first 130
  retried failures loaded on a slow retry, so most failures were transient, not missing files.
- Loaded images are tiny: mostly 93×89 PNG cutouts with transparency; some 96×96, 68×80 and 163×156.
  No larger variants were found; Sport5 refuses plain programmatic downloads (HTTP 403), which I did
  not try to bypass.

## Portrait component (implemented 2026-11-05)
`frontend/src/components/players/PlayerPortrait.tsx`, used on pitch cards, bench cards, the details
panel and the Add Players rows.
- Fixed rounded frame, image anchored to the top (`object-cover object-top`), never stretched; the
  player's club badge sits in the corner.
- Sport5's site-root "image" is recognised as no photo and never requested; those players, and any
  photo that fails to load, get a neutral silhouette (not a face).
- Checked at 1:1 on the pitch for every observed size (93×89, 89×93, 93×96, 96×96, 80×80, 75×75,
  68×80, 76×79, 163×156/157): all render as consistent head-and-shoulders crops without distortion.

Remaining limitations (data, not rendering):
- 932/1,628 players have no photo URL; in a 180-image sample of the 696 real URLs, 11 failed to load.
- Some real URLs are Sport5's own grey placeholder silhouette (e.g. Ekitiké), not a photo.
- Many photos are outdated and show former clubs' shirts (e.g. Depay, Eriksen, Verratti).
- JPG photos keep their white backgrounds; PNG cut-outs sit on the navy gradient.
- Sources are 68–163 px wide, so large sizes (88 px in the details panel) are soft.
- No legitimate higher-resolution or alternative source was integrated: UEFA's player images have no
  shared player id with Sport5 (matching would be by name only) and UEFA's terms restrict reuse.
