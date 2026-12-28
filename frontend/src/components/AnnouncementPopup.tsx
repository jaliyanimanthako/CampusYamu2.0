import { useEffect, useRef, useState } from "react";
import type { SiteAnnouncement } from "../api/types.ts";
import { useMockupI18n } from "../i18n/mockupI18n.tsx";
import { pickText } from "../utils/pickText.ts";

const VISIT_KEY = "cy_seen_announcements";

function seenThisVisit(): string[] {
  try {
    return JSON.parse(sessionStorage.getItem(VISIT_KEY) ?? "[]") as string[];
  } catch {
    return [];
  }
}

const TYPING_MS = 5_000;

interface AnnouncementPopupProps {
  /** Showing now; undefined until the site status has loaded. */
  announcements?: SiteAnnouncement[];
  /** Closed for good on this device. */
  dismissedIds: string[];
  onDismiss: (id: string) => void;
  /** Wait: another popup is open or a search is running. */
  hold: boolean;
}

/**
 * Announcements as a popup, one at a time: when the student arrives, and the moment a new one is published. A normal
 * one waits until the student has stopped typing for a few seconds; a warning doesn't. "Got it" closes a dismissible
 * one for good on this device; one that can't be dismissed comes back on the next visit (and stays as a banner).
 */
export function AnnouncementPopup({ announcements, dismissedIds, onDismiss, hold }: AnnouncementPopupProps) {
  const { lang } = useMockupI18n();
  const [shown, setShown] = useState<SiteAnnouncement | null>(null);
  const [position, setPosition] = useState(1);
  const [seen, setSeen] = useState(seenThisVisit);
  const cardRef = useRef<HTMLDivElement>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const typedAt = useRef(-Infinity);

  const waiting = (announcements ?? []).filter(
    (a) => a.id !== shown?.id && !seen.includes(a.id) && !dismissedIds.includes(a.id),
  );
  const next = waiting.find((a) => a.level === "warning") ?? waiting[0];

  useEffect(() => {
    const onInput = () => {
      typedAt.current = performance.now();
    };
    document.addEventListener("input", onInput, true);
    return () => document.removeEventListener("input", onInput, true);
  }, []);

  useEffect(() => {
    if (shown || hold || !next) return;
    const quietIn = next.level === "warning" ? 0 : typedAt.current + TYPING_MS - performance.now();
    if (quietIn <= 0) {
      setPosition(1);
      setShown(next);
      return;
    }
    const id = window.setInterval(() => {
      if (performance.now() - typedAt.current < TYPING_MS) return;
      setPosition(1);
      setShown(next);
    }, 500);
    return () => window.clearInterval(id);
  }, [shown, hold, next]);

  const current = hold ? null : shown;
  const currentId = current?.id;
  useEffect(() => {
    if (!currentId) return;
    const before = document.activeElement as HTMLElement | null;
    // the card, not the button: a student who is still typing must not press "Got it" with the space bar
    cardRef.current?.focus();
    return () => before?.focus?.();
  }, [currentId]);

  if (!current) return null;

  const close = () => {
    const nowSeen = [...seen, current.id];
    setSeen(nowSeen);
    try {
      sessionStorage.setItem(VISIT_KEY, JSON.stringify(nowSeen));
    } catch {
      // ignore storage errors
    }
    if (current.dismissible) onDismiss(current.id);
    setShown(next ?? null);
    setPosition((n) => n + 1);
  };

  const warning = current.level === "warning";
  const total = position + waiting.length;
  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-labelledby="ann-title"
      aria-describedby="ann-text"
      onKeyDown={(e) => {
        if (e.key === "Escape") close();
        if (e.key === "Tab") {
          e.preventDefault(); // the button is the only control: keep the focus in the popup
          buttonRef.current?.focus();
        }
      }}
    >
      <div key={current.id} ref={cardRef} tabIndex={-1} className={`modal-card ann-card${warning ? " warning" : ""}`}>
        <span className="ann-icon" aria-hidden="true">
          <svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
            {warning ? (
              <path d="M12 9v4m0 4h.01M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z" />
            ) : (
              <path d="M3 11v3a1 1 0 0 0 1 1h3l8 4V5L7 9H4a1 1 0 0 0-1 1zM19 9a4 4 0 0 1 0 6M8 15v4a1 1 0 0 0 1 1h2" />
            )}
          </svg>
        </span>
        <h2 id="ann-title">{warning ? "Important notice" : "Announcement"}</h2>
        <p id="ann-text">{pickText(lang, current.text_en, current.text_si, current.text_ta)}</p>
        <button ref={buttonRef} type="button" className="btn" onClick={close}>
          {waiting.length > 0 ? "Next" : "Got it"}
        </button>
        <span className="faint ann-foot">
          {total > 1 ? `${position} of ${total} · ` : ""}You can read this again under the bell.
        </span>
      </div>
    </div>
  );
}
