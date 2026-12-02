---
name: Fantasy League AI
description: Hebrew Champions League fantasy game, set like a matchday programme under the lights.
colors:
  ink-950: "#030817"
  ink-900: "#06102c"
  ink-850: "#0a1a44"
  ink-800: "#0f2356"
  ink-700: "#1b3170"
  ink-600: "#26418a"
  ink-500: "#3a57a6"
  ink-400: "#7b90c8"
  ink-300: "#a9b9e2"
  ink-200: "#d4def6"
  royal-950: "#061442"
  royal-900: "#0b2170"
  royal-800: "#1032a3"
  royal-700: "#1747d1"
  royal-600: "#2563f0"
  royal-500: "#4580ff"
  snow: "#ffffff"
  snow-dim: "#c9d6f2"
  spark: "#5ea8ff"
  spark-hi: "#93c5ff"
  sky: "#c7ddff"
  pass: "#3ddc97"
  foul: "#ff5c6c"
  amber: "#ffb547"
  grass-950: "#071d10"
  grass-900: "#0c2e19"
  grass-800: "#144224"
  grass-700: "#194d2b"
typography:
  page-title:
    fontFamily: "Assistant, Segoe UI, Arial, sans-serif"
    fontSize: "2rem"
    fontWeight: 800
    lineHeight: 1.15
    letterSpacing: "-0.015em"
  headline:
    fontFamily: "Assistant, Segoe UI, Arial, sans-serif"
    fontSize: "1.5rem"
    fontWeight: 800
    lineHeight: 1.15
    letterSpacing: "-0.01em"
  title:
    fontFamily: "Assistant, Segoe UI, Arial, sans-serif"
    fontSize: "1.25rem"
    fontWeight: 800
    lineHeight: 1.15
    letterSpacing: "-0.01em"
  body:
    fontFamily: "Assistant, Segoe UI, Arial, sans-serif"
    fontSize: "0.9375rem"
    fontWeight: 400
    lineHeight: 1.6
  label:
    fontFamily: "Assistant, Segoe UI, Arial, sans-serif"
    fontSize: "0.75rem"
    fontWeight: 700
    lineHeight: 1.35
  caption:
    fontFamily: "Assistant, Segoe UI, Arial, sans-serif"
    fontSize: "0.6875rem"
    fontWeight: 700
    lineHeight: 1.35
  figure:
    fontFamily: "Assistant, Segoe UI, Arial, sans-serif"
    fontSize: "1.75rem"
    fontWeight: 800
    lineHeight: 1
    fontFeature: "tnum"
rounded:
  sm: "6px"
  md: "10px"
  lg: "16px"
  full: "9999px"
spacing:
  xs: "4px"
  sm: "8px"
  md: "12px"
  lg: "16px"
  xl: "20px"
  2xl: "24px"
components:
  button-primary:
    backgroundColor: "{colors.royal-600}"
    textColor: "{colors.snow}"
    rounded: "{rounded.md}"
    padding: "8px 16px"
    height: "44px"
  button-primary-hover:
    backgroundColor: "{colors.royal-500}"
  button-primary-disabled:
    backgroundColor: "{colors.ink-700}"
    textColor: "{colors.ink-400}"
  button-ghost:
    textColor: "{colors.snow}"
    rounded: "{rounded.md}"
    padding: "8px 16px"
    height: "44px"
  button-ghost-hover:
    backgroundColor: "{colors.ink-800}"
  button-danger:
    textColor: "{colors.foul}"
    rounded: "{rounded.md}"
    padding: "8px 16px"
    height: "44px"
  field:
    backgroundColor: "{colors.ink-950}"
    textColor: "{colors.snow}"
    rounded: "{rounded.md}"
    padding: "8px 12px"
    height: "44px"
  sheet:
    backgroundColor: "{colors.ink-850}"
    rounded: "{rounded.md}"
  surface-header:
    backgroundColor: "{colors.royal-950}"
    textColor: "{colors.snow}"
    padding: "16px"
  segment-selected:
    backgroundColor: "{colors.royal-600}"
    textColor: "{colors.snow}"
    height: "44px"
  segment:
    backgroundColor: "{colors.ink-900}"
    textColor: "{colors.ink-200}"
  fixture-board:
    backgroundColor: "{colors.ink-850}"
    rounded: "{rounded.md}"
  fixture-row:
    textColor: "{colors.snow}"
    padding: "14px 12px"
  fixture-row-hover:
    backgroundColor: "{colors.ink-800}"
  fixture-row-selected:
    backgroundColor: "{colors.royal-950}"
  shell-header:
    backgroundColor: "{colors.royal-950}"
    textColor: "{colors.snow}"
    height: "56px"
  tab-bar:
    backgroundColor: "{colors.ink-950}"
    textColor: "{colors.ink-300}"
    height: "56px"
  modal:
    backgroundColor: "{colors.ink-900}"
    rounded: "{rounded.lg}"
    width: "32rem"
  bottom-sheet:
    backgroundColor: "{colors.ink-900}"
    rounded: "{rounded.lg}"
  dugout:
    backgroundColor: "{colors.ink-850}"
  status:
    typography: "{typography.label}"
  tag:
    typography: "{typography.label}"
  slot-add:
    backgroundColor: "{colors.royal-600}"
    textColor: "{colors.snow}"
    rounded: "{rounded.full}"
    size: "28px"
---

# Design System: Fantasy League AI

## Overview

**Creative North Star: "Night Final"**

The app reads like a matchday programme held under the lights: a midnight-navy page, white type, and one electric blue that points at whatever matters next (the current page, the selected matchday, the deadline clock, a player's points). The night is rich but quiet: every navy step is distinctly blue, the page ground falls from a royal haze into midnight, the shell runs royal to midnight, and surface headers carry a short royal-to-midnight band. There are no glows, starfields or decorative haze. The pitch is the one lit, textured place in the product: mown green bands with a fine grain, regulation markings, two soft floodlight pools and a darkened edge. Players stand on it as frameless photos; empty places are drawn shirts.

Hierarchy is carried by type and hairlines, not by boxes. Squad figures are plain numbers on hairline dividers, the transfer deadline is one hairline-ruled line that discloses its fine print, matches sit as divided rows on a fixture board, the matchday selector is a numbered strip with an underline, and the Rules page is an editorial column of hairline-separated chapters. Containers appear only where a group must read as one object (a fixture board for a date, a dialog, a sheet, a ruled stat row), and they are flat: one step along the night ramp with a 1px edge.

The system is dark, Hebrew and right-to-left throughout, and dense in the way a phone on matchday needs. The competition is evoked, not borrowed: the competition mark is an original drawing and the official UEFA logo and starball are not used.

**Key Characteristics:**
- A rich blue night: a blue-leaning navy ramp, royal and electric blues and a light sky accent; tonal transitions only on the page ground, the shell, surface bands and list surfaces; white text.
- Green only on the pitch and for success/open state; red and amber only for error and warning.
- One family, Assistant, with hierarchy from size and weight (800 for headings and figures).
- Hierarchy by hairlines and type: figures, crests, scores and names stand bare on the surface.
- Three radii (6px, 10px, 16px) plus full circles for small marks.
- Flat surfaces; shadows only under things that float.

## Colors

A ten-step navy night ramp carries every surface; a royal ramp builds the shell, surface headers and the primary action; snow is the text; electric spark is the highlight; three state inks report status; a green ramp exists for the pitch alone.

### Primary
- **Royal Blue** (royal-600; hover royal-500): the primary action fill, the selected cell of a segmented control, the add marker on empty slots, the price slider's selected range and thumb ring, and the vice-captain marker.
- **Royal Night** (royal-950 with royal-900/royal-800): the sticky top bar (`shell`: royal-900 on the reading side fading to midnight) and every surface header (`band`: a 160° royal-800 → royal-900 → royal-950 fall on the player dialog, add-players drawer, league details and match details); royal-950 alone marks the selected fixture row. royal-900 marks the user's own row in standings and group rows in the scoring table; royal-800 is the browser theme colour and the captain marker's letter.

### Secondary
- **Electric Spark** (spark; lighter spark-hi; sky #c7ddff for quiet light accents): highlights. The 3px bar under the current navigation item, the underline under the selected matchday and the dot under the current one, focus outlines, text selection, the native accent colour, the deadline countdown, the "upcoming" status, the "AI" in the wordmark, the competition mark and player points on the pitch.

### Neutral
- **Midnight** (ink-900): the page ground (under a fixed gradient from royal haze #0c1d5a at the top through ink-900 to #040b22), dialogs, drawers and the bottom sheet.
- **Panel Night** (ink-850): sheets, fixture boards (`surface`: ink-850 lit faintly from above), the dugout, the desktop details panel, collapsed worked examples.
- **Hover Night** (ink-800): the hover and lift state of rows, cards and ghost buttons.
- **Well Night** (ink-950): form fields, the mobile tab bar, calculation wells, the modal backdrop at 85%.
- **Rule Night** (ink-700): every hairline divider and border at rest, the 1px gaps that rule stat rows and segmented controls, disabled primary buttons.
- **Edge Night** (ink-600 / ink-500): ghost button and field borders at rest and on hover; dimmed separators such as the score dash.
- **Mist Text** (ink-300 / ink-400): labels, hints, secondary lines, inactive tab labels, placeholders, played matchdays, the losing side of a score.
- **Snow** (snow; snow-dim, ink-200): primary text; snow-dim for unit suffixes, ink-200 for long reading text.

### State
- **Pass Green** (pass): success, the open transfer window dot, the "verified" rule status, positive scoring values.
- **Foul Red** (foul): errors, the closed window dot, the danger button, over-budget figures, the remove control's hover, negative scoring values.
- **Amber** (amber): warnings and anything awaiting a decision ("awaiting result", "needs confirmation").

### Pitch
- **Night Turf** (grass-800 / grass-700; grass-900 for the seam): the pitch surface only, in twelve mown bands under a fine grain, two soft floodlight pools from the top corners, a darkened touchline margin and white regulation markings at 34%. grass-900 is the 2px seam between the pitch and the dugout.

### Named Rules
**The Green Pitch Rule.** Green appears on the pitch surface and as the success/open state, nowhere else. A green brand accent, category colour or decorative tint is a defect.

**The State Ink Rule.** Pass, foul and amber report state (success, error, warning, open/closed, rule certainty). They are never brand accents or decoration.

**The Spark Rule.** Electric blue marks one thing per region that deserves the eye. When several things in a region are spark-blue, none of them stands out, so spark is never a fill for large surfaces or body text.

**The Quiet Night Rule.** Tonal transitions live in four named places only: the navy ground, the shell, surface bands and list surfaces. The pitch has its own lighting. Everything else is a solid fill from the ramps, and nothing glows.

## Typography

**Body and Display Font:** Assistant (with Segoe UI, Arial, sans-serif), loaded with Hebrew and Latin subsets.

**Character:** One clean, professional Hebrew sans for everything. Headings are the same face set heavy (800) and tight (line height 1.15, slight negative tracking); figures are the same face again, heavy, tabular and isolated left-to-right.

### Hierarchy
- **Page Title** (800, 2rem; 2.5rem from 640px; 1.15; -0.015em): one per route, standing alone with no rule or bar beneath it.
- **Headline** (800, 1.5rem, 1.15): the matchday name in the selector, Rules chapter titles.
- **Title** (800, 1.125-1.25rem, 1.15): section heads (the starting line-up, fixture dates, "my leagues", dialog and drawer titles, empty-state titles).
- **Body** (400, 0.9375rem, 1.6): reading text, held to a 46rem measure on Rules and about 68ch per rule. Interface text runs at 0.875rem; button labels are 0.9375rem at 800.
- **Label** (600-700, 0.75rem, 1.35): fact labels, hints, tags and statuses.
- **Caption** (700, 0.6875rem, 1.35): the smallest step: bench position names, standings sub-labels, the points unit and player names on phone-width pitch cards.
- **Figure** (800, line height 1, tabular): 1.75rem for kickoff times, scores on the board and dialog figures; 1.5-1.875rem for My Team facts; 1.5rem for the countdown; 3rem for the large score in match details.

### Named Rules
**The One Family Rule.** Every role is Assistant. Hierarchy comes from size and weight, never from a second display, condensed or numeral face.

**The Isolated Figure Rule.** Every number (points, prices, times, dates, scores, season) is set left-to-right, tabular and isolated inside the Hebrew line. Prices are whole millions with "מ׳" kept visually to the left of the number by a right-to-left isolate inside the formatted string.

**The Bare Heading Rule.** Headings stand alone. No eyebrow, kicker or small label above a heading, and no decorative bar beneath it; context sits beside or below it as plain text, a tag or a status.

## Layout

Content sits in a centred column up to 80rem with 12px side padding on phones and 24px from 640px. The main area has 20px top padding (32px from 1024px) and 112px bottom padding on phones to clear the tab bar and the save bar. Spacing runs on a 4px base, mostly 8-12px gaps inside groups, 20-24px between groups and 32px between fixture dates.

Hierarchy is drawn with hairlines. My Team's three facts sit in a three-column row divided by 1px start-edge rules with no box. The deadline is a single line ruled above and below that opens to show its detail. The matchday selector is an eight-column numbered strip on a bottom hairline. Fixtures for one date are divided rows inside one board. Rules chapters are separated by top hairlines, with a sticky chapter strip that scrolls sideways on phones and becomes a 13rem side index with a start-edge rule from 1024px.

Phones get a bottom tab bar (four equal cells, 56px minimum, safe-area padded) and details rise as a bottom sheet up to 88vh; from 1024px navigation moves into the top bar and details sit beside the content as a sticky panel. The pitch runs full-bleed on phones and becomes one rounded surface from 640px, with the dugout attached beneath it. Squad slots share one fixed width (3.85rem, 5.5rem from 640px, 6.5rem from 1024px) so five fit a row at 375px. The player dialog is centred at every width (up to 32rem, inset 12px on phones, 24px from 640px).

Breakpoints: 640px (sm) and 1024px (lg).

## Elevation & Depth

The system is tonal. Surfaces step along the night ramp (ground ink-900, panel ink-850, hover ink-800, wells ink-950) with a 1px hairline; the shell, surface headers and list surfaces add one gentle tonal transition each. Lift on hover is a background change to ink-800, never a rise or a glow. Shadows are dark and appear only under things that float or overlap the page.

### Shadow Vocabulary
- **Dialog** (`box-shadow: 0 30px 80px -20px rgba(0,0,0,0.9)`): the centred modal.
- **Drawer** (`box-shadow: 0 0 60px rgba(0,0,0,0.6)`): the add-players drawer.
- **Toast** (`box-shadow: 0 12px 32px -12px rgba(0,0,0,0.9)`): the floating save/error notice.
- **Rising Bar** (`box-shadow: 0 -10px 28px -12px rgba(0,0,0,0.9)`): the save bar while it sticks over the page.
- **Ground shadow** (a blurred black ellipse at 55%): under a player standing on the pitch and under an empty shirt.
- **Marker** (`box-shadow: 0 4px 12px -2px rgba(0,0,0,0.7)`): under the add marker on an empty slot.

### Named Rules
**The Stepped Night Rule.** To lift a surface at rest, move it one step along the night ramp and give it a hairline. Shadows belong only to things that float; no element glows.

## Shapes

Softly rounded, never pillowy, from three radii. Small (6px) is for player portraits. Medium (10px) is for everything interactive or grouped: buttons, fields, notices, sheets, fixture boards, stat rows, segmented controls, skeletons, the desktop details panel. Large (16px) is for the dialog, the bottom sheet's top corners and the pitch surface. Full circles are kept for small marks: captain and vice markers, the add marker, the remove control, close buttons, the matchday arrows, status dots and the slider thumbs; the spark bars and underlines have rounded ends. Borders are 1px hairlines.

Empty squad slots are drawn shirts: an original jersey with set-in sleeves, a V collar and seam lines in a translucent cool white with a light edge and a ground shadow, carrying a round royal add marker on the chest.

## Components

### Buttons
Heavy, compact and plain; the fill carries the meaning.
- **Shape:** 10px corners, 44px minimum height, 8px by 16px padding, 0.9375rem label at 800.
- **Primary:** royal-600 fill, white text; hover royal-500; press nudges down 1px; disabled drops to ink-700 with ink-400 text.
- **Ghost:** ink-600 hairline, snow text; hover adds an ink-800 fill and an ink-400 edge. Round ghost buttons (44px) step the matchday selector.
- **Danger:** foul text and a 55% foul hairline; hover tints 12% foul.
- **Focus:** a 2px spark outline offset 2px on every focusable element.

### Tags and Statuses
- **Tag:** plain inline text, 0.75rem at 700, no border and no fill, for quiet metadata.
- **Status:** the same type led by a small round dot in the text's colour. Rule certainty uses pass, spark, amber and ink-300; fixture rows use a dotless status line (finished ink-300, upcoming spark, awaiting amber).

### Sheets and Surface Headers
- **Sheet:** ink-850 at 92% with a 1px ink-700 edge and 10px corners; 16-24px padding.
- **Surface header:** a `band` (royal-800 → royal-900 → royal-950 at 160°) carrying the title of a dialog, drawer or details surface. No texture, no glow.

### Inputs / Fields
- **Style:** ink-950 well, 1px ink-600 border, 10px corners, 44px minimum height, 8px by 12px padding, snow text, ink-400 placeholder; hover border ink-500.
- **Focus:** the border turns spark with a 1px spark ring.
- **Range:** the price filter is one dual-handle slider built from two stacked range inputs, white 26px thumbs ringed in royal-600 over an ink-700 track with a royal-600 selected range; it reads right-to-left.

### Notices
A full 1px border plus a tint, never a side stripe. Error: foul at a 45% edge and 10% fill with pale rose text. Success: pass at 40%/9% with pale mint text. Warning: amber at 45%/9% with pale apricot text. Info: an ink-600 edge on ink-850 with ink-200 text. Local-only and explanatory notes that are not alerts are plain ink-300 text led by an info icon, with no box.

### Navigation
- **Top bar:** sticky, `shell` gradient (royal-900 to midnight), 56px (64px from 1024px), a spark hairline at 15% below. The wordmark is "פנטזי ליג" at 800 with "AI" in spark-hi; from 640px a divider leads to the competition mark and the season. Desktop links are 0.9375rem at 700 with an icon, snow at 65% at rest and full snow when hovered or current; the current link has a 3px round spark bar beneath it.
- **Mobile tab bar:** fixed to the bottom, ink-950 with an ink-700 top rule, four cells of icon over a 0.75rem label; the current cell is white with a 3px spark bar on top, the others ink-300.

### Matchday Selector
Round ghost arrows either side of the matchday name (headline) with its dates and summary beneath. Below sits an eight-column strip of matchday numbers on a hairline: the selected one is snow with a 3px spark underline sitting on the hairline, the current one carries a small spark dot, played matchdays recede to ink-400.

### Fixture Board
One board per date: a title row (date in title type, match count in ink-300) above an ink-850 board with a 1px ink-700 edge, 10px corners and rows divided by hairlines. Each row is a three-column grid on the `surface` board: team names on the outside, 28px crests beside a centre column, the score or kickoff as a plain 1.75rem figure with a small status line beneath. The losing side dims. Hover turns the row ink-800; the open row turns royal-950.

### Squad Facts and Deadline
My Team's facts (budget, transfers, matchday points) are plain figures on hairline dividers with a 0.75rem label above each and a hint below; an over-budget figure turns foul. The deadline is a ruled line: a state dot, one sentence of state and time remaining, the countdown in spark, and a chevron that discloses the exact lock time and caveat.

### Pitch and Dugout (signature)
The pitch and the dugout are one object: full-bleed on phones, a single 16px-rounded surface from 640px. Four lines run from forwards at the top to the goalkeeper at the bottom over regulation markings (touchlines, halfway line, centre circle and spot, penalty and goal areas with spots and arcs, corner arcs and goals), tilted slightly for depth. The dugout is attached beneath on ink-850 across a 2px grass-900 seam, with one slot per position labelled in caption type.

### Player Card (signature)
On the pitch the player's photo stands frameless on the turf: no backing, border or box, the photo filling a 5:6 area from the top with its edges faded into the grass by an elliptical mask and a ground shadow beneath; players without a photo show a light head-and-shoulders silhouette. The club crest sits at its lower corner, then the short name in white and the matchday points in spark-hi at 800 with a small snow-dim "נק׳", or a dash when no points are confirmed. Pitch text takes a dark text shadow. No price. The captain wears a white marker with a royal-800 "ק", the vice a royal-600 marker with a white "ס". A round remove control sits on the top corner while editing and turns foul on hover. When a player lands on the pitch the card presses into place.

### Player Dialog
A centred modal (up to 32rem, 16px corners, ink-900, royal-700 edge at 60%) over an ink-950 backdrop at 85%, opening with a royal-950 header that holds the portrait, name, club and price. It has a round close button on the end corner, closes on Escape and backdrop click, keeps focus inside and returns it to the opener, and locks page scroll.

### Add Players Drawer
A drawer from the end edge (up to 32rem, ink-900, ink-600 start edge) with a royal-950 header, filters (search, position, the dual-handle price slider) and one continuous list sorted by price; players already in the squad sit on royal-900 at 60%.

### Rules (editorial)
An intro paragraph and status legend, then a sticky chapter strip or side index beside a 46rem reading column. Chapters are collapsible, separated by hairlines, titled in headline type with a one-line summary and a round chevron. Each rule is a bold line with its status on the end, then ink-200 text. Worked examples fold away in ink-850; calculations sit in ink-950 wells with a ruled total.

### Leagues Empty State
A hairline-bordered block: the leagues icon in spark-hi, a title and the reason, then three short items under a hairline (create, join, later) describing what works today.

### Competition Mark
An original drawing: two stadium-roof arcs (the inner one at 45%) over a single four-point star, drawn in currentColor and set in spark-hi beside the season in the top bar.

### Motion
One authored moment: the press (420ms, expo-out). A card lands at scale 1.12 with a brightness flash and settles through 0.98 to rest. Supporting entrances are functional: the dialog pops (12px rise, 0.97 scale, 280ms), sheets and toasts rise 24px over 320ms, the drawer slides 32px over 320ms, backdrops fade over 200ms. Controls and row hovers change colour over 160ms. Under prefers-reduced-motion every animation and transition collapses to 1ms.

## Do's and Don'ts

### Avoiding generic AI aesthetics
These principles shaped the refinement pass and hold for every new surface:
- **Earn every container.** Start from type on the ground. Add a box only when a group must read as one object (a date's fixtures, a dialog, a ruled stat row). Facts, deadlines, legends and notes stay as type on hairlines.
- **Structure before ornament.** Hierarchy comes from size, weight, spacing and 1px rules. No starfields, glows, decorative bars under titles or texture outside the pitch; gradients only where the Quiet Night Rule names them.
- **One place is allowed to be rich.** The pitch carries all the atmosphere (turf, grain, floodlight pools); everything around it stays quiet so it reads as the centre of the product.
- **Use the domain's own forms.** A fixture board, a numbered matchday strip, a dugout beside the pitch, a shirt for an empty slot, a ruled calculation: the shapes come from football and from print, not from a component kit.
- **One highlight per region.** Spark-blue marks the single thing to look at; state colours only report state.
- **A small, closed scale.** Three radii, one family, a fixed ramp. New work picks from the scale instead of adding a value.
- **Motion with a job.** One authored moment (the press); everything else is a short functional entrance.
- **Original, not borrowed.** The competition is evoked with an original mark, never with UEFA artwork.

### Do:
- **Do** build every surface from the night ramp (ink-950 to ink-200) and the royal ramp; white text on navy.
- **Do** draw hierarchy with type and 1px ink-700 hairlines before reaching for a container.
- **Do** keep green on the pitch surface and on success/open state only.
- **Do** use electric spark for the one highlight per region: current location, selection, clock, points.
- **Do** use the three radii (6px portraits, 10px controls and groups, 16px dialog, bottom sheet and pitch) and full circles for small marks.
- **Do** set every heading in Assistant at 800 and let size and weight carry the hierarchy.
- **Do** set every number left-to-right, tabular and isolated; prices as whole millions with "מ׳" to the left of the number.
- **Do** show crests, scores, prices and points directly on the surface.
- **Do** show hover as a change of background (ink-800), not a rise or a glow.
- **Do** use the drawn shirt with a round royal add marker for empty squad slots, and frameless photos for players on the pitch.
- **Do** open player details in the centred, focus-trapped dialog.
- **Do** build RTL with logical properties (start/end) and mirror directional icons.
- **Do** gate every animation behind prefers-reduced-motion.

### Don't:
- **Don't** put a background, plate, chip or pill behind ordinary text, names, figures, crests or scores.
- **Don't** add starfields, floodlight glows on the page, gradients outside the four named places, glow shadows or decorative bars under titles.
- **Don't** use green, red or amber as brand, category or decorative colour.
- **Don't** add a second typeface (display, condensed or numeral) or an eyebrow/kicker label above a heading.
- **Don't** introduce radii outside 6px, 10px, 16px and full.
- **Don't** use the UEFA logo, starball or any copy of UEFA, Sport5 or UEFA Fantasy artwork.
- **Don't** mark notices with a coloured side stripe; use a full border and tint.
- **Don't** use glassmorphism or purple gradients.
- **Don't** add new authored motion beyond the press; entrances stay functional.
