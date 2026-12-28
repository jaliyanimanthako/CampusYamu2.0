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

interface AnnouncementPopupProps {
  /** Showing now; undefined until the site status has loaded. */
  announcements?: SiteAnnouncement[];
  /** Closed for good on this device. */
  dismissedIds: string[];
  onDismiss: (id: string) => void;
  /** The current page: new announcements open on arrival or on a page change, never while the student is typing. */
  page: string;
  /** Wait: another popup is open or a search is running. */
  hold: boolean;
}

/**
 * Announcements as a popup, one at a time, when the student arrives. "Got it" closes a dismissible one for good on
 * this device; one that can't be dismissed comes back on the next visit (and stays as a banner).
 */
export function AnnouncementPopup({ announcements, dismissedIds, onDismiss, page, hold }: AnnouncementPopupProps) {
  const { lang } = useMockupI18n();
  const [queue, setQueue] = useState<SiteAnnouncement[]>([]);
  const [index, setIndex] = useState(0);
  const [seen, setSeen] = useState(seenThisVisit);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const loaded = announcements !== undefined;
  const current = hold ? undefined : queue[index];

  useEffect(() => {
    if (!loaded || hold || current) return;
    setQueue(announcements.filter((a) => !seen.includes(a.id) && !dismissedIds.includes(a.id)));
    setIndex(0);
    // only on arrival and on a page change, not when the status is read again every two minutes
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [page, loaded, hold]);

  const currentId = current?.id;
  useEffect(() => {
    if (!currentId) return;
    const before = document.activeElement as HTMLElement | null;
    buttonRef.current?.focus();
    return () => before?.focus?.();
  }, [currentId]);

  if (!current) return null;

  const close = () => {
    const next = [...seen, current.id];
    setSeen(next);
    try {
      sessionStorage.setItem(VISIT_KEY, JSON.stringify(next));
    } catch {
      // ignore storage errors
    }
    if (current.dismissible) onDismiss(current.id);
    setIndex((i) => i + 1);
  };

  const warning = current.level === "warning";
  const last = index === queue.length - 1;
  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-labelledby="ann-title"
      aria-describedby="ann-text"
      onKeyDown={(e) => {
        if (e.key === "Escape") close();
        if (e.key === "Tab") e.preventDefault(); // the button is the only control: keep the focus in the popup
      }}
    >
      <div key={current.id} className={`modal-card ann-card${warning ? " warning" : ""}`}>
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
          {last ? "Got it" : "Next"}
        </button>
        <span className="faint ann-foot">
          {queue.length > 1 ? `${index + 1} of ${queue.length} · ` : ""}You can read this again under the bell.
        </span>
      </div>
    </div>
  );
}
