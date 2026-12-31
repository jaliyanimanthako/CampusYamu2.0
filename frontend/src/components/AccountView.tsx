import { useEffect, useRef, useState } from "react";
import { ApiError, deleteMyAccount, getMyChats, getPlans } from "../api/client.ts";
import type { ChatSummary, Me, PublicPlan } from "../api/types.ts";
import { hasLocalAccountToken, isAuthEnabled } from "../auth/supabase.ts";
import { ENABLED_LANGS, useMockupI18n, type LangId } from "../i18n/mockupI18n.tsx";
import { cx } from "../styles/tiles/cx.ts";
import page from "../styles/tiles/account.module.css";
import { useAppTheme, type ThemeChoice } from "../theme/appTheme.tsx";
import { AnimalAvatar, type AvatarId } from "./AnimalAvatar.tsx";
import { Crest, linkTo } from "./tiles/parts.tsx";

const c = cx(page);

/** Each choice shows its page colour and its panel colour. */
const THEMES: [ThemeChoice, string, string, string][] = [
  ["system", "System", "#FAF9FF", "#0B0E2B"],
  ["light", "Light", "#FAF9FF", "#DCD0FA"],
  ["dark", "Dark", "#0B0E2B", "#262E88"],
];

/** One block for each question; long limits share twenty blocks. */
function Blocks({ used, limit }: { used: number; limit: number }) {
  const n = limit > 12 ? 20 : limit;
  const filled = used > 0 ? Math.max(1, Math.round((Math.min(used, limit) / limit) * n)) : 0;
  return (
    <u aria-hidden="true">
      {Array.from({ length: n }, (_, i) => (
        <i key={i} className={c(i < filled && "f")} />
      ))}
    </u>
  );
}

interface AccountViewProps {
  me: Me | null;
  userEmail: string | null;
  userName: string | null;
  avatarId: AvatarId;
  onOpenCourse: (uniCode: string) => void;
  onSignOut: () => void;
  onShowTips: () => void;
  onAccountDeleted: () => void;
}

export function AccountView({
  me,
  userEmail,
  userName,
  avatarId,
  onOpenCourse,
  onSignOut,
  onShowTips,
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
  const dialogRef = useRef<HTMLDialogElement>(null);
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
    if (deleteOpen) dialogRef.current?.showModal();
    else dialogRef.current?.close();
  }, [deleteOpen]);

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

  const displayName = userName?.trim() || userEmail?.split("@")[0] || "Guest";
  const plan = plans.find((p) => me?.plan?.id === p.id) ?? plans.find((p) => p.is_default);
  const price =
    plan?.price_lkr != null ? `LKR ${plan.price_lkr}` : plan?.price_usd != null ? `$${plan.price_usd}` : null;

  const meters = [
    {
      label: "Chat questions",
      colour: "lav",
      used: me?.usage?.chat?.used ?? 0,
      limit: me?.usage?.chat?.limit ?? 0,
      bonus: me?.usage?.chat?.bonus ?? 0,
      monthUsed: me?.usage?.chat?.month_used ?? 0,
      monthLimit: me?.usage?.chat?.month_limit ?? 0,
    },
    {
      label: "AI-read searches",
      colour: "blue-ink",
      used: me?.usage?.ai_recommendations?.used ?? me?.usage?.recommendations_llm?.used ?? 0,
      limit: me?.usage?.ai_recommendations?.limit ?? me?.usage?.recommendations_llm?.limit ?? 0,
      bonus: me?.usage?.ai_recommendations?.bonus ?? 0,
      monthUsed: me?.usage?.ai_recommendations?.month_used ?? 0,
      monthLimit: me?.usage?.ai_recommendations?.month_limit ?? 0,
    },
    {
      label: "Career research",
      colour: "mustard",
      used: me?.usage?.research?.used ?? 0,
      limit: me?.usage?.research?.limit ?? 0,
      bonus: me?.usage?.research?.bonus ?? 0,
      monthUsed: me?.usage?.research?.month_used ?? 0,
      monthLimit: me?.usage?.research?.month_limit ?? 0,
    },
  ];

  return (
    <div className={c("page")}>
      <div className={c("who")}>
        <AnimalAvatar id={avatarId} size={104} />
        <div>
          <p className={c("kick")}>Your account</p>
          <h1>{displayName}</h1>
          <p className={c("muted")}>{userEmail ?? "Not signed in. Your results stay on this device."}</p>
        </div>
        <button type="button" className={c("btn line push")} onClick={onSignOut}>
          {authOn ? "Sign out" : "Back to start"}
        </button>
      </div>

      <section className={c("sec")}>
        <h2>Appearance</h2>
        <div className={c("opt")}>
          {THEMES.map(([id, label, left, right]) => (
            <button key={id} type="button" aria-pressed={theme === id} onClick={() => setTheme(id)}>
              <i aria-hidden="true">
                <span style={{ background: left }}>
                  <img src="/brand/logo-whales.svg" alt="" />
                </span>
                <span style={{ background: right }} />
              </i>
              {label}
            </button>
          ))}
        </div>
        <button type="button" className={c("btn line small tips-again")} onClick={onShowTips}>
          Show tips again
        </button>
      </section>

      {ENABLED_LANGS.length > 1 && (
        <section className={c("sec")}>
          <h2>{t("language")}</h2>
          <div className={c("chips")}>
            {ENABLED_LANGS.map((l) => (
              <button
                key={l.id}
                type="button"
                aria-pressed={l.id === lang}
                lang={l.id}
                onClick={() => setLanguage(l.id as LangId)}
              >
                {l.name}
              </button>
            ))}
          </div>
        </section>
      )}

      {authOn && me && (
        <section className={c("sec")}>
          <h2>Today’s use</h2>
          <div className={c("met")}>
            {meters.map((m) => (
              <div key={m.label} style={{ ["--c" as string]: `var(--${m.colour})` }}>
                {m.label}
                <b className={c("num")}>
                  {m.used}
                  <small>{m.limit > 0 ? `of ${m.limit}` : "no daily limit"}</small>
                </b>
                {m.limit > 0 && <Blocks used={m.used} limit={m.limit} />}
                {(m.bonus > 0 || m.monthLimit > 0) && (
                  <p className={c("sm num more")}>
                    {[
                      m.bonus > 0 && `${m.bonus} extra today`,
                      m.monthLimit > 0 && `${m.monthUsed} of ${m.monthLimit} this month`,
                    ]
                      .filter(Boolean)
                      .join(" · ")}
                  </p>
                )}
              </div>
            ))}
          </div>
        </section>
      )}

      {authOn && (
        <section className={c("sec")}>
          <h2>Your course chats</h2>
          <div className={c("cl")}>
            {chats.map((chat) => (
              <a
                key={chat.uni_code}
                {...linkTo(`#/course/${encodeURIComponent(chat.uni_code)}`, () => onOpenCourse(chat.uni_code))}
              >
                <Crest university={chat.university} />
                <span>
                  <b>{chat.course_name}</b>
                  <br />
                  <span className={c("muted sm")}>{chat.university}</span>
                </span>
                <span className={c("tag push")}>
                  {chat.messages} {chat.messages === 1 ? "message" : "messages"}
                </span>
              </a>
            ))}
            {chats.length === 0 && (
              <p className={c("box muted")}>No chats yet. Open a course and ask a question.</p>
            )}
          </div>
        </section>
      )}

      {(plan || authOn) && (
        <section className={c("sec two")}>
          {plan && (
            <div className={c("box")}>
              <div className={c("row")}>
                <h3>Current plan: {plan.name}</h3>
              </div>
              <p className={c("muted")}>
                {price ? `${price}${plan.billing_interval ? ` a ${plan.billing_interval}` : ""}` : "Free"}
                {me?.plan?.ends_at ? `. Ends ${me.plan.ends_at.slice(0, 10)}` : ""}
                {plan.description ? `. ${plan.description}` : ""}
              </p>
              <span className={c("tag band b-strong")}>Current</span>
            </div>
          )}
          {authOn && (
            <div className={c("box")}>
              <h3>Delete account</h3>
              <p className={c("muted")}>Permanently delete your account and everything saved in it.</p>
              <button
                type="button"
                className={c("btn line small bad")}
                onClick={() => {
                  setConfirmText("");
                  setDeleteError(null);
                  setDeleteOpen(true);
                }}
              >
                Delete my account
              </button>
            </div>
          )}
        </section>
      )}

      <dialog
        ref={dialogRef}
        aria-labelledby="delete-account-title"
        onClose={() => setDeleteOpen(false)}
        onCancel={(e) => {
          if (deleting) e.preventDefault();
        }}
      >
        <form
          className={c("del")}
          onSubmit={(e) => {
            e.preventDefault(); // the Enter key must not delete anything: only the button does
          }}
        >
          <h2 id="delete-account-title">Delete your account?</h2>
          <p className={c("muted")}>
            This permanently deletes your sign-in, saved results, list, course chats and usage history. It can’t be
            undone.
          </p>
          <div className={c("field")}>
            <label htmlFor="delete-confirm">Type DELETE to confirm</label>
            <input
              id="delete-confirm"
              className={c("input")}
              type="text"
              autoComplete="off"
              placeholder="DELETE"
              value={confirmText}
              disabled={deleting}
              onChange={(e) => setConfirmText(e.target.value)}
            />
          </div>
          {deleteError && (
            <p className={c("err")} role="alert">
              {deleteError}
            </p>
          )}
          <div className={c("row")}>
            <button type="button" className={c("btn line small push")} disabled={deleting} onClick={() => setDeleteOpen(false)}>
              Keep my account
            </button>
            <button
              type="button"
              className={c("btn line small bad")}
              disabled={confirmText !== "DELETE" || deleting}
              onClick={() => void handleConfirmDelete()}
            >
              {deleting ? "Deleting…" : "Delete permanently"}
            </button>
          </div>
        </form>
      </dialog>
    </div>
  );
}
