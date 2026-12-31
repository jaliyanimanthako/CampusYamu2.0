import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import type { SupabaseClient } from "@supabase/supabase-js";
import {
  ADMIN_API_BASE,
  adminApi,
  adminFetch,
  buildQuery,
  createAdminSupabaseClient,
  type AdminAuthConfig,
  type AdminBookUpload,
  type AdminEditionsResponse,
  type AdminMe,
  type AdminReview,
  type AdminRun,
  type AdminSiteOverview,
  type AdminStatus,
} from "../api/adminClient.ts";
import { ModeButton, Word } from "./tiles/parts.tsx";
import { AdminUsersTab } from "./admin/AdminUsersTab.tsx";
import { AdminPlansTab } from "./admin/AdminPlansTab.tsx";
import { AdminSiteTab } from "./admin/AdminSiteTab.tsx";
import { AdminCostsTab } from "./admin/AdminCostsTab.tsx";
import { AdminDeployTab } from "./admin/AdminDeployTab.tsx";
import { AdminHandbookTab } from "./admin/AdminHandbookTab.tsx";
import { AdminSignIn } from "./admin/AdminSignIn.tsx";
import { Loading, Status, c, usd } from "./admin/parts.tsx";

interface AdminViewProps {
  onExitAdmin: () => void;
  onToast: (msg: string) => void;
}

type AdminTab = "update" | "users" | "plans" | "site" | "costs" | "deploy";

/** Section, its name, its short name (phones) and its icon. */
const NAV: [AdminTab, string, string, ReactNode][] = [
  ["update", "Handbook", "Book", <path d="M4 5a2 2 0 0 1 2-2h14v15H6a2 2 0 0 0-2 2zM4 20a2 2 0 0 0 2 2h14v-4" />],
  ["users", "Users", "Users", <><circle cx="9" cy="8" r="4" /><path d="M2 21a7 7 0 0 1 14 0M16 4.3a4 4 0 0 1 0 7.4M18.5 14.5A7 7 0 0 1 22 21" /></>],
  ["plans", "Plans", "Plans", <><rect x="2" y="5" width="20" height="14" rx="3" /><path d="M2 10h20" /></>],
  ["site", "Site & notices", "Site", <><rect x="2" y="7" width="20" height="10" rx="5" /><circle cx="17" cy="12" r="2" /></>],
  ["costs", "Costs & activity", "Costs", <path d="M6 20v-5M12 20V4M18 20V10" />],
  ["deploy", "Deploy", "Deploy", <path d="M12 16V4M6 10l6-6 6 6M4 20h16" />],
];

export function AdminView({ onExitAdmin, onToast }: AdminViewProps) {
  const [sb, setSb] = useState<SupabaseClient | null>(null);
  const [authProblem, setAuthProblem] = useState("");
  const [authUser, setAuthUser] = useState<AdminMe | null>(null);
  const [authError, setAuthError] = useState("");
  const [signingIn, setSigningIn] = useState(false);

  const [view, setView] = useState<AdminTab>("update");
  const [selectedUserId, setSelectedUserId] = useState<string | null>(null);
  const [siteOverview, setSiteOverview] = useState<AdminSiteOverview | null>(null);
  const [status, setStatus] = useState<AdminStatus | null>(null);
  const [run, setRun] = useState<AdminRun | null>(null);
  const [review, setReview] = useState<AdminReview | null>(null);
  const [editions, setEditions] = useState<AdminEditionsResponse | null>(null);

  const [loadingReview, setLoadingReview] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [book, setBook] = useState<AdminBookUpload | null>(null);

  const [lines, setLines] = useState<string[]>([]);
  const streamAbortRef = useRef<AbortController | null>(null);
  const followingRef = useRef(false);
  const authRoundRef = useRef(0);
  const sbRef = useRef<SupabaseClient | null>(null);
  sbRef.current = sb;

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

  useEffect(
    () => () => {
      streamAbortRef.current?.abort();
      followingRef.current = false;
    },
    [],
  );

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

  const handleSignIn = async (email: string, password: string) => {
    if (!sb) return;
    if (!email || !password) {
      setAuthError("Enter your email and password.");
      return;
    }
    setSigningIn(true);
    setAuthError("");
    try {
      const { error } = await sb.auth.signInWithPassword({ email, password });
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

  const handleUploadBook = async (file: File) => {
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

  /** True when the decision was saved. */
  const handleReviewAction = async (path: string, body: unknown, doneMsg: string): Promise<boolean> => {
    try {
      await adminApi(
        `${path}${buildQuery({ year: yearKey })}`,
        sb,
        body,
        (msg) => void handleAuthFailure(msg),
      );
      onToast(doneMsg);
      await refresh(sb, yearKey, true);
      return true;
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Action failed");
      return false;
    }
  };

  const switchToTab = (next: AdminTab) => {
    setView(next);
    if (next !== "users") {
      setSelectedUserId(null);
    }
    window.scrollTo({ top: 0 });
  };

  const selectUser = (uid: string | null) => {
    setSelectedUserId(uid);
    window.scrollTo({ top: 0 });
  };

  const openUserDetail = (uid: string) => {
    selectUser(uid);
    setView("users");
  };

  useEffect(() => {
    if (!authUser) return;
    adminApi<AdminSiteOverview>("/site", sb, undefined, onAuthFail)
      .then((res) => setSiteOverview(res))
      .catch(() => {});
  }, [authUser, sb, onAuthFail]);

  const signOut = authUser?.via === "supabase" ? () => void handleAuthFailure("") : null;
  const page = (children: ReactNode) => (
    <div className={c("pg adm")}>
      <header className={c("top wrap")}>
        <div className={c("bar")}>
          <a
            className={c("brand")}
            href="#/ctrl"
            aria-label="PodiGuide admin"
            onClick={(e) => { e.preventDefault(); switchToTab("update"); }}
          >
            <img src="/brand/logo-whales.svg" alt="" />
            <Word />
            <span className={c("tag out")}>Admin</span>
          </a>
          <div className={c("right")}>
            {signOut && <button type="button" className={c("btn line small outs")} onClick={signOut}>Sign out</button>}
            <button type="button" className={c("btn line small")} onClick={onExitAdmin}>
              {authUser ? "Student site" : "Back to site"}
            </button>
            <ModeButton />
          </div>
        </div>
      </header>
      {children}
    </div>
  );

  if (!authUser) {
    return page(
      <main className={c("wrap")}>
        {authProblem ? (
          <section className={c("box")}>
            <Status tone="bad">The admin panel can’t start</Status>
            <p className={c("wrapx")} style={{ margin: "8px 0" }}>{authProblem}</p>
            <p className={c("muted")}>
              Start the admin API (<code>make docker-admin</code> or <code>make admin-api</code>), then reload this page.
            </p>
          </section>
        ) : sb ? (
          <AdminSignIn error={authError} busy={signingIn} onSignIn={(email, password) => void handleSignIn(email, password)} />
        ) : (
          <Loading />
        )}
      </main>,
    );
  }

  const alerts: { text: string; to: AdminTab }[] = [];
  if (siteOverview?.maintenance?.value?.on) alerts.push({ text: "Maintenance mode is on", to: "site" });
  if (siteOverview?.signups?.value?.paused) alerts.push({ text: "New sign-ups are paused", to: "site" });
  const money = siteOverview?.costs;
  if (money?.level === "unknown") {
    alerts.push({ text: "AI spending can’t be read", to: "costs" });
  } else if (money?.level && money.level !== "ok") {
    alerts.push({
      text: `AI budget ${money.level === "over" ? "used up" : "running low"}: ${usd(money.today_usd)} today, ${usd(money.month_usd)} this month`,
      to: "costs",
    });
  }

  const open = review?.open;
  const toDecide = status?.stage === "review" && open ? open.findings + open.cards + open.categories : 0;
  const links = (short: boolean) =>
    NAV.map(([id, name, shortName, icon]) => (
      <a
        key={id}
        href={id === "update" ? "#/ctrl" : `#/ctrl/${id}`}
        aria-current={view === id ? "page" : undefined}
        onClick={(e) => { e.preventDefault(); switchToTab(id); }}
      >
        <svg viewBox="0 0 24 24" aria-hidden="true">{icon}</svg>
        {short ? shortName : name}
        {id === "update" && toDecide > 0 && <span className={c("n")} title="Waiting for you">{toDecide}</span>}
      </a>
    ));

  return page(
    <>
      <div className={c("shell wrap")}>
        <aside className={c("side")}>
          <nav aria-label="Admin">{links(false)}</nav>
          <div className={c("foot")}>
            {status?.live_year && (
              <>
                <span className={c("muted")}>Live handbook</span>
                <b>{status.live_year}</b>
              </>
            )}
            {authUser.email && <span className={c("muted")}>{authUser.email}</span>}
            {signOut ? (
              <button type="button" className={c("asA")} onClick={signOut}>Sign out</button>
            ) : (
              <span className={c("tag out")}>Test mode</span>
            )}
          </div>
        </aside>

        <main>
          {alerts.map((a) => (
            <div key={a.text} className={c("alert")} role="status">
              <Status tone="warn"><span style={{ whiteSpace: "normal" }}>{a.text}</span></Status>
              {view !== a.to && <button type="button" className={c("asA")} onClick={() => switchToTab(a.to)}>Open</button>}
            </div>
          ))}
          {view === "users" ? (
            <AdminUsersTab
              sb={sb}
              selectedUserId={selectedUserId}
              onSelectUser={selectUser}
              onAuthFailure={onAuthFail}
              onToast={onToast}
            />
          ) : view === "plans" ? (
            <AdminPlansTab sb={sb} onOpenUser={openUserDetail} onAuthFailure={onAuthFail} onToast={onToast} />
          ) : view === "site" ? (
            <AdminSiteTab sb={sb} onSiteChanged={setSiteOverview} onAuthFailure={onAuthFail} onToast={onToast} />
          ) : view === "deploy" ? (
            <AdminDeployTab sb={sb} onAuthFailure={onAuthFail} onToast={onToast} />
          ) : view === "costs" ? (
            <AdminCostsTab sb={sb} liveYear={yearKey} onAuthFailure={onAuthFail} onToast={onToast} />
          ) : (
            <AdminHandbookTab
              status={status}
              run={run}
              review={review}
              loadingReview={loadingReview}
              editions={editions}
              lines={lines}
              book={book}
              uploading={uploading}
              onChooseYear={(key) => {
                setReview(null);
                void refresh(sb, key, true);
              }}
              onUpload={(file) => void handleUploadBook(file)}
              onForgetBook={() => setBook(null)}
              onStart={(name, options) => {
                setBook(null);
                setStatus((s) => (s ? { ...s, key: null } : s));
                void startRun("/runs", { action: "start", book: name, ...options });
              }}
              onRun={(action, options) => void startRun("/runs", { action, year: yearKey, ...options })}
              onSwitch={(name, reload_neo4j) => void startRun(`/editions/${encodeURIComponent(name)}/switch`, { reload_neo4j })}
              onDecide={handleReviewAction}
            />
          )}
        </main>
      </div>
      <nav className={c("tabbar")} aria-label="Admin sections">{links(true)}</nav>
    </>,
  );
}
