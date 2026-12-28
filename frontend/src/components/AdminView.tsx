import { useCallback, useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import type { SupabaseClient } from "@supabase/supabase-js";
import {
  ADMIN_API_BASE,
  adminApi,
  adminFetch,
  buildQuery,
  createAdminSupabaseClient,
  type AdminAuthConfig,
  type AdminBookUpload,
  type AdminCard,
  type AdminCategory,
  type AdminEditionsResponse,
  type AdminFinding,
  type AdminMe,
  type AdminReview,
  type AdminRun,
  type AdminStatus,
  type AdminUsageResponse,
} from "../api/adminClient.ts";
import { ThemeToggleButton } from "../theme/appTheme.tsx";
import { BrandMark } from "./BrandMark.tsx";
import { AdminUsersTab } from "./admin/AdminUsersTab.tsx";
import { AdminPlansTab } from "./admin/AdminPlansTab.tsx";
import { AdminSiteTab } from "./admin/AdminSiteTab.tsx";
import { AdminCostsTab } from "./admin/AdminCostsTab.tsx";
import { AdminDeployTab } from "./admin/AdminDeployTab.tsx";
import type { AdminSiteOverview } from "../api/adminClient.ts";

interface AdminViewProps {
  onExitAdmin: () => void;
  onToast: (msg: string) => void;
}

type AdminTab = "update" | "users" | "plans" | "site" | "costs" | "usage" | "deploy";
type ReviewTab = "findings" | "cards" | "categories";

const STAGES: readonly [string, string][] = [
  ["preflight", "Preflight"],
  ["convert", "Convert"],
  ["verify", "AI reader"],
  ["rules", "Rules"],
  ["ai_rules", "AI rules"],
  ["review", "Your review"],
  ["build", "Build"],
  ["tests", "Tests"],
  ["go_live", "Go live?"],
  ["swap", "Swap"],
  ["load", "Neo4j"],
  ["done", "Done"],
];
const HUMAN_STAGES = new Set(["review", "go_live"]);

const FEATURE_COLOR: Record<string, string> = {
  "Course chat": "var(--blue)",
  Recommendations: "var(--lav)",
  "Career research": "var(--mustard)",
  "Handbook update": "var(--navy)",
  "Graph chatbot": "#8FA6FF",
  "Model checks": "var(--faint)",
  Other: "var(--line)",
};

const fmtMoney = (v?: number | null) => {
  const n = Number(v || 0);
  return n >= 1 ? `$${n.toFixed(2)}` : n > 0 ? `$${n.toFixed(4)}` : "$0.00";
};

const fmtInt = (v?: number | null) => Number(v || 0).toLocaleString("en");

const plainHandbookText = (text: string) =>
  String(text || "")
    .replace(/\*\*/g, "")
    .replace(/^\s*-\s+/gm, "• ")
    .replace(/^\s*•\s*$/gm, "");

export function AdminView({ onExitAdmin, onToast }: AdminViewProps) {
  const [sb, setSb] = useState<SupabaseClient | null>(null);
  const [authProblem, setAuthProblem] = useState("");
  const [authUser, setAuthUser] = useState<AdminMe | null>(null);
  const [authError, setAuthError] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [signingIn, setSigningIn] = useState(false);

  const [view, setView] = useState<AdminTab>("update");
  const [selectedUserId, setSelectedUserId] = useState<string | null>(null);
  const [siteOverview, setSiteOverview] = useState<AdminSiteOverview | null>(null);
  const [status, setStatus] = useState<AdminStatus | null>(null);
  const [run, setRun] = useState<AdminRun | null>(null);
  const [review, setReview] = useState<AdminReview | null>(null);
  const [editions, setEditions] = useState<AdminEditionsResponse | null>(null);
  const [usage, setUsage] = useState<AdminUsageResponse | null>(null);

  const [loadingReview, setLoadingReview] = useState(false);
  const [loadingUsage, setLoadingUsage] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [book, setBook] = useState<AdminBookUpload | null>(null);

  const [lines, setLines] = useState<string[]>([]);
  const [reviewTab, setReviewTab] = useState<ReviewTab>("cards");
  const [showDecided, setShowDecided] = useState(false);
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [yesPaid, setYesPaid] = useState(false);
  const [skipNeo4j, setSkipNeo4j] = useState(false);
  const [reloadNeo4j, setReloadNeo4j] = useState(true);
  const [confirmDlg, setConfirmDlg] = useState<{
    title: string;
    message: string;
    confirmLabel: string;
    confirmClass?: string;
    onConfirm: () => void;
  } | null>(null);
  const [days, setDays] = useState(30);

  const fileInputRef = useRef<HTMLInputElement>(null);
  const consoleRef = useRef<HTMLDivElement>(null);
  const streamAbortRef = useRef<AbortController | null>(null);
  const followingRef = useRef(false);
  const authRoundRef = useRef(0);
  const sbRef = useRef<SupabaseClient | null>(null);
  sbRef.current = sb;

  const isRunning = run?.state === "running";
  const yearKey = status?.key || (status?.year || "").replace("/", "_");

  const handleAuthFailure = useCallback(async (msg: string) => {
    authRoundRef.current += 1;
    streamAbortRef.current?.abort();
    followingRef.current = false;
    setAuthError(msg);
    setAuthUser(null);
    setStatus(null);
    setReview(null);
    setRun(null);
    setLines([]);
    setEditions(null);
    setUsage(null);
    setBook(null);
    if (sbRef.current) {
      await sbRef.current.auth.signOut({ scope: "local" }).catch(() => {});
    }
  }, []);

  const onAuthFail = useCallback(
    (msg: string) => {
      void handleAuthFailure(msg);
    },
    [handleAuthFailure],
  );

  const loadEditions = useCallback(
    async (client: SupabaseClient | null) => {
      try {
        const res = await adminApi<AdminEditionsResponse>(
          "/editions",
          client,
          undefined,
          (msg) => void handleAuthFailure(msg),
        );
        setEditions(res);
      } catch (err) {
        setEditions({ editions: [], error: err instanceof Error ? err.message : String(err) });
      }
    },
    [handleAuthFailure],
  );

  const loadReview = useCallback(
    async (client: SupabaseClient | null, yr?: string | null) => {
      setLoadingReview(true);
      try {
        const res = await adminApi<AdminReview>(
          `/review${buildQuery({ year: yr })}`,
          client,
          undefined,
          (msg) => void handleAuthFailure(msg),
        );
        setReview(res);
      } catch (err) {
        setReview({
          available: false,
          findings: [],
          cards: [],
          categories: [],
          error: err instanceof Error ? err.message : String(err),
        });
      } finally {
        setLoadingReview(false);
      }
    },
    [handleAuthFailure],
  );

  const loadUsage = useCallback(
    async (client: SupabaseClient | null, d: number, yr?: string | null) => {
      setLoadingUsage(true);
      try {
        const res = await adminApi<AdminUsageResponse>(
          `/usage${buildQuery({ days: d, year: yr })}`,
          client,
          undefined,
          (msg) => void handleAuthFailure(msg),
        );
        setUsage(res);
      } catch (err) {
        setUsage({
          unavailable: err instanceof Error ? err.message : String(err),
          days: d,
          totals: {
            cost_today: 0,
            cost_7d: 0,
            cost_period: 0,
            students_today: 0,
            students_7d: 0,
            students_period: 0,
            chats_7d: 0,
            recommendations_7d: 0,
            career_7d: 0,
          },
          health: { errors: 0, warnings: 0, calls: 0, problems: [] },
          daily: [],
          features: [],
          models: [],
          students: [],
        });
      } finally {
        setLoadingUsage(false);
      }
    },
    [handleAuthFailure],
  );

  const followRun = useCallback(
    async (runId: string, client: SupabaseClient | null, initialSince = 0, onDone?: () => void) => {
      if (followingRef.current) return;
      followingRef.current = true;
      const ac = new AbortController();
      streamAbortRef.current = ac;
      let since = initialSince;

      const extractField = (block: string, name: string) =>
        block
          .split("\n")
          .filter((l) => l.startsWith(`${name}:`))
          .map((l) => l.slice(name.length + 1).trimStart())
          .join("\n");

      for (let tries = 0; followingRef.current && tries < 5; tries++) {
        try {
          const res = await adminFetch(
            `/runs/${encodeURIComponent(runId)}/events${buildQuery({ since })}`,
            client,
            { headers: { Accept: "text/event-stream" }, signal: ac.signal },
            (msg) => void handleAuthFailure(msg),
          );
          if (!res.ok || !res.body) throw new Error(res.statusText);
          const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
          let buffer = "";
          for (;;) {
            const { value, done } = await reader.read();
            if (done) break;
            buffer += value;
            let end = buffer.indexOf("\n\n");
            while (end >= 0) {
              const block = buffer.slice(0, end);
              buffer = buffer.slice(end + 2);
              const event = extractField(block, "event");
              if (event === "line") {
                const payload = JSON.parse(extractField(block, "data")) as { text: string };
                since += 1;
                setLines((prev) => [...prev, payload.text]);
                tries = 0;
              }
              if (event === "done") {
                followingRef.current = false;
                await reader.cancel().catch(() => {});
                onDone?.();
                return;
              }
              end = buffer.indexOf("\n\n");
            }
          }
        } catch (err) {
          if ((err instanceof DOMException && err.name === "AbortError") || !followingRef.current) {
            return;
          }
        }
        await new Promise((r) => window.setTimeout(r, 1500));
      }
      if (followingRef.current) {
        followingRef.current = false;
        onDone?.();
      }
    },
    [handleAuthFailure],
  );

  const refresh = useCallback(
    async (client: SupabaseClient | null, yr?: string | null, shouldLoadReview = true) => {
      try {
        const [nextStatus, nextRun] = await Promise.all([
          adminApi<AdminStatus>(
            `/status${buildQuery({ year: yr })}`,
            client,
            undefined,
            (msg) => void handleAuthFailure(msg),
          ),
          adminApi<AdminRun>(
            "/runs/current",
            client,
            undefined,
            (msg) => void handleAuthFailure(msg),
          ),
        ]);
        setStatus(nextStatus);
        setRun(nextRun);
        void loadEditions(client);
        const activeKey = nextStatus.key || (nextStatus.year || "").replace("/", "_");
        if (shouldLoadReview && nextStatus.year) {
          void loadReview(client, activeKey);
        }
        if (nextRun?.state === "running" && nextRun.id && !followingRef.current) {
          void followRun(nextRun.id, client, 0, () => {
            void refresh(client, activeKey, true);
          });
        }
      } catch (err) {
        setStatus({ stage: "preflight", error: err instanceof Error ? err.message : String(err) });
      }
    },
    [followRun, handleAuthFailure, loadEditions, loadReview],
  );

  const enterAdmin = useCallback(
    async (client: SupabaseClient | null) => {
      try {
        const me = await adminApi<AdminMe>(
          "/me",
          client,
          undefined,
          (msg) => void handleAuthFailure(msg),
        );
        setAuthUser(me);
        await refresh(client, null, true);
      } catch {
        if (client) return;
        setAuthUser({ id: "", via: "test" });
        await refresh(null, null, true);
      }
    },
    [handleAuthFailure, refresh],
  );

  useEffect(() => {
    document.body.classList.add("admin");
    return () => {
      document.body.classList.remove("admin");
      streamAbortRef.current?.abort();
      followingRef.current = false;
    };
  }, []);

  const enterAdminRef = useRef(enterAdmin);
  enterAdminRef.current = enterAdmin;

  useEffect(() => {
    let active = true;
    async function boot() {
      try {
        const res = await fetch(`${ADMIN_API_BASE}/auth/config`);
        const cfg = (await res.json().catch(() => ({}))) as AdminAuthConfig & {
          errors?: string[];
        };
        if (!res.ok) {
          throw new Error((cfg.errors ?? []).join("; ") || res.statusText);
        }
        if (!active) return;

        if ((cfg.methods ?? []).includes("password") && cfg.supabase_url && cfg.supabase_key) {
          const client = createAdminSupabaseClient(cfg.supabase_url, cfg.supabase_key);
          setSb(client);
          const { data } = await client.auth.getSession();
          if (!active) return;
          if (data.session) {
            await enterAdminRef.current(client);
          }
        } else {
          await enterAdminRef.current(null);
        }
      } catch (err) {
        if (active) {
          setAuthProblem(err instanceof Error ? err.message : "Could not reach admin API.");
        }
      }
    }
    void boot();
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (consoleRef.current) {
      consoleRef.current.scrollTop = consoleRef.current.scrollHeight;
    }
  }, [lines]);

  const handleSignIn = async (e: FormEvent) => {
    e.preventDefault();
    if (!sb) return;
    if (!email.trim() || !password) {
      setAuthError("Enter your email and password.");
      return;
    }
    setSigningIn(true);
    setAuthError("");
    try {
      const { error } = await sb.auth.signInWithPassword({ email: email.trim(), password });
      if (error) {
        setAuthError(
          /invalid login credentials/i.test(error.message)
            ? "Wrong email or password."
            : error.message,
        );
        return;
      }
      await enterAdmin(sb);
    } finally {
      setSigningIn(false);
    }
  };

  const startRun = async (path: string, body: unknown) => {
    try {
      setLines([]);
      const nextRun = await adminApi<AdminRun>(path, sb, body, (msg) => void handleAuthFailure(msg));
      setRun(nextRun);
      void followRun(nextRun.id, sb, 0, () => {
        void refresh(sb, yearKey, true);
      });
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Failed to start");
    }
  };

  const handleUploadBook = async () => {
    const file = fileInputRef.current?.files?.[0];
    if (!file) {
      onToast("Choose the handbook PDF first");
      return;
    }
    setUploading(true);
    try {
      const res = await adminFetch(
        `/books${buildQuery({ name: file.name })}`,
        sb,
        { method: "POST", body: file, headers: { "Content-Type": "application/pdf" } },
        (msg) => void handleAuthFailure(msg),
      );
      const data = (await res.json().catch(() => ({}))) as AdminBookUpload & { errors?: string[] };
      if (!res.ok) throw new Error((data.errors ?? []).join("; ") || res.statusText);
      setBook(data);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Upload failed");
    } finally {
      setUploading(false);
    }
  };

  const handleReviewAction = async (path: string, body: unknown, doneMsg: string) => {
    try {
      await adminApi(
        `${path}${buildQuery({ year: yearKey })}`,
        sb,
        body,
        (msg) => void handleAuthFailure(msg),
      );
      onToast(doneMsg);
      await refresh(sb, yearKey, true);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Action failed");
    }
  };

  const switchToTab = (next: AdminTab) => {
    setView(next);
    if (next !== "users") {
      setSelectedUserId(null);
    }
    if ((next === "usage" || next === "costs") && !usage) {
      void loadUsage(sb, days, yearKey);
    }
  };

  const openUserDetail = (uid: string) => {
    setSelectedUserId(uid);
    setView("users");
  };

  useEffect(() => {
    if (!authUser) return;
    adminApi<AdminSiteOverview>("/site", sb, undefined, onAuthFail)
      .then((res) => setSiteOverview(res))
      .catch(() => {});
  }, [authUser, sb, onAuthFail]);

  const topbar = (
    <header className="topbar">
      <div className="wrap">
        <div className="nav-inner">
          <BrandMark href="#/ctrl" onClick={() => setView("update")} />
          <span className="chip ink admin-tag">Admin</span>
          <div className="nav-right">
            {authUser &&
              (authUser.via === "supabase" ? (
                <button
                  type="button"
                  className="btn outline sm"
                  title={`Signed in as ${authUser.email || "Admin"}`}
                  onClick={() => void handleAuthFailure("")}
                >
                  Sign out
                </button>
              ) : (
                <span className="chip plain">Test mode</span>
              ))}
            <button type="button" className="btn outline sm" onClick={onExitAdmin}>
              Student app
            </button>
            <ThemeToggleButton />
          </div>
        </div>
      </div>
    </header>
  );

  if (!authUser) {
    return (
      <>
        {topbar}
        {authProblem ? (
          <main className="wrap">
            <section className="card">
              <p className="warn-text">{authProblem}</p>
              <p className="muted">
                Start the admin API (<code>make docker-admin</code> or <code>make admin-api</code>),
                then reload this page.
              </p>
            </section>
          </main>
        ) : sb ? (
          <main className="wrap auth-page">
            <section className="auth view-enter">
              <div className="card split">
                <div className="side">
                  <span className="label">PodiGuide admin</span>
                  <h1>
                    Sign in to the
                    <br />
                    <span className="accent">admin panel.</span>
                  </h1>
                  <p className="sub">
                    The yearly handbook update, saved editions, and usage &amp; costs. Use an
                    account that has been made an admin.
                  </p>
                  <form onSubmit={handleSignIn} noValidate>
                    <div className="field">
                      <label htmlFor="admin-email">Email</label>
                      <input
                        className="input"
                        id="admin-email"
                        type="email"
                        autoComplete="username"
                        placeholder="you@example.com"
                        value={email}
                        onChange={(e) => setEmail(e.target.value)}
                      />
                    </div>
                    <div className="field">
                      <label htmlFor="admin-pw">Password</label>
                      <div className="pw-wrap">
                        <input
                          className="input"
                          id="admin-pw"
                          type={showPassword ? "text" : "password"}
                          autoComplete="current-password"
                          placeholder="••••••••"
                          value={password}
                          onChange={(e) => setPassword(e.target.value)}
                        />
                        <button
                          type="button"
                          className="pw-toggle"
                          aria-label={showPassword ? "Hide password" : "Show password"}
                          aria-pressed={showPassword}
                          onClick={() => setShowPassword((v) => !v)}
                        >
                          {showPassword ? (
                            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                              <path d="M17.94 17.94A10.94 10.94 0 0 1 12 20c-7 0-11-8-11-8a21.77 21.77 0 0 1 5.06-5.94" />
                              <path d="M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a21.8 21.8 0 0 1-2.16 3.19" />
                              <path d="M14.12 14.12a3 3 0 1 1-4.24-4.24" />
                              <path d="M1 1l22 22" />
                            </svg>
                          ) : (
                            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                              <path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z" />
                              <circle cx="12" cy="12" r="3" />
                            </svg>
                          )}
                        </button>
                      </div>
                    </div>
                    <button className="btn block" type="submit" disabled={signingIn}>
                      {signingIn ? "Signing in…" : "Sign in"}
                    </button>
                    {authError && (
                      <p className="warn-text" role="alert">
                        {authError}
                      </p>
                    )}
                    <span className="faint">
                      No admin account? Ask the project owner to make yours an admin.
                    </span>
                  </form>
                </div>
                <div className="side fig-side">
                  <div className="fig signin-art" aria-hidden="true">
                    <img src="/figures/signin-journey-long.png" alt="" decoding="async" />
                  </div>
                </div>
              </div>
            </section>
          </main>
        ) : (
          <main className="wrap">
            <section className="card">
              <p className="muted">
                <span className="spinner" /> Loading…
              </p>
            </section>
          </main>
        )}
      </>
    );
  }

  const startRow = book ? (
    <div className="start-row">
      <div className="box book-box">
        <span className="label">Uploaded</span>
        <b>{book.name}</b> · {(Number(book.size || 0) / 1048576).toFixed(1)} MB ·{" "}
        {book.year ? (
          <>
            the <b>{book.year}</b> handbook
          </>
        ) : (
          <span className="warn-text">
            no handbook year found in it: is this the UGC handbook?
          </span>
        )}
      </div>
      <button type="button" className="btn outline" onClick={() => setBook(null)}>
        Choose another
      </button>
      <button
        type="button"
        className="btn"
        disabled={isRunning}
        onClick={() => {
          const bName = book.name;
          setBook(null);
          setStatus((s) => (s ? { ...s, key: null } : s));
          void startRun("/runs", {
            action: "start",
            book: bName,
            yes: yesPaid,
            no_neo4j: skipNeo4j,
          });
        }}
      >
        Start {book.year ? `${book.year} ` : ""}update <span className="arr">→</span>
      </button>
    </div>
  ) : (
    <div className="start-row">
      <input
        ref={fileInputRef}
        className="input"
        type="file"
        accept="application/pdf,.pdf"
      />
      <button
        type="button"
        className="btn"
        disabled={uploading}
        onClick={() => void handleUploadBook()}
      >
        {uploading ? (
          <>
            <span className="spinner" /> Uploading…
          </>
        ) : (
          "Upload PDF"
        )}
      </button>
    </div>
  );

  const renderHero = () => {
    if (!status) {
      return (
        <section className="card">
          <span className="spinner" /> Loading…
        </section>
      );
    }
    if (status.error) {
      return (
        <section className="card">
          <div className="waiting failed">{status.error}</div>
        </section>
      );
    }
    if (!status.year) {
      return (
        <section className="card">
          <span className="label">Yearly handbook update</span>
          <h1>No update in progress</h1>
          {(status.live_year || authUser?.email) && (
            <div className="hero-meta">
              {status.live_year && <span className="chip plain">Live edition: {status.live_year}</span>}
              {authUser?.via === "supabase" && authUser.email && (
                <span className="chip plain">Signed in: {authUser.email}</span>
              )}
            </div>
          )}
          <p className="muted">
            Give the new UGC handbook PDF. The update runs until it needs you (your review, then
            &ldquo;go live?&rdquo;), and nothing live changes before you say go.
          </p>
          {startRow}
          {lines.length > 0 && (
            <div className="console" ref={consoleRef}>
              {lines.join("\n")}
            </div>
          )}
        </section>
      );
    }

    const spent = Number(status.spent_usd || 0);
    const limit = Number(status.limit_usd || 0);
    const pct = limit ? Math.min(100, (spent / limit) * 100) : 0;
    const failed = (status.waiting || "").startsWith("failed:");
    const open = review?.open;
    const reviewDone =
      status.stage === "review" && open && !(open.findings + open.cards + open.categories);
    const switching = run?.kind === "switch";
    const message = isRunning
      ? switching
        ? "Switching the live edition… the output appears below."
        : "Running… the output appears below."
      : status.stage === "done" && status.live_year && status.live_year !== status.year
        ? `${status.year} update finished, but ${status.live_year} is live now (switched under Editions below).`
        : status.stage === "done"
          ? `${status.year} is live.`
          : reviewDone
            ? "Your review is complete. Press Continue to build the knowledge base, run the tests and see what changes for students."
            : (status.waiting || "Ready to continue.").replace(
                /\n\s*(run )?make handbook-\S+.*$/s,
                "",
              );

    const waitCls = isRunning
      ? ""
      : failed
        ? "failed"
        : status.stage === "done" || reviewDone
          ? "done"
          : "";
    const waitIcon = isRunning ? (
      <span className="spinner" />
    ) : failed ? (
      "⛔"
    ) : status.stage === "done" || reviewDone ? (
      "✓"
    ) : (
      "⏸"
    );
    const goLive = status.stage === "go_live" && !isRunning;
    const stageAt = STAGES.findIndex(([id]) => id === status.stage);

    return (
      <section className="card">
        <div className="hero-row">
          <div>
            <span className="label">Yearly handbook update</span>
            <h1>{status.year}</h1>
            <div className="hero-meta">
              <span className="chip">
                {STAGES.find(([id]) => id === status.stage)?.[1] ?? status.stage}
              </span>
              {status.live_year && <span className="chip plain">Live: {status.live_year}</span>}
              {status.book && (
                <span className="chip plain" title={status.book}>
                  {status.book.split("/").pop()}
                </span>
              )}
              {(status.years ?? []).length > 1 && (
                <select
                  className="select"
                  style={{ height: 32, width: "auto", borderRadius: 999, fontSize: 13 }}
                  value={status.key ?? ""}
                  onChange={(e) => {
                    setReview(null);
                    void refresh(sb, e.target.value, true);
                  }}
                >
                  {(status.years ?? []).map((y) => (
                    <option key={y.key} value={y.key}>
                      {y.year}
                    </option>
                  ))}
                </select>
              )}
            </div>
          </div>
          <div className="money">
            <span className="mono muted">Paid steps</span>
            <b className="num">
              ${spent.toFixed(2)} <span className="faint">of ${limit.toFixed(2)}</span>
            </b>
            <div className="bar">
              <i className={spent > limit ? "over" : ""} style={{ width: `${pct}%` }} />
            </div>
          </div>
        </div>

        <div className={`waiting ${waitCls}`}>
          <span className="w-icon">{waitIcon}</span>
          <span>{message}</span>
        </div>

        <div className="stepper">
          {STAGES.map(([id, label], i) => {
            const isDone = status.stage === "done" || i < stageAt;
            const isCurr = i === stageAt && status.stage !== "done";
            const isHuman = HUMAN_STAGES.has(id);
            const cls = [
              isDone ? "done" : isCurr ? "current" : "",
              isHuman ? "human" : "",
              isCurr && isRunning ? "running" : "",
            ]
              .filter(Boolean)
              .join(" ");
            const mark = isDone ? "✓" : isHuman ? "👤" : i + 1;
            return (
              <div key={id} className={`step ${cls}`} title={isHuman ? "needs you" : undefined}>
                <span className="dot">{mark}</span>
                {label}
              </div>
            );
          })}
        </div>

        {status.stage !== "done" && (
          <div className="actions">
            {goLive ? (
              <button
                type="button"
                className="btn good"
                onClick={() =>
                  setConfirmDlg({
                    title: `Put ${status.year} live?`,
                    message: `Put ${status.year} live now? The current live edition is backed up first.`,
                    confirmLabel: "Go live now",
                    confirmClass: "btn sm good",
                    onConfirm: () =>
                      void startRun("/runs", {
                        action: "go_live",
                        year: yearKey,
                        yes: yesPaid,
                        no_neo4j: skipNeo4j,
                      }),
                  })
                }
              >
                Go live now <span className="arr">→</span>
              </button>
            ) : (
              <button
                type="button"
                className="btn"
                disabled={isRunning}
                onClick={() =>
                  void startRun("/runs", {
                    action: "continue",
                    year: yearKey,
                    yes: yesPaid,
                    no_neo4j: skipNeo4j,
                  })
                }
              >
                Continue <span className="arr">→</span>
              </button>
            )}
            <label className="check">
              <input
                type="checkbox"
                checked={yesPaid}
                onChange={(e) => setYesPaid(e.target.checked)}
              />{" "}
              Approve the next paid step if it asks
            </label>
            <label className="check">
              <input
                type="checkbox"
                checked={skipNeo4j}
                onChange={(e) => setSkipNeo4j(e.target.checked)}
              />{" "}
              Skip Neo4j (load it later)
            </label>
          </div>
        )}

        {status.stage === "done" && (
          <details style={{ marginTop: 16 }}>
            <summary className="muted">Start another book</summary>
            {startRow}
          </details>
        )}

        {lines.length > 0 && (
          <div className="console" ref={consoleRef}>
            {lines.map((line, i) => {
              const cls = /^\s*✓/.test(line)
                ? "ok"
                : /^\s*[!$]/.test(line)
                  ? "warn"
                  : /⏸|error/i.test(line)
                    ? "stop"
                    : "";
              return (
                <div key={i} className={cls}>
                  {line}
                </div>
              );
            })}
          </div>
        )}
      </section>
    );
  };

  const renderReview = () => {
    if (!status?.year) return null;
    if (loadingReview && !review) {
      return (
        <section className="card">
          <span className="spinner" /> Loading the review (the first time takes about half a
          minute)…
        </section>
      );
    }
    if (!review?.available) return null;

    const open = review.open ?? { findings: 0, cards: 0, categories: 0 };
    const total = open.findings + open.cards + open.categories;

    const listMap = {
      findings: review.findings,
      cards: review.cards,
      categories: review.categories,
    };
    const allItems = listMap[reviewTab] ?? [];
    const isItemDecided = (item: AdminFinding | AdminCard | AdminCategory) => {
      if (reviewTab === "findings") return Boolean((item as AdminFinding).ack);
      if (reviewTab === "cards") {
        const st = (item as AdminCard).status;
        return st === "approved" || st === "rejected";
      }
      return Boolean((item as AdminCategory).accepted);
    };
    const decidedCount = allItems.filter(isItemDecided).length;
    const shownItems = showDecided ? allItems : allItems.filter((x) => !isItemDecided(x));
    const hiddenCount = showDecided ? 0 : decidedCount;

    const emptyNotice = (fallback: string) =>
      hiddenCount ? (
        <div className="empty">
          Nothing left to decide here. {hiddenCount} decided item
          {hiddenCount > 1 ? "s are" : " is"} hidden: tick &ldquo;Show decided&rdquo; to see or
          change them.
        </div>
      ) : (
        <div className="empty">{fallback}</div>
      );

    return (
      <section className="card">
        <div className="item-head">
          <div>
            <span className="label">Your review</span>
            <h2>
              {total ? `${total} item${total > 1 ? "s" : ""} need your decision` : "Review complete"}
            </h2>
          </div>
          {loadingReview && <span className="spinner" />}
        </div>
        <p className="muted" style={{ margin: "8px 0 0" }}>
          Rules from the code parsers and rules carried over from last year (same text) need no
          approval.{" "}
          {total
            ? "When everything is decided, press Continue."
            : status.stage === "review"
              ? "Press Continue to build and test."
              : ""}
        </p>

        <div className="tabs">
          <button
            type="button"
            className={`tab ${reviewTab === "findings" ? "active" : ""}`}
            onClick={() => setReviewTab("findings")}
          >
            AI-reader findings{" "}
            <span className={`count ${open.findings ? "" : "zero"}`}>{open.findings}</span>
          </button>
          <button
            type="button"
            className={`tab ${reviewTab === "cards" ? "active" : ""}`}
            onClick={() => setReviewTab("cards")}
          >
            Rules written by the AI{" "}
            <span className={`count ${open.cards ? "" : "zero"}`}>{open.cards}</span>
          </button>
          <button
            type="button"
            className={`tab ${reviewTab === "categories" ? "active" : ""}`}
            onClick={() => setReviewTab("categories")}
          >
            New courses&apos; categories{" "}
            <span className={`count ${open.categories ? "" : "zero"}`}>{open.categories}</span>
          </button>
          {decidedCount > 0 && (
            <label className="check show-decided">
              <input
                type="checkbox"
                checked={showDecided}
                onChange={(e) => setShowDecided(e.target.checked)}
              />{" "}
              Show decided ({decidedCount})
            </label>
          )}
        </div>

        <div className="items">
          {reviewTab === "findings" &&
            (shownItems.length === 0
              ? emptyNotice("The AI second reader found nothing to check.")
              : (shownItems as AdminFinding[]).map((f) => (
                  <div key={f.id} className={`item ${f.ack ? "decided" : ""}`}>
                    <div className="item-head">
                      <h3>
                        p.{f.page} · {f.title}
                      </h3>
                      <div className="chips">
                        <span className="chip plain">{f.kind}</span>
                        {f.ack ? (
                          <span className={`chip ${f.ack.verdict === "real" ? "ok" : ""}`}>
                            {f.ack.verdict === "real" ? "Real problem, fixed" : "Not a problem"}
                          </span>
                        ) : (
                          <span className="chip ink">To tick</span>
                        )}
                      </div>
                    </div>
                    <div className="muted">
                      <b>{f.item}</b>: {f.explanation}
                    </div>
                    {(f.extracted || f.pdf) && (
                      <div className="two">
                        <div className="box">
                          <span className="label">Our data</span>
                          <div className="quote">{f.extracted || "—"}</div>
                        </div>
                        <div className="box">
                          <span className="label">The PDF (as the AI read it)</span>
                          <div className="quote">{f.pdf || "—"}</div>
                        </div>
                      </div>
                    )}
                    {f.ack?.note && <div className="faint">Note: {f.ack.note}</div>}
                    <div className="decide">
                      <input
                        className="input note"
                        placeholder="Note (optional)"
                        value={notes[f.id] ?? ""}
                        onChange={(e) => setNotes((n) => ({ ...n, [f.id]: e.target.value }))}
                      />
                      <button
                        type="button"
                        className="btn sm outline"
                        onClick={() =>
                          void handleReviewAction(
                            `/review/findings/${encodeURIComponent(f.id)}`,
                            { verdict: "ok", note: notes[f.id] ?? "" },
                            "Ticked",
                          )
                        }
                      >
                        Not a problem
                      </button>
                      <button
                        type="button"
                        className="btn sm"
                        onClick={() =>
                          void handleReviewAction(
                            `/review/findings/${encodeURIComponent(f.id)}`,
                            { verdict: "real", note: notes[f.id] ?? "" },
                            "Ticked",
                          )
                        }
                      >
                        Real problem (fixed)
                      </button>
                    </div>
                  </div>
                )))}

          {reviewTab === "cards" &&
            (shownItems.length === 0
              ? emptyNotice(
                  "No rules written by the AI: every section came from the code parsers or last year.",
                )
              : (shownItems as AdminCard[]).map((c) => (
                  <div key={c.id} className={`item ${c.status === "approved" ? "decided" : ""}`}>
                    <div className="item-head">
                      <h3>{c.title}</h3>
                      <div className="chips">
                        {c.status === "approved" && <span className="chip ok">Approved</span>}
                        {c.status === "rejected" && (
                          <span className="chip no">Rejected, back to the AI</span>
                        )}
                        {c.status === "pending" && <span className="chip ink">To decide</span>}
                        {c.status === "stale" && (
                          <span className="chip ink">Changed since you approved it</span>
                        )}
                        {c.review_status === "unverified" && (
                          <span
                            className="chip plain"
                            title="The second model did not write a rule; read it carefully"
                          >
                            One model only
                          </span>
                        )}
                        {c.blocked && <span className="chip no">Fails the checks</span>}
                      </div>
                    </div>
                    <div className="two">
                      <div className="box">
                        <span className="label">Handbook says</span>
                        <div className="quote">{plainHandbookText(c.text)}</div>
                      </div>
                      <div className="box">
                        <span className="label">The rule, as the app will apply it</span>
                        <ul className="rule-lines">
                          {c.plain.map((line, idx) => {
                            const isOpt = /^(EITHER|OR) option/.test(line.trim());
                            const isSub = line.startsWith("    ");
                            return (
                              <li
                                key={idx}
                                className={isOpt ? "option" : isSub ? "sub" : ""}
                              >
                                {line.trim()}
                              </li>
                            );
                          })}
                        </ul>
                      </div>
                    </div>
                    {(c.eligible.length > 0 || c.not_eligible.length > 0) && (
                      <div className="box">
                        <span className="label">
                          Example students{" "}
                          <span className="faint" style={{ textTransform: "none", letterSpacing: 0 }}>
                            (* = a subject this section does not list)
                          </span>
                        </span>
                        <div className="examples">
                          {c.eligible.map((s, idx) => (
                            <div key={`y-${idx}`} className="yes">
                              {s}
                            </div>
                          ))}
                          {c.not_eligible.map((s, idx) => (
                            <div key={`n-${idx}`} className="no">
                              {s}
                            </div>
                          ))}
                        </div>
                      </div>
                    )}
                    {c.issues.map((iss, idx) => (
                      <div key={idx} className={`issue ${iss.level}`}>
                        {iss.level === "blocking" ? "⛔ " : iss.level === "warning" ? "⚠ " : "ℹ "}
                        {iss.message}
                      </div>
                    ))}
                    <div className="decide">
                      <input
                        className="input note"
                        placeholder="Note (optional)"
                        value={notes[c.id] ?? ""}
                        onChange={(e) => setNotes((n) => ({ ...n, [c.id]: e.target.value }))}
                      />
                      <button
                        type="button"
                        className="btn sm outline"
                        onClick={() =>
                          void handleReviewAction(
                            `/review/rules/${encodeURIComponent(c.id)}`,
                            { decision: "rejected", note: notes[c.id] ?? "" },
                            "Rule rejected: it goes back to the AI when you continue",
                          )
                        }
                      >
                        Reject
                      </button>
                      <button
                        type="button"
                        className="btn sm good"
                        disabled={Boolean(c.blocked)}
                        onClick={() =>
                          void handleReviewAction(
                            `/review/rules/${encodeURIComponent(c.id)}`,
                            { decision: "approved", note: notes[c.id] ?? "" },
                            "Rule approved",
                          )
                        }
                      >
                        Approve
                      </button>
                    </div>
                  </div>
                )))}

          {reviewTab === "categories" &&
            (shownItems.length === 0
              ? emptyNotice("Every course already has its interest categories.")
              : (shownItems as AdminCategory[]).map((c) => {
                  const sortedMarks = Object.entries(c.marks).sort((a, b) => b[1] - a[1]);
                  return (
                    <div key={c.code} className={`item ${c.accepted ? "decided" : ""}`}>
                      <div className="item-head">
                        <h3>
                          {c.code} {c.name}
                        </h3>
                        <div className="chips">
                          {c.accepted ? (
                            <span className="chip ok">Confirmed</span>
                          ) : (
                            <span className="chip ink">To confirm</span>
                          )}
                        </div>
                      </div>
                      <div className="marks">
                        {sortedMarks.map(([k, v]) => (
                          <div key={k} className="mark">
                            <span>{k.replace(/_/g, " ")}</span>
                            <span className="bar">
                              <i style={{ width: `${v * 10}%` }} />
                            </span>
                            <b className="num">{v}</b>
                          </div>
                        ))}
                      </div>
                      {c.copied_from && (
                        <div className="faint">
                          Drafted from the most similar course: {c.copied_from}. To change the
                          marks, edit data/reference/course_categories.json.
                        </div>
                      )}
                      {!c.accepted && (
                        <div className="decide">
                          <button
                            type="button"
                            className="btn sm"
                            onClick={() =>
                              void handleReviewAction(
                                `/review/categories/${encodeURIComponent(c.code)}`,
                                {},
                                "Categories confirmed",
                              )
                            }
                          >
                            Confirm these marks
                          </button>
                        </div>
                      )}
                    </div>
                  );
                }))}
        </div>
      </section>
    );
  };

  const renderResults = () => {
    if (!status?.year || (!status.change_summary && !status.todo && !status.tests)) return null;
    return (
      <section className="card">
        {status.change_summary && (
          <>
            <span className="label">What changes for students</span>
            <ul className="summary">
              {status.change_summary.map((x, i) => (
                <li key={i}>{x}</li>
              ))}
            </ul>
          </>
        )}
        {status.tests && (
          <p style={{ marginTop: 14 }}>
            <span className={`chip ${status.tests.failures?.length ? "no" : "ok"}`}>
              Tests: {status.tests.summary || "—"}
            </span>
          </p>
        )}
        {status.todo && (
          <div style={{ marginTop: 16 }}>
            <span className="label">Still for you</span>
            <ul className="summary">
              {status.todo.map((x, i) => (
                <li key={i}>{x}</li>
              ))}
            </ul>
          </div>
        )}
        {status.backup && (
          <p className="faint" style={{ marginTop: 12 }}>
            Backup of the previous edition: {status.backup} (make handbook-rollback RELOAD=1 to go
            back)
          </p>
        )}
      </section>
    );
  };

  const renderEditions = () => {
    if (!editions) return null;
    if (editions.error) {
      return (
        <section className="card">
          <span className="label">Editions</span>
          <p className="muted">{editions.error}</p>
        </section>
      );
    }
    return (
      <section className="card">
        <div className="item-head">
          <div>
            <span className="label">Safety</span>
            <h2>Editions</h2>
          </div>
          <span className="chip ok">Live: {editions.live_year || "—"}</span>
        </div>
        <p className="muted" style={{ margin: "8px 0 0" }}>
          Every publish and every switch saves the live edition here first. Switching puts a saved
          edition back exactly as it was: handbook text, knowledge graph and rules, name mappings,
          travel data and cut-offs.
        </p>
        {editions.editions.length === 0 ? (
          <div className="empty">No saved editions yet: the first publish makes one.</div>
        ) : (
          <div className="tbl-wrap">
            <table className="tbl">
              <thead>
                <tr>
                  <th>Year</th>
                  <th>Saved</th>
                  <th>Why it was saved</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {editions.editions.map((ed) => {
                  const day = String(ed.created || "").slice(0, 16);
                  return (
                    <tr key={ed.name}>
                      <td>
                        <b>{ed.academic_year}</b>
                      </td>
                      <td>{day}</td>
                      <td>
                        <span className="muted">{ed.reason}</span>
                      </td>
                      <td>
                        <button
                          type="button"
                          className="btn sm outline"
                          disabled={isRunning}
                          onClick={() => {
                            const live = editions.live_year || "the live edition";
                            const msg = `Replace live ${live} with ${ed.academic_year} saved on ${day}?\n\nThe live ${live} is saved first, so you can switch back the same way.${
                              reloadNeo4j
                                ? "\nNeo4j is reloaded too."
                                : "\nNeo4j is NOT reloaded (the box is unticked)."
                            }\nRestart the API afterwards.`;
                            setConfirmDlg({
                              title: `Switch to ${ed.academic_year}?`,
                              message: msg,
                              confirmLabel: "Switch edition",
                              onConfirm: () =>
                                void startRun(`/editions/${encodeURIComponent(ed.name)}/switch`, {
                                  reload_neo4j: reloadNeo4j,
                                }),
                            });
                          }}
                        >
                          Switch to this edition
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
        <div className="actions">
          <label className="check">
            <input
              type="checkbox"
              checked={reloadNeo4j}
              onChange={(e) => setReloadNeo4j(e.target.checked)}
            />{" "}
            Reload Neo4j too, so the app and Neo4j match (Neo4j must be running)
          </label>
          {isRunning && (
            <span className="muted">
              <span className="spinner" /> A step is running: switching waits until it finishes.
            </span>
          )}
        </div>
      </section>
    );
  };

  const renderUsage = () => {
    const u = usage;
    const head = (
      <section className="card">
        <div className="hero-row">
          <div>
            <span className="label">From your local Langfuse</span>
            <h1>Usage &amp; costs</h1>
            <p className="muted" style={{ margin: "4px 0 0" }}>
              Every AI call the app makes while Langfuse runs: students&apos; recommendations, course
              chat and career research, and your handbook updates.
            </p>
          </div>
          <div className="actions" style={{ margin: 0 }}>
            {[7, 30, 90].map((d) => (
              <button
                key={d}
                type="button"
                className={`tab ${days === d ? "active" : ""}`}
                onClick={() => {
                  setDays(d);
                  void loadUsage(sb, d, yearKey);
                }}
              >
                {d} days
              </button>
            ))}
            {u?.langfuse && (
              <a className="btn sm outline" href={u.langfuse} target="_blank" rel="noopener noreferrer">
                Open in Langfuse ↗
              </a>
            )}
            <button
              type="button"
              className="icon-btn"
              aria-label="Refresh"
              title="Refresh"
              onClick={() => void loadUsage(sb, days, yearKey)}
            >
              ↻
            </button>
          </div>
        </div>
        {loadingUsage && (
          <p className="muted">
            <span className="spinner" /> Reading Langfuse…
          </p>
        )}
        {u?.unavailable && (
          <div className="waiting failed">
            <span className="w-icon">⛔</span>
            <span>
              {u.unavailable}
              {"\n"}Langfuse has to run while students use the app: calls made while it is off are
              not recorded.
            </span>
          </div>
        )}
      </section>
    );

    if (!u || u.unavailable) return head;

    const tot = u.totals;
    const kpis: [string, string][] = [
      ["Cost today", fmtMoney(tot.cost_today)],
      ["Cost, last 7 days", fmtMoney(tot.cost_7d)],
      [`Cost, ${u.days} days`, fmtMoney(tot.cost_period)],
      ["Students today", fmtInt(tot.students_today)],
      ["Students, 7 days", fmtInt(tot.students_7d)],
      [`Students, ${u.days} days`, fmtInt(tot.students_period)],
      ["Chat questions, 7 days", fmtInt(tot.chats_7d)],
      ["Recommendations, 7 days", fmtInt(tot.recommendations_7d)],
      ["Career research, 7 days", fmtInt(tot.career_7d)],
      ["Errors / warnings", `${fmtInt(u.health.errors)} / ${fmtInt(u.health.warnings)}`],
    ];

    const w = 1000;
    const h = 230;
    const pad = 30;
    const n = Math.max(1, u.daily.length);
    const maxCost = Math.max(...u.daily.map((d) => d.cost), 0.0001);
    const bw = (w - pad * 2) / n;

    return (
      <>
        {head}
        <section className="kpis">
          {kpis.map(([k, v]) => (
            <div key={k} className="card kpi">
              <span className="mono muted">{k}</span>
              <b className="num">{v}</b>
            </div>
          ))}
        </section>

        <section className="card">
          <div className="item-head">
            <h2>Cost per day</h2>
            <div className="legends">
              {Object.keys(FEATURE_COLOR)
                .filter((f) => u.features.some((x) => x.feature === f))
                .map((f) => (
                  <span key={f} className="legend">
                    <i style={{ background: FEATURE_COLOR[f] }} />
                    {f}
                  </span>
                ))}
            </div>
          </div>
          <svg className="chart" viewBox={`0 0 ${w} ${h}`} role="img" aria-label="Cost per day">
            <line x1={pad} x2={w - pad} y1={h - pad} y2={h - pad} />
            <text x={pad} y={14}>
              highest day: {fmtMoney(maxCost)}
            </text>
            {u.daily.map((d, i) => {
              let y = h - pad;
              const showLabel = i % Math.ceil(n / 8) === 0 || i === n - 1;
              return (
                <g key={d.date}>
                  <title>
                    {d.date}: {fmtMoney(d.cost)}, {d.runs} runs, {d.students} students
                  </title>
                  {Object.entries(d.by_feature ?? {})
                    .filter(([, c]) => c > 0)
                    .map(([f, c]) => {
                      const bh = (c / maxCost) * (h - pad * 2);
                      y -= bh;
                      return (
                        <rect
                          key={f}
                          x={pad + i * bw + bw * 0.15}
                          y={y}
                          width={bw * 0.7}
                          height={Math.max(bh, 0)}
                          rx={3}
                          fill={FEATURE_COLOR[f] ?? "var(--line)"}
                        >
                          <title>
                            {f}: {fmtMoney(c)}
                          </title>
                        </rect>
                      );
                    })}
                  {showLabel && (
                    <text x={pad + i * bw + bw / 2} y={h - 8} textAnchor="middle">
                      {d.date.slice(5)}
                    </text>
                  )}
                </g>
              );
            })}
          </svg>
        </section>

        <section className="card">
          <h2>By feature</h2>
          <div className="tbl-wrap">
            <table className="tbl">
              <thead>
                <tr>
                  <th>Feature</th>
                  <th>For</th>
                  <th>Runs</th>
                  <th>Cost</th>
                  <th>Per run</th>
                  <th>Slowest 5% take</th>
                </tr>
              </thead>
              <tbody>
                {u.features.map((f) => (
                  <tr key={f.feature}>
                    <td>
                      <span className="legend">
                        <i style={{ background: FEATURE_COLOR[f.feature] ?? "var(--line)" }} />
                        {f.feature}
                      </span>
                    </td>
                    <td>{f.audience}</td>
                    <td>{fmtInt(f.runs)}</td>
                    <td>{fmtMoney(f.cost)}</td>
                    <td>{fmtMoney(f.avg_cost)}</td>
                    <td>{f.p95_latency_s ? `${Number(f.p95_latency_s).toFixed(1)} s` : "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        <div className="two">
          <section className="card">
            <h2>By model</h2>
            <div className="tbl-wrap">
              <table className="tbl">
                <thead>
                  <tr>
                    <th>Model</th>
                    <th>Calls</th>
                    <th>Tokens in / out</th>
                    <th>Cost</th>
                  </tr>
                </thead>
                <tbody>
                  {u.models.map((m) => (
                    <tr key={m.model}>
                      <td>{m.model}</td>
                      <td>{fmtInt(m.calls)}</td>
                      <td>
                        {fmtInt(m.input_tokens)} / {fmtInt(m.output_tokens)}
                      </td>
                      <td>{fmtMoney(m.cost)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
          <section className="card">
            <h2>Students</h2>
            <p className="faint" style={{ margin: "4px 0 0" }}>
              Most costly first; short account ids, not names.
            </p>
            <div className="tbl-wrap">
              <table className="tbl">
                <thead>
                  <tr>
                    <th>Student</th>
                    <th>Chat</th>
                    <th>Recs</th>
                    <th>Career</th>
                    <th>Cost</th>
                    <th>Last active</th>
                  </tr>
                </thead>
                <tbody>
                  {u.students.map((s) => (
                    <tr key={s.student}>
                      <td>
                        <code>{String(s.student).slice(0, 8)}</code>
                      </td>
                      <td>{fmtInt(s.chat)}</td>
                      <td>{fmtInt(s.recommendations)}</td>
                      <td>{fmtInt(s.career)}</td>
                      <td>{fmtMoney(s.cost)}</td>
                      <td>{s.last_day}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </div>

        <section className="card">
          <h2>Health</h2>
          <p className="muted" style={{ margin: "4px 0 0" }}>
            {fmtInt(u.health.calls)} AI calls in {u.days} days.
          </p>
          {u.health.problems.length === 0 ? (
            <div className="empty">No failed or flagged calls.</div>
          ) : (
            <div className="tbl-wrap">
              <table className="tbl">
                <thead>
                  <tr>
                    <th>Level</th>
                    <th>Feature</th>
                    <th>Calls</th>
                  </tr>
                </thead>
                <tbody>
                  {u.health.problems.map((p, idx) => (
                    <tr key={idx}>
                      <td>{p.level}</td>
                      <td>{p.feature}</td>
                      <td>{fmtInt(p.count)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>

        {u.handbook_update && (
          <section className="card">
            <h2>Handbook update {u.handbook_update.year}: estimate and actual</h2>
            <div className="kpis three" style={{ marginTop: 14 }}>
              <div className="kpi box">
                <span className="mono muted">Estimated by the workflow</span>
                <b className="num">{fmtMoney(u.handbook_update.estimate_usd)}</b>
              </div>
              <div className="kpi box">
                <span className="mono muted">Recorded by Langfuse</span>
                <b className="num">
                  {u.handbook_update.actual ? fmtMoney(u.handbook_update.actual.cost) : "—"}
                </b>
              </div>
              <div className="kpi box">
                <span className="mono muted">AI calls recorded</span>
                <b className="num">
                  {u.handbook_update.actual ? fmtInt(u.handbook_update.actual.calls) : "—"}
                </b>
              </div>
            </div>
            {(u.handbook_update.steps ?? []).length > 0 && (
              <div className="tbl-wrap">
                <table className="tbl">
                  <thead>
                    <tr>
                      <th>Paid step</th>
                      <th>Estimate</th>
                      <th>When</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(u.handbook_update.steps ?? []).map((x, idx) => (
                      <tr key={idx}>
                        <td>{x.step}</td>
                        <td>
                          {x.estimate_usd == null ? (
                            <span className="muted">unknown (no price then)</span>
                          ) : x.approximate ? (
                            <span title={x.approximate}>≈ {fmtMoney(x.estimate_usd)}</span>
                          ) : (
                            fmtMoney(x.estimate_usd)
                          )}
                        </td>
                        <td>{x.at}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        )}
      </>
    );
  };

  const bannerAlerts: string[] = [];
  if (siteOverview?.maintenance?.value?.on) {
    bannerAlerts.push(
      `Maintenance mode is ON${siteOverview.maintenance.value.message ? `: ${siteOverview.maintenance.value.message}` : "."}`,
    );
  }
  if (siteOverview?.costs?.level && siteOverview.costs.level !== "ok") {
    bannerAlerts.push(
      `AI spend budget is ${siteOverview.costs.level.toUpperCase()} (today $${Number(siteOverview.costs.today_usd || 0).toFixed(2)}, month $${Number(siteOverview.costs.month_usd || 0).toFixed(2)}).`,
    );
  }

  const navItems: { id: AdminTab; href: string; label: string; icon: ReactNode }[] = [
    {
      id: "update",
      href: "#/ctrl",
      label: "Handbook",
      icon: (
        <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20" />
          <path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z" />
        </svg>
      ),
    },
    {
      id: "users",
      href: "#/ctrl/users",
      label: "Users",
      icon: (
        <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2" />
          <circle cx="9" cy="7" r="4" />
          <path d="M23 21v-2a4 4 0 0 0-3-3.87" />
          <path d="M16 3.13a4 4 0 0 1 0 7.75" />
        </svg>
      ),
    },
    {
      id: "plans",
      href: "#/ctrl/plans",
      label: "Plans & billing",
      icon: (
        <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <rect x="2" y="5" width="20" height="14" rx="2" />
          <line x1="2" y1="10" x2="22" y2="10" />
        </svg>
      ),
    },
    {
      id: "site",
      href: "#/ctrl/site",
      label: "Site & notices",
      icon: (
        <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <circle cx="12" cy="12" r="3" />
          <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z" />
        </svg>
      ),
    },
    {
      id: "costs",
      href: "#/ctrl/costs",
      label: "Costs & audit",
      icon: (
        <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <line x1="12" y1="20" x2="12" y2="10" />
          <line x1="18" y1="20" x2="18" y2="4" />
          <line x1="6" y1="20" x2="6" y2="16" />
        </svg>
      ),
    },
    {
      id: "deploy",
      href: "#/ctrl/deploy",
      label: "Deploy",
      icon: (
        <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M12 16V4" />
          <path d="m6 10 6-6 6 6" />
          <path d="M4 20h16" />
        </svg>
      ),
    },
  ];

  return (
    <>
      {topbar}
      <main className="wrap">
        <div className="adm-layout">
          <aside className="card adm-sidebar" aria-label="Admin navigation">
            <span className="label adm-side-heading">Admin</span>
            <nav className="adm-side-nav">
              {navItems.map((item) => {
                const isActive =
                  item.id === "costs" ? view === "costs" || view === "usage" : view === item.id;
                return (
                  <a
                    key={item.id}
                    href={item.href}
                    className={`adm-side-link ${isActive ? "active" : ""}`}
                    onClick={(e) => {
                      e.preventDefault();
                      switchToTab(item.id);
                    }}
                  >
                    {item.icon}
                    <span>{item.label}</span>
                  </a>
                );
              })}
            </nav>
            {(status?.live_year || authUser?.email) && (
              <div className="adm-side-meta">
                {status?.live_year && <div className="muted">Live: {status.live_year}</div>}
                {authUser?.email && (
                  <div className="muted adm-side-email" title={authUser.email}>
                    {authUser.email}
                  </div>
                )}
              </div>
            )}
          </aside>

          <div className="adm-content">
            {bannerAlerts.length > 0 && (
              <div className="issue blocking" role="status">
                {bannerAlerts.join(" · ")}
              </div>
            )}
            {view === "users" ? (
              <AdminUsersTab
                sb={sb}
                selectedUserId={selectedUserId}
                onSelectUser={setSelectedUserId}
                onAuthFailure={onAuthFail}
                onToast={onToast}
              />
            ) : view === "plans" ? (
              <AdminPlansTab
                sb={sb}
                onOpenUser={openUserDetail}
                onAuthFailure={onAuthFail}
                onToast={onToast}
              />
            ) : view === "site" ? (
              <AdminSiteTab
                sb={sb}
                onSiteChanged={setSiteOverview}
                onAuthFailure={onAuthFail}
                onToast={onToast}
              />
            ) : view === "deploy" ? (
              <AdminDeployTab sb={sb} onAuthFailure={onAuthFail} onToast={onToast} />
            ) : view === "costs" || view === "usage" ? (
              <>
                <AdminCostsTab
                  sb={sb}
                  liveYear={yearKey}
                  onAuthFailure={onAuthFail}
                  onToast={onToast}
                />
                {renderUsage()}
              </>
            ) : (
              <>
                {renderHero()}
                {renderReview()}
                {renderResults()}
                {renderEditions()}
              </>
            )}
          </div>
        </div>
      </main>

      {confirmDlg && (
        <div
          className="adm-modal-backdrop"
          role="presentation"
          onClick={() => setConfirmDlg(null)}
        >
          <div
            className="card adm-modal"
            role="dialog"
            aria-modal="true"
            onClick={(e) => e.stopPropagation()}
          >
            <h3>{confirmDlg.title}</h3>
            <p className="muted" style={{ whiteSpace: "pre-line", margin: "8px 0 0", fontSize: 14, lineHeight: 1.6 }}>
              {confirmDlg.message}
            </p>
            <div className="actions" style={{ justifyContent: "flex-end", marginTop: 16 }}>
              <button
                type="button"
                className="btn outline sm"
                onClick={() => setConfirmDlg(null)}
              >
                Cancel
              </button>
              <button
                type="button"
                className={confirmDlg.confirmClass ?? "btn sm"}
                onClick={() => {
                  const run = confirmDlg.onConfirm;
                  setConfirmDlg(null);
                  run();
                }}
              >
                {confirmDlg.confirmLabel}
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}
