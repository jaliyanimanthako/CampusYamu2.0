import { useEffect, useState } from "react";
import { ApiError, deleteMyAccount, getMyChats, getPlans } from "../api/client.ts";
import type { ChatSummary, Me, PublicPlan } from "../api/types.ts";
import { hasLocalAccountToken, isAuthEnabled } from "../auth/supabase.ts";
import { ENABLED_LANGS, useMockupI18n, type LangId } from "../i18n/mockupI18n.tsx";
import { useAppTheme } from "../theme/appTheme.tsx";
import { pad2 } from "../utils/course.ts";
import { AnimalAvatar, type AvatarId } from "./AnimalAvatar.tsx";
import { FigureImg } from "./BrandMark.tsx";

interface AccountViewProps {
  me: Me | null;
  userEmail: string | null;
  userName: string | null;
  avatarId: AvatarId;
  onOpenCourse: (uniCode: string) => void;
  onSignOut: () => void;
  onAccountDeleted: () => void;
}

export function AccountView({
  me,
  userEmail,
  userName,
  avatarId,
  onOpenCourse,
  onSignOut,
  onAccountDeleted,
}: AccountViewProps) {
  const { lang, setLanguage, t } = useMockupI18n();
  const { theme, setTheme } = useAppTheme();
  const [chats, setChats] = useState<ChatSummary[]>([]);
  const [plans, setPlans] = useState<PublicPlan[]>([]);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [confirmText, setConfirmText] = useState("");
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const authOn = isAuthEnabled() || hasLocalAccountToken();

  const handleConfirmDelete = async () => {
    if (confirmText !== "DELETE" || deleting) return;
    setDeleting(true);
    setDeleteError(null);
    try {
      await deleteMyAccount();
      setDeleteOpen(false);
      onAccountDeleted();
    } catch (err) {
      if (err instanceof ApiError && err.status === 403 && err.errors.length > 0) {
        setDeleteError(err.errors.join(" "));
      } else if (err instanceof ApiError && err.status === 0) {
        setDeleteError(err.message);
      } else {
        setDeleteError("Your account was not deleted. Please try again.");
      }
      setDeleting(false);
    }
  };

  useEffect(() => {
    let active = true;
    getPlans()
      .then((list) => {
        if (active) setPlans(list);
      })
      .catch(() => {});
    if (authOn) {
      getMyChats()
        .then((list) => {
          if (active) setChats(list);
        })
        .catch(() => {});
    }
    return () => {
      active = false;
    };
  }, [authOn]);

  const email = userEmail || "student@podiguide.lk";
  const displayName = (userName?.trim() || email.split("@")[0]).trim();

  const meters = [
    {
      label: "Chat questions",
      used: me?.usage?.chat?.used ?? 0,
      limit: me?.usage?.chat?.limit ?? 0,
      bonus: me?.usage?.chat?.bonus ?? 0,
      monthUsed: me?.usage?.chat?.month_used ?? 0,
      monthLimit: me?.usage?.chat?.month_limit ?? 0,
    },
    {
      label: "AI-read searches",
      used: me?.usage?.ai_recommendations?.used ?? me?.usage?.recommendations_llm?.used ?? 0,
      limit: me?.usage?.ai_recommendations?.limit ?? me?.usage?.recommendations_llm?.limit ?? 0,
      bonus: me?.usage?.ai_recommendations?.bonus ?? 0,
      monthUsed: me?.usage?.ai_recommendations?.month_used ?? 0,
      monthLimit: me?.usage?.ai_recommendations?.month_limit ?? 0,
    },
    {
      label: "Career research",
      used: me?.usage?.research?.used ?? 0,
      limit: me?.usage?.research?.limit ?? 0,
      bonus: me?.usage?.research?.bonus ?? 0,
      monthUsed: me?.usage?.research?.month_used ?? 0,
      monthLimit: me?.usage?.research?.month_limit ?? 0,
    },
  ];

  return (
    <>
      <section style={{ display: "flex", alignItems: "end", gap: 20, flexWrap: "wrap" }}>
        <div className="profile-head">
          <AnimalAvatar id={avatarId} size={72} />
          <div>
            <span className="label reveal">{t("account")}</span>
            <h1
              className="reveal"
              style={{ ["--i" as string]: 1, marginTop: 8, fontSize: "clamp(28px, 4vw, 48px)" }}
            >
              {displayName}
            </h1>
            <div className="muted reveal" style={{ ["--i" as string]: 2, marginTop: 6, fontSize: 15 }}>
              {email}
            </div>
          </div>
        </div>
        <button
          type="button"
          className="btn outline reveal"
          style={{ ["--i" as string]: 2, marginLeft: "auto" }}
          onClick={onSignOut}
        >
          {authOn ? "Sign out" : "Back to start"}
        </button>
      </section>

      <h3 style={{ marginTop: 40 }}>Appearance</h3>
      <div className="theme-opts">
        <button
          type="button"
          aria-pressed={theme === "system"}
          onClick={() => setTheme("system")}
        >
          <span className="theme-ic theme-ic-system" aria-hidden="true">
            <svg width="22" height="22" viewBox="0 0 24 24" fill="none">
              <rect x="3" y="4" width="18" height="13" rx="3" stroke="#4F6FE8" strokeWidth="2" />
              <path d="M8 20h8M12 17v3" stroke="#4F6FE8" strokeWidth="2" strokeLinecap="round" />
              <path d="M12 7.5a3 3 0 1 0 0 6v-6z" fill="#F2B84B" />
              <path d="M12 7.5a3 3 0 0 1 0 6v-6z" fill="#C9B8F5" />
            </svg>
          </span>
          <span>System</span>
        </button>
        <button
          type="button"
          aria-pressed={theme === "light"}
          onClick={() => setTheme("light")}
        >
          <span className="theme-ic theme-ic-light" aria-hidden="true">
            <svg width="22" height="22" viewBox="0 0 24 24" fill="none">
              <circle cx="12" cy="12" r="4.5" fill="#F2B84B" />
              <path
                d="M12 2.5v2.2M12 19.3v2.2M4.93 4.93l1.55 1.55M17.52 17.52l1.55 1.55M2.5 12h2.2M19.3 12h2.2M4.93 19.07l1.55-1.55M17.52 6.48l1.55-1.55"
                stroke="#4F6FE8"
                strokeWidth="2"
                strokeLinecap="round"
              />
            </svg>
          </span>
          <span>Light</span>
        </button>
        <button
          type="button"
          aria-pressed={theme === "dark"}
          onClick={() => setTheme("dark")}
        >
          <span className="theme-ic theme-ic-dark" aria-hidden="true">
            <svg width="22" height="22" viewBox="0 0 24 24" fill="none">
              <path
                d="M20.2 14.5A8.2 8.2 0 0 1 9.5 3.8a8.2 8.2 0 1 0 10.7 10.7z"
                fill="#C9B8F5"
              />
              <path
                d="M17.5 4l.8 2.2 2.2.8-2.2.8-.8 2.2-.8-2.2-2.2-.8 2.2-.8z"
                fill="#F2B84B"
              />
            </svg>
          </span>
          <span>Dark</span>
        </button>
      </div>

      {ENABLED_LANGS.length > 1 && (
        <>
          <h3 style={{ marginTop: 40 }}>{t("language")}</h3>
          <div className="lang-opts">
            {ENABLED_LANGS.map((l) => (
              <button
                key={l.id}
                type="button"
                aria-pressed={l.id === lang}
                lang={l.id}
                onClick={() => setLanguage(l.id as LangId)}
              >
                <span className={`glyph g-${l.id}`}>{l.short}</span>
                <span>{l.name}</span>
              </button>
            ))}
          </div>
        </>
      )}

      {authOn && (
        <>
          <div style={{ display: "flex", alignItems: "center", gap: 10, marginTop: 48, flexWrap: "wrap" }}>
            <h3 style={{ margin: 0 }}>Today&apos;s use</h3>
            {me?.plan && (
              <span className="chip ink">
                {me.plan.name} plan
                {me.plan.ends_at ? ` · ends ${me.plan.ends_at.slice(0, 10)}` : ""}
              </span>
            )}
          </div>
          <div className="me-grid">
            {meters.map((m, idx) => {
              const pct = m.limit > 0 ? Math.min(100, (m.used / m.limit) * 100) : 0;
              return (
                <div
                  key={m.label}
                  className="card meter reveal"
                  style={{ ["--i" as string]: idx + 1 }}
                >
                  <span className="mono faint">{m.label}</span>
                  <div className="value num">
                    {m.used}
                    <small> / {m.limit > 0 ? m.limit : "∞"}</small>
                  </div>
                  {(m.bonus > 0 || m.monthLimit > 0) && (
                    <div className="muted" style={{ fontSize: 12.5 }}>
                      {m.bonus > 0 ? `+${m.bonus} bonus today` : ""}
                      {m.bonus > 0 && m.monthLimit > 0 ? " · " : ""}
                      {m.monthLimit > 0 ? `${m.monthUsed}/${m.monthLimit} this month` : ""}
                    </div>
                  )}
                  <div className="track">
                    <i style={{ width: `${pct}%` }} />
                  </div>
                </div>
              );
            })}
          </div>
        </>
      )}

      {(() => {
        const currentPlan = plans.find((p) => me?.plan?.id === p.id) ?? plans.find((p) => p.is_default);
        if (!currentPlan) return null;
        return (
          <>
            <h3 style={{ marginTop: 32 }}>Current plan</h3>
            <div className="me-grid">
              <div className="card meter">
                <div style={{ display: "flex", justifyContent: "space-between", gap: 8, alignItems: "center" }}>
                  <strong>{currentPlan.name}</strong>
                  <span className="chip ink">Current</span>
                </div>
                <div className="muted" style={{ fontSize: 13 }}>
                  {currentPlan.price_lkr != null || currentPlan.price_usd != null
                    ? `${currentPlan.price_lkr != null ? `LKR ${currentPlan.price_lkr}` : `$${currentPlan.price_usd}`}${currentPlan.billing_interval ? ` / ${currentPlan.billing_interval}` : ""}`
                    : "Free"}
                </div>
                {currentPlan.description && (
                  <p className="muted" style={{ margin: "4px 0 0", fontSize: 13 }}>
                    {currentPlan.description}
                  </p>
                )}
              </div>
            </div>
          </>
        );
      })()}

      <h2 className="reveal" style={{ marginTop: authOn ? 0 : 40, marginBottom: 20 }}>
        Your course <span className="accent">chats.</span>
      </h2>

      {chats.length > 0 ? (
        <div className="chat-list">
          {chats.map((c, i) => (
            <a
              key={c.uni_code}
              className="chat-item reveal"
              style={{ ["--i" as string]: i }}
              href={`#/course/${c.uni_code}`}
              onClick={(e) => {
                e.preventDefault();
                onOpenCourse(c.uni_code);
              }}
            >
              <span className="mono">{pad2(i + 1)}</span>
              <div style={{ minWidth: 0, flex: 1 }}>
                <b style={{ fontWeight: 550 }}>{c.course_name}</b>{" "}
                <span className="faint">· {c.university}</span>
              </div>
              <span className="chip plain">{c.messages} messages</span>
            </a>
          ))}
        </div>
      ) : (
        <div className="card empty reveal">
          <FigureImg name="empty-chats" />
          <p style={{ margin: 0 }}>No chats yet. Open a course and ask a question.</p>
        </div>
      )}

      <section className="card panel reveal" style={{ marginTop: 40 }}>
        <h3 style={{ margin: "0 0 8px" }}>Data &amp; privacy</h3>
        <p className="muted" style={{ margin: "0 0 14px", fontSize: 14 }}>
          Read how PodiGuide handles your information, request a copy of your data by email, or permanently delete your account.
        </p>
        <div style={{ display: "flex", gap: 12, flexWrap: "wrap", alignItems: "center" }}>
          <a href="#/privacy" className="btn sm outline">
            Privacy Policy
          </a>
          <a href="#/terms" className="btn sm outline">
            Terms of Service
          </a>
          <a
            href="mailto:info@podiguide.lk?subject=Data%20export%20request"
            className="btn sm outline"
          >
            Request my data
          </a>
          {authOn && (
            <button
              type="button"
              className="btn sm outline"
              style={{ color: "#E5484D", borderColor: "#E5484D" }}
              onClick={() => {
                setConfirmText("");
                setDeleteError(null);
                setDeleteOpen(true);
              }}
            >
              Delete my account
            </button>
          )}
        </div>
      </section>

      {deleteOpen && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="delete-account-title"
          style={{
            position: "fixed",
            inset: 0,
            zIndex: 70,
            background: "rgba(11, 14, 43, 0.55)",
            display: "grid",
            placeItems: "center",
            padding: 16,
          }}
          onClick={() => {
            if (!deleting) setDeleteOpen(false);
          }}
        >
          <div
            className="card panel"
            style={{ maxWidth: 440, width: "100%", display: "grid", gap: 14 }}
            onClick={(e) => e.stopPropagation()}
          >
            <h3 id="delete-account-title" style={{ margin: 0 }}>
              Delete your account?
            </h3>
            <p className="muted" style={{ margin: 0, fontSize: 14, lineHeight: 1.6 }}>
              This permanently deletes your sign-in, saved results, shortlist, course chats, and usage history.
              It cannot be undone.
            </p>
            <div className="field">
              <label htmlFor="delete-confirm">
                Type <strong>DELETE</strong> to confirm
              </label>
              <input
                id="delete-confirm"
                className="input"
                type="text"
                autoComplete="off"
                placeholder="DELETE"
                value={confirmText}
                disabled={deleting}
                onChange={(e) => setConfirmText(e.target.value)}
              />
            </div>
            {deleteError && (
              <div className="field-err" role="alert">
                {deleteError}
              </div>
            )}
            <div style={{ display: "flex", gap: 10, justifyContent: "flex-end", flexWrap: "wrap" }}>
              <button
                type="button"
                className="btn sm outline"
                disabled={deleting}
                onClick={() => setDeleteOpen(false)}
              >
                Cancel
              </button>
              <button
                type="button"
                className="btn sm"
                style={{ background: "#E5484D", color: "#fff" }}
                disabled={confirmText !== "DELETE" || deleting}
                onClick={() => void handleConfirmDelete()}
              >
                {deleting ? "Deleting…" : "Delete permanently"}
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}
