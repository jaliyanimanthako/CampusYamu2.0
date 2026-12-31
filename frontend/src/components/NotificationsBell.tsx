import { useCallback, useEffect, useRef, useState } from "react";
import { getAnnouncements, getMyNotifications, markNotificationsRead } from "../api/client.ts";
import type { RecentAnnouncement, StudentNotification } from "../api/types.ts";
import { useMockupI18n } from "../i18n/mockupI18n.tsx";
import { cx } from "../styles/tiles/cx.ts";
import { pickText } from "../utils/pickText.ts";

const c = cx();

interface NotificationsBellProps {
  signedIn: boolean;
}

type BellTab = "notifications" | "announcements";

function fmtRelative(iso?: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const diffMin = Math.floor((Date.now() - d.getTime()) / 60_000);
  if (diffMin < 1) return "Just now";
  if (diffMin < 60) return `${diffMin}m ago`;
  const diffHr = Math.floor(diffMin / 60);
  if (diffHr < 24) return `${diffHr}h ago`;
  const diffDay = Math.floor(diffHr / 24);
  if (diffDay < 7) return `${diffDay}d ago`;
  return d.toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

export function NotificationsBell({ signedIn }: NotificationsBellProps) {
  const { lang } = useMockupI18n();
  const [open, setOpen] = useState(false);
  // null until the student picks one: the account loads after the bell, so the first tab can't be fixed at the start
  const [picked, setPicked] = useState<BellTab | null>(null);
  const tab: BellTab = signedIn ? (picked ?? "notifications") : "announcements";
  const [notifications, setNotifications] = useState<StudentNotification[]>([]);
  const [unreadCount, setUnreadCount] = useState(0);
  const [announcements, setAnnouncements] = useState<RecentAnnouncement[]>([]);
  const [loading, setLoading] = useState(false);
  const wrapRef = useRef<HTMLDivElement>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);

  const loadNotifications = useCallback(async () => {
    if (!signedIn) {
      setNotifications([]);
      setUnreadCount(0);
      return;
    }
    try {
      const res = await getMyNotifications(50);
      setNotifications(res.notifications ?? []);
      setUnreadCount(res.unread_count ?? 0);
    } catch {
      // Keep existing state on transient errors
    }
  }, [signedIn]);

  const loadAnnouncements = useCallback(async () => {
    try {
      const list = await getAnnouncements();
      setAnnouncements(list ?? []);
    } catch {
      // Keep existing state on transient errors
    }
  }, []);

  useEffect(() => {
    void loadNotifications();
    void loadAnnouncements();
    if (!signedIn) return;
    const id = window.setInterval(() => {
      void loadNotifications();
    }, 180_000);
    return () => window.clearInterval(id);
  }, [signedIn, loadNotifications, loadAnnouncements]);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      setOpen(false);
      buttonRef.current?.focus();
    };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  const handleToggle = () => {
    const next = !open;
    setOpen(next);
    if (next) {
      setLoading(true);
      void Promise.all([loadNotifications(), loadAnnouncements()]).finally(() => setLoading(false));
    }
  };

  const handleMarkOne = async (item: StudentNotification) => {
    if (item.read_at) return;
    const now = new Date().toISOString();
    setNotifications((prev) =>
      prev.map((n) => (n.id === item.id ? { ...n, read_at: now } : n)),
    );
    setUnreadCount((c) => Math.max(0, c - 1));
    try {
      const res = await markNotificationsRead({ id: item.id });
      setUnreadCount(res.unread_count);
    } catch {
      void loadNotifications();
    }
  };

  const handleMarkAll = async () => {
    if (unreadCount === 0) return;
    const now = new Date().toISOString();
    setNotifications((prev) => prev.map((n) => (n.read_at ? n : { ...n, read_at: now })));
    setUnreadCount(0);
    try {
      const res = await markNotificationsRead({ all: true });
      setUnreadCount(res.unread_count);
    } catch {
      void loadNotifications();
    }
  };

  const empty = (text: string) => <p className={c("muted sm wait")}>{text}</p>;

  return (
    <div ref={wrapRef} className={c("bell")}>
      <button
        ref={buttonRef}
        type="button"
        className={c("ib")}
        aria-label={unreadCount > 0 ? `Notifications, ${unreadCount} new` : "Notifications and announcements"}
        aria-expanded={open}
        aria-haspopup="dialog"
        onClick={handleToggle}
      >
        <svg viewBox="0 0 24 24" aria-hidden="true">
          <path d="M6 9a6 6 0 0 1 12 0c0 6 2 7 2 7H4s2-1 2-7M10 20a2 2 0 0 0 4 0" />
        </svg>
        {unreadCount > 0 && <span className={c("new")} />}
      </button>

      {open && (
        <div role="dialog" aria-label="Notifications and announcements" className={c("panel")}>
          <div className={c("tabs")}>
            {signedIn && (
              <button type="button" aria-pressed={tab === "notifications"} onClick={() => setPicked("notifications")}>
                Notifications
                {unreadCount > 0 && <small>{unreadCount}</small>}
              </button>
            )}
            <button type="button" aria-pressed={tab === "announcements"} onClick={() => setPicked("announcements")}>
              Announcements
            </button>
          </div>
          {tab === "notifications" && unreadCount > 0 && (
            <button type="button" className={c("link")} onClick={() => void handleMarkAll()}>
              Mark all read
            </button>
          )}
          <div className={c("notes")}>
            {loading && notifications.length === 0 && announcements.length === 0
              ? empty("Loading…")
              : tab === "notifications"
                ? notifications.length === 0
                  ? empty("No notifications yet.")
                  : notifications.map((n) => (
                      <button
                        key={n.id}
                        type="button"
                        className={c("note", !n.read_at && "fresh", n.level === "warning" && "warn")}
                        aria-label={n.read_at ? undefined : `New: ${pickText(lang, n.title_en, n.title_si, n.title_ta)}. ${pickText(lang, n.body_en, n.body_si, n.body_ta)}`}
                        onClick={() => void handleMarkOne(n)}
                      >
                        <b>
                          {pickText(lang, n.title_en, n.title_si, n.title_ta)}
                          <small>{fmtRelative(n.created_at)}</small>
                        </b>
                        <span className={c("muted")}>{pickText(lang, n.body_en, n.body_si, n.body_ta)}</span>
                      </button>
                    ))
                : announcements.length === 0
                  ? empty("No announcements in the last 30 days.")
                  : announcements.map((a) => (
                      <div key={a.id} className={c("note", a.level === "warning" && "warn", !a.active && "old")}>
                        <b>
                          {a.level === "warning" ? "Important notice" : "Announcement"}
                          <small>
                            {a.active ? "" : "Ended · "}
                            {fmtRelative(a.starts_at)}
                          </small>
                        </b>
                        <span className={c("muted")}>{pickText(lang, a.text_en, a.text_si, a.text_ta)}</span>
                      </div>
                    ))}
          </div>
        </div>
      )}
    </div>
  );
}
