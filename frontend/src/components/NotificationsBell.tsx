import { useCallback, useEffect, useRef, useState } from "react";
import { getAnnouncements, getMyNotifications, markNotificationsRead } from "../api/client.ts";
import type { RecentAnnouncement, StudentNotification } from "../api/types.ts";
import { useMockupI18n } from "../i18n/mockupI18n.tsx";

interface NotificationsBellProps {
  signedIn: boolean;
}

type BellTab = "notifications" | "announcements";

function pickText(
  lang: string,
  en: string,
  si?: string | null,
  ta?: string | null,
): string {
  if (lang === "si" && si) return si;
  if (lang === "ta" && ta) return ta;
  return en;
}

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
  const [tab, setTab] = useState<BellTab>(signedIn ? "notifications" : "announcements");
  const [notifications, setNotifications] = useState<StudentNotification[]>([]);
  const [unreadCount, setUnreadCount] = useState(0);
  const [announcements, setAnnouncements] = useState<RecentAnnouncement[]>([]);
  const [loading, setLoading] = useState(false);
  const wrapRef = useRef<HTMLDivElement>(null);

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
      if (e.key === "Escape") setOpen(false);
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

  return (
    <div ref={wrapRef} style={{ position: "relative" }}>
      <button
        type="button"
        className="icon-btn"
        aria-label={
          unreadCount > 0
            ? `Notifications (${unreadCount} unread)`
            : "Notifications and announcements"
        }
        aria-expanded={open}
        aria-haspopup="dialog"
        onClick={handleToggle}
        style={{ position: "relative" }}
      >
        <svg
          width="19"
          height="19"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.8"
          strokeLinecap="round"
          strokeLinejoin="round"
          aria-hidden="true"
        >
          <path d="M18 8a6 6 0 0 0-12 0c0 7-3 9-3 9h18s-3-2-3-9" />
          <path d="M13.73 21a2 2 0 0 1-3.46 0" />
        </svg>
        {unreadCount > 0 && (
          <span
            className="num"
            style={{
              position: "absolute",
              top: 2,
              right: 2,
              minWidth: 16,
              height: 16,
              padding: "0 4px",
              borderRadius: 999,
              background: "#E5484D",
              color: "#fff",
              fontSize: 10,
              fontWeight: 700,
              lineHeight: "16px",
              textAlign: "center",
            }}
          >
            {unreadCount > 99 ? "99+" : unreadCount}
          </span>
        )}
      </button>

      {open && (
        <div
          role="dialog"
          aria-label="Notifications and announcements"
          className="card"
          style={{
            position: "fixed",
            top: 76,
            right: 16,
            left: "auto",
            width: "min(380px, calc(100vw - 32px))",
            maxHeight: "min(520px, calc(100dvh - 110px))",
            display: "flex",
            flexDirection: "column",
            padding: 0,
            overflow: "hidden",
            zIndex: 65,
            boxShadow: "var(--shadow-hover)",
          }}
        >
          <div
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              gap: 8,
              padding: "12px 14px",
              borderBottom: "1px solid var(--line-soft)",
            }}
          >
            <div style={{ display: "flex", gap: 6 }}>
              {signedIn && (
                <button
                  type="button"
                  className={`btn sm ${tab === "notifications" ? "" : "outline"}`}
                  onClick={() => setTab("notifications")}
                  style={{ height: 32, padding: "0 12px", fontSize: 13 }}
                >
                  Notifications{unreadCount > 0 ? ` (${unreadCount})` : ""}
                </button>
              )}
              <button
                type="button"
                className={`btn sm ${tab === "announcements" ? "" : "outline"}`}
                onClick={() => setTab("announcements")}
                style={{ height: 32, padding: "0 12px", fontSize: 13 }}
              >
                Announcements
              </button>
            </div>
            {tab === "notifications" && signedIn && unreadCount > 0 && (
              <button
                type="button"
                className="faint"
                style={{
                  background: "none",
                  border: 0,
                  padding: "4px 6px",
                  fontSize: 12,
                  fontWeight: 600,
                  cursor: "pointer",
                  color: "var(--blue-ink)",
                }}
                onClick={() => void handleMarkAll()}
              >
                Mark all read
              </button>
            )}
          </div>

          <div style={{ overflowY: "auto", padding: 10, display: "grid", gap: 8 }}>
            {loading && notifications.length === 0 && announcements.length === 0 ? (
              <p className="muted" style={{ margin: "20px 0", textAlign: "center", fontSize: 13.5 }}>
                Loading…
              </p>
            ) : tab === "notifications" ? (
              notifications.length === 0 ? (
                <p className="muted" style={{ margin: "24px 12px", textAlign: "center", fontSize: 13.5 }}>
                  No notifications yet.
                </p>
              ) : (
                notifications.map((n) => {
                  const unread = !n.read_at;
                  const title = pickText(lang, n.title_en, n.title_si, n.title_ta);
                  const body = pickText(lang, n.body_en, n.body_si, n.body_ta);
                  return (
                    <button
                      key={n.id}
                      type="button"
                      onClick={() => void handleMarkOne(n)}
                      style={{
                        textAlign: "left",
                        border: "1px solid var(--line-soft)",
                        borderLeft: n.level === "warning" ? "3px solid #E5484D" : "3px solid var(--blue)",
                        borderRadius: 12,
                        padding: "10px 12px",
                        background: unread ? "var(--lilac-2)" : "var(--surface)",
                        cursor: unread ? "pointer" : "default",
                        display: "grid",
                        gap: 4,
                        width: "100%",
                      }}
                    >
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                        <strong style={{ fontSize: 13.5, color: "var(--ink)", display: "flex", alignItems: "center", gap: 6 }}>
                          {unread && (
                            <span
                              aria-label="Unread"
                              style={{
                                width: 7,
                                height: 7,
                                borderRadius: "50%",
                                background: "var(--blue)",
                                flex: "none",
                              }}
                            />
                          )}
                          {title}
                        </strong>
                        <span className="faint" style={{ fontSize: 11, whiteSpace: "nowrap" }}>
                          {fmtRelative(n.created_at)}
                        </span>
                      </div>
                      <span className="muted" style={{ fontSize: 13, lineHeight: 1.5, whiteSpace: "pre-line" }}>
                        {body}
                      </span>
                    </button>
                  );
                })
              )
            ) : announcements.length === 0 ? (
              <p className="muted" style={{ margin: "24px 12px", textAlign: "center", fontSize: 13.5 }}>
                No announcements in the last 30 days.
              </p>
            ) : (
              announcements.map((a) => {
                const text = pickText(lang, a.text_en, a.text_si, a.text_ta);
                return (
                  <div
                    key={a.id}
                    style={{
                      border: "1px solid var(--line-soft)",
                      borderLeft: a.level === "warning" ? "3px solid #E5484D" : "3px solid var(--blue)",
                      borderRadius: 12,
                      padding: "10px 12px",
                      background: "var(--surface)",
                      opacity: a.active ? 1 : 0.72,
                      display: "grid",
                      gap: 6,
                    }}
                  >
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                      <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
                        {a.level === "warning" && (
                          <span className="chip" style={{ fontSize: 10.5, height: 20 }}>
                            Warning
                          </span>
                        )}
                        {!a.active && (
                          <span className="chip plain" style={{ fontSize: 10.5, height: 20 }}>
                            Ended
                          </span>
                        )}
                      </div>
                      <span className="faint" style={{ fontSize: 11 }}>
                        {fmtRelative(a.starts_at)}
                      </span>
                    </div>
                    <span className="muted" style={{ fontSize: 13, lineHeight: 1.5, whiteSpace: "pre-line", color: "var(--ink)" }}>
                      {text}
                    </span>
                  </div>
                );
              })
            )}
          </div>
        </div>
      )}
    </div>
  );
}
