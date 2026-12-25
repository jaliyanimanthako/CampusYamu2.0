# Chathura's TODO

## 1. "Career research ready" box squeezes the course chat (found 2026-12-25)

**What happens**

On a course page, once career research has finished, a "Career research ready" box (label + summary) sits between
the chat messages and the "Ask a question…" box, and it never goes away. The chat panel has a fixed height, so the
box takes space from the messages:

| Screen | Message area without the box | With the box |
|---|---|---|
| Desktop 1280×900 | 508px | 260px |
| Laptop 1280×700 | 380px | **160px** |
| Phone 390×844 | 470px | 222px |

(The box was about 236px tall with a 4-sentence summary.) Students see only a line or two of each answer and have to
scroll inside a small window.

**It shows on every visit, not only after a search**

The page loads any saved research for the course as soon as it opens, so the box appears every time that course is
opened. The summary has no length limit, so the box can be even taller than above.

**Where**

- `frontend/src/components/CourseDetailView.tsx`, around line 566 (`job?.state === "done" && outlookOverall`)
- `frontend/src/styles/app.css`: `.chat` (line 456) and `.research` (line 490)

**Expected**

After the research finishes, and when coming back to a course that already has research, the chat's message area
keeps about the same height as before, on desktop and on a phone.
