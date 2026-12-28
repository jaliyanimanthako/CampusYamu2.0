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

---

## 2. PDPA (Sri Lanka Data Protection Act No. 9 of 2022) — Frontend Tasks (added 2026-12-26)

- [x] **Privacy Policy page (`#/privacy`):** Created `LegalView.tsx` with data collected, purpose, third-party/cross-border processors (Supabase, AI/LLM APIs, Google OAuth, Langfuse), retention, and contact `info@podiguide.lk`.
- [x] **Terms of Service page (`#/terms`):** Independent guide disclaimer, AI/estimates disclaimer, acceptable use, and contact `info@podiguide.lk`.
- [x] **Consent notice on `SignInView.tsx`:** Added clickable Terms of Service & Privacy Policy links under the sign-in form.
- [x] **Footer & Account links:** Added links to Privacy Policy, Terms, and `info@podiguide.lk` in `HomeView.tsx` footer and `AccountView.tsx` (including email request button for data/account deletion).
- [x] **In-app Delete my account button (`AccountView.tsx`):** Wired confirmation modal (requires typing `DELETE`) to `DELETE /v1/me` (`{"confirm": "DELETE"}`), handles `403`/`500`/`503` errors, signs out locally (`scope: "local"`), clears client state/cache, navigates to `#/home`, and shows `"Your account was deleted"`.

---

## 3. Announcements & Notifications Section with Popups (added 2026-12-28)

- [ ] **Localized announcement banners (`App.tsx`):** Show `text_si` / `text_ta` based on the student's selected language (falling back to `text_en`) instead of always rendering `text_en`.
- [ ] **Notification & Announcements bell icon + popup (`Shell.tsx`):** Add a clean bell icon with an unread badge in the top bar that opens a **website popup/popover** with two tabs: **Notifications** (per-user) and **Announcements** (site-wide active + recent).
  - Keep urgent (`warning`, non-dismissible) announcements visible as top banners as well.
  - Clicking a notification marks it as read.
  - Include a clear empty state when there are no notifications/announcements.
- [ ] **Read-only for students:** Never show any "Add announcement" or create/edit UI on the student side — only admins can create/manage announcements in `/ctrl` (SSH-tunnel only).
- [ ] **Backend is ready (2026-12-28):** wire `GET /v1/me/notifications` (list + `unread_count`), `POST /v1/me/notifications/read` (`{"id": "..."}` or `{"all": true}`) and `GET /v1/announcements` (active + ended in the last 30 days). Payloads and examples: `docs/API.md` 6.19 to 6.21.
  - Automatic notifications come in English with a `kind` and `detail`, so the app can word them in Sinhala / Tamil.
  - Show the texts as plain text, never as HTML.
- [ ] **`/ctrl` user page:** a "Send notification" button next to the other user actions: `POST /admin/v1/users/{id}/notifications` (title and text in English, optional Sinhala / Tamil, level, reason). See `docs/ADMIN_API.md` section 12.
