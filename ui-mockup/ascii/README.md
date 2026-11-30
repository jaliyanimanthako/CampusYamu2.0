# CampusYamu · ASCII poster edition

A backup UI idea for CampusYamu, kept apart from the main mockup in `ui-mockup/public`. It has its own theme and
calls no API: the report is a saved real one and the chat answers are canned.

Open it at `http://localhost:5173/ascii/` (run `node server.js` in `ui-mockup`), or open `index.html` straight
from disk. Both pages work offline.

- `index.html`: the home page. The same sections as the main mockup's home page, each laid out a different way
  (no pairs of side-by-side boxes):
  - Hero: one wide night poster with "find the course that fits you." and the halftone graduate, and a rotated
    mustard sticker stuck over its corner.
  - How it works: one stage, pinned while you scroll; the drawing swaps for each step and splits apart before it
    settles, the step text sits on it, and a tilted mustard card shows a small preview of that screen.
  - Courses: no frame; an index of the nine areas, the area's drawing straight on the page, and its real counts.
  - The assistant: the conversation as big type on the page (it plays on its own, or tap a question), the
    promises in three columns.
  - Questions, then the page turns mustard edge to edge for "ready? yamu." with a lens on the astronaut.
- `app.html`: the app, sign-in to account. Every screen is built from two poster cards: **night** (a stretched
  halftone whose blue/mustard colour split grows as an estimate gets less sure, with display type split the same
  way) and **mustard** (the drawing in navy characters, with a lens that shows the original). Screens: sign-in →
  results form (a night poster per step, fields on mustard, ASCII Z-score dial) → analysing (the picture sharpens as
  the five checks finish) → courses (hero, stat posters, a chance strip, a campus map of Sri Lanka in split bars that
  filters the list, a course field with a lens, then cards: strong chances are mustard lens cards, the rest are night
  halftones) → order → course (title, certainty halftone, cut-off line, handbook, chat) → account.

Chance bands use only the palette, each with its own shading: strong mustard █, competitive blue ▓, reach
lavender ▒, unlikely faded navy ░.

Light mode: the ☾/☀ button in the top bar (or account → theme) switches it and the choice is kept
(`localStorage` `cy.theme`, dark by default). The page turns warm paper, the night posters become paper posters
printed like a risograph, and mustard stays mustard.

## Files

- `assets/app.css`: the theme, shared by both pages (tokens, the two poster cards, controls, light mode).
- `assets/engine.js`: the drawing engine (`window.CY`): the scene runner, character grids, the stretched halftone
  (`CY.stretch`) and the lens (`CY.lens`), light/dark switching.
- `assets/app.js`: the app's screens and router. State lives in `sessionStorage` for the tab.
- `assets/data.js`: generated from `../mock/report.json`.
- `assets/figs.js`, `assets/figs-home.js`: small copies of `../public/figures/*` as data URLs, so the drawings can
  read their pixels when the pages are opened from disk.
- `assets/logo-mark.svg`: the favicon, a copy of `../public/brand/logo-mark.svg`.
