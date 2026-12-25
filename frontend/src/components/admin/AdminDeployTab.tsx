import { useCallback, useEffect, useRef, useState } from "react";
import type { SupabaseClient } from "@supabase/supabase-js";
import { adminFetch, type AdminDeploy, type AdminDeployRun } from "../../api/adminClient";

interface AdminDeployTabProps {
  sb: SupabaseClient | null;
  onAuthFailure: (message: string) => void;
  onToast: (message: string) => void;
}

/** What this page asked for and has no answer to yet; `before` is how the old answer is told from the new one. */
type Waiting = { kind: "check" | "deploy"; before: string | null; since: number };

const CHECK_AGAIN_AFTER = 10 * 60_000;
const GIVE_UP = { check: 15_000, deploy: 70_000 };        // nobody took the request: `warnings` says so
const COMMITS_SHOWN = 8;
const UNREACHABLE = "The admin API can't be reached.";

const RESULTS: Record<string, { text: string; chip: string; box: string }> = {
  deployed: { text: "Deployed", chip: "ok", box: "done" },
  up_to_date: { text: "Nothing new", chip: "plain", box: "done" },
  blocked: { text: "Blocked: nothing was changed", chip: "no", box: "" },
  rolled_back: { text: "Rolled back to the previous version", chip: "no", box: "failed" },
  failed: { text: "Failed", chip: "no", box: "failed" },
};
const result = (status: string) => RESULTS[status] ?? { text: status, chip: "plain", box: "" };

const short = (commit?: string | null) => (commit ? commit.slice(0, 7) : "—");

function when(iso?: string | null): string {
  const d = new Date(iso ?? "");
  return Number.isNaN(d.getTime())
    ? "—"
    : d.toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
}

const minutesSince = (iso: string) => Math.max(0, Math.floor((Date.now() - new Date(iso).getTime()) / 60_000));

/** Deploy now: what is new on uat/all, and putting it live (docs/ADMIN_API.md, section 16). The deploy restarts the
 *  admin API and this page's own server, so while one runs a failed call means "restarting", not an error. */
export function AdminDeployTab({ sb, onAuthFailure, onToast }: AdminDeployTabProps) {
  const [data, setData] = useState<AdminDeploy | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [offline, setOffline] = useState(false);
  const [waiting, setWaiting] = useState<Waiting | null>(null);
  const [asking, setAsking] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [migrationsRun, setMigrationsRun] = useState<string | null>(null);   // the commit it was ticked for
  const [showAll, setShowAll] = useState(false);
  const [finished, setFinished] = useState<AdminDeployRun | null>(null);     // the deploy this page watched
  const [polls, setPolls] = useState(0);
  const checkedOnOpen = useRef(false);
  const deployButton = useRef<HTMLButtonElement>(null);

  const call = useCallback(
    async (path = "", body?: unknown): Promise<AdminDeploy> => {
      const init: RequestInit =
        body === undefined
          ? {}
          : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
      const res = await adminFetch(`/deploy${path}`, sb, init, onAuthFailure).catch(() => null);
      if (!res || res.status >= 502) {
        setOffline(true);
        throw new Error(UNREACHABLE);
      }
      setOffline(false);
      const answer = (await res.json().catch(() => ({}))) as AdminDeploy & { errors?: string[] };
      if (!res.ok) throw new Error((answer.errors ?? []).join("; ") || `HTTP ${res.status}`);
      return answer;
    },
    [sb, onAuthFailure],
  );

  // `quiet` is the look now and then while nothing goes on: it must not wipe a message the admin is still reading.
  const load = useCallback(async (quiet = false) => {
    try {
      setData(await call());
      setError((shown) => (quiet && shown !== UNREACHABLE ? shown : null));
    } catch (err) {
      if (!quiet) setError(err instanceof Error ? err.message : "Could not load the deploy state.");
    } finally {
      setPolls((n) => n + 1);
    }
  }, [call]);

  useEffect(() => {
    void load();
  }, [load]);

  const check = useCallback(
    async (before: string | null) => {
      setAsking(true);
      setError(null);
      try {
        setData(await call("/check", {}));
        setWaiting({ kind: "check", before, since: Date.now() });
      } catch (err) {
        setError(err instanceof Error ? err.message : "Could not check for changes.");
      } finally {
        setAsking(false);
      }
    },
    [call],
  );

  const pending = data?.pending ?? null;
  const running = data?.state === "running" || waiting?.kind === "deploy";
  const checking = asking || waiting?.kind === "check";

  // An old answer when the page opens: look again by itself, once.
  useEffect(() => {
    if (checkedOnOpen.current || !data) return;
    checkedOnOpen.current = true;
    if (data.state !== "idle" || !pending) return;
    if (Date.now() - new Date(pending.checked_at).getTime() > CHECK_AGAIN_AFTER) void check(pending.checked_at);
  }, [data, pending, check]);

  // Has what we asked for happened?
  useEffect(() => {
    if (!waiting || !data) return;
    const answered =
      waiting.kind === "check"
        ? data.pending?.checked_at !== waiting.before
        : data.state === "idle" && (data.last?.at ?? null) !== waiting.before;
    if (answered && waiting.kind === "deploy") setFinished(data.last);
    if (answered || (data.state === "idle" && !offline && Date.now() - waiting.since > GIVE_UP[waiting.kind])) {
      setWaiting(null);
    }
  }, [data, waiting, offline, polls]);

  const watching = waiting !== null || data?.state === "running" || data?.state === "requested";
  // Idle, it still looks now and then: another admin or the nightly run may start a deploy, and for a moment after the
  // server takes a request it is neither "requested" nor "running" yet.
  useEffect(() => {
    if (!data) return;
    const every = waiting?.kind === "check" ? 700 : watching ? 3000 : 5000;
    const timer = window.setTimeout(() => {
      if (watching || !document.hidden) void load(!watching);
      else setPolls((n) => n + 1);                         // a tab in the background asks nothing
    }, every);
    return () => window.clearTimeout(timer);
  }, [data, watching, waiting, polls, load]);

  useEffect(() => {
    if (!confirming) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && closeConfirm();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [confirming]);

  const closeConfirm = () => {
    setConfirming(false);
    deployButton.current?.focus();
  };

  const deploy = async () => {
    if (!pending?.newest) return;
    setConfirming(false);
    setAsking(true);
    setError(null);
    setFinished(null);
    const before = data?.last?.at ?? null;
    try {
      const commit = pending.newest.commit;
      setData(await call("", { commit, migrations_run: migrationsRun === commit }));
      setWaiting({ kind: "deploy", before, since: Date.now() });
    } catch (err) {
      const why = err instanceof Error ? err.message : "Could not start the deploy.";
      await load();
      setError(why);
      onToast(why);
    } finally {
      setAsking(false);
    }
  };

  if (!data) {
    return (
      <section className="card">
        {error ? (
          <>
            <p className="warn-text" role="alert">{error}</p>
            <button type="button" className="btn outline sm" onClick={() => void load()}>Try again</button>
          </>
        ) : (
          <div className="empty">Loading…</div>
        )}
      </section>
    );
  }

  if (data.state === "unavailable") {
    return (
      <section className="card">
        <span className="label">Deploy</span>
        <h2>Deploying is not set up on this machine</h2>
        <p className="muted">Open the admin panel of the live server to deploy. Set-up: docs/DEPLOY.md.</p>
      </section>
    );
  }

  const newest = pending?.newest;
  const commits = pending?.commits ?? [];
  const byHand = pending?.by_hand;
  const migrations = byHand?.migrations ?? [];
  const reminders = [...(byHand?.settings ?? []), ...(byHand?.systemd ?? [])];
  const isNew = Boolean(pending && !pending.error && !pending.up_to_date);
  const migrationsDone = migrations.length === 0 || migrationsRun === newest?.commit;
  const last = finished ?? data.last;

  return (
    <>
      <section className="card">
        <div className="adm-row-between">
          <div>
            <span className="label">Deploy</span>
            <h2>
              {pending?.error
                ? "Could not look for changes"
                : isNew
                  ? `${pending?.commit_count} new ${pending?.commit_count === 1 ? "change" : "changes"} on ${pending?.branch}`
                  : "The live site is up to date"}
            </h2>
          </div>
          <button
            type="button"
            className="btn outline sm"
            disabled={checking || running}
            onClick={() => void check(pending?.checked_at ?? null)}
          >
            {checking ? "Checking…" : "Check for changes"}
          </button>
        </div>
        <p className="muted" style={{ marginTop: 6 }}>
          {pending?.server && <>Live now: <code>{short(pending.server.commit)}</code> {pending.server.title}. </>}
          Last checked {when(pending?.checked_at)}.{" "}
          {data.nightly.on === false
            ? "The nightly deploy is paused."
            : `The nightly deploy runs at ${when(data.nightly.next)}.`}
        </p>

        <div role="status">
          {running && (
            <div className="waiting">
              <span className="spinner" />
              <div>
                <strong>{offline ? "Restarting…" : (data.running?.label ?? "Starting…")}</strong>
                <div className="muted">
                  {data.running && `Started ${minutesSince(data.running.started_at)} min ago. `}
                  This takes a few minutes, and the admin panel restarts too. You can close this page: the deploy goes on.
                </div>
              </div>
            </div>
          )}
          {!running && finished && (
            <div className={`waiting ${result(finished.status).box}`}>
              <div>
                <strong>{result(finished.status).text}</strong>
                <div>{finished.message}</div>
              </div>
              {finished.status === "deployed" && (
                <button type="button" className="btn outline sm" onClick={() => window.location.reload()}>
                  Reload this page
                </button>
              )}
            </div>
          )}
        </div>
        {error && !running && <p className="warn-text" role="alert" style={{ marginTop: 14 }}>{error}</p>}
        {!running && data.warnings.map((w) => <p key={w} className="issue" style={{ marginTop: 12 }}>{w}</p>)}

        {!running && pending?.error && <p className="issue" style={{ marginTop: 14 }}>{pending.error}</p>}
        {!running && isNew && (
          <>
            <ul className="adm-commits">
              {(showAll ? commits : commits.slice(0, COMMITS_SHOWN)).map((c) => (
                <li key={c.commit}>
                  <span>{c.title}</span>
                  <span className="muted">{c.author} · {when(c.date)} · <code>{short(c.commit)}</code></span>
                </li>
              ))}
            </ul>
            {commits.length > COMMITS_SHOWN && !showAll && (
              <button type="button" className="adm-link-btn" onClick={() => setShowAll(true)}>
                Show all {commits.length}
              </button>
            )}

            {migrations.length > 0 && (
              <div className="issue blocking" style={{ marginTop: 14 }}>
                <p style={{ margin: 0 }}>First run these in the Supabase SQL editor. The deploy does not:</p>
                <ul className="summary">{migrations.map((m) => <li key={m}><code>{m}</code></li>)}</ul>
                <label className="check" style={{ marginTop: 10 }}>
                  <input
                    type="checkbox"
                    checked={migrationsDone}
                    onChange={(e) => setMigrationsRun(e.target.checked && newest ? newest.commit : null)}
                  />
                  I ran these in Supabase
                </label>
              </div>
            )}
            {reminders.length > 0 && (
              <div className="issue" style={{ marginTop: 14 }}>
                Changed, and to be done by hand on the server if needed (docs/DEPLOY.md):
                <ul className="summary">{reminders.map((r) => <li key={r}><code>{r}</code></li>)}</ul>
              </div>
            )}

            <div className="actions">
              <button
                ref={deployButton}
                type="button"
                className="btn"
                disabled={!data.can_deploy || !migrationsDone || checking}
                onClick={() => setConfirming(true)}
              >
                Deploy now
              </button>
              {(data.why_not || !migrationsDone) && (
                <span className="muted">{data.why_not ?? "Tick the box above once the migrations are done."}</span>
              )}
            </div>
          </>
        )}
      </section>

      <section className="card">
        <h2>Last deploys</h2>
        {last && last.status !== "up_to_date" && last !== finished && (
          <p className="muted" style={{ marginTop: 6 }}>{last.message}</p>
        )}
        {data.history.length === 0 ? (
          <div className="empty">No deploys yet.</div>
        ) : (
          <div className="tbl-wrap">
            <table className="tbl adm-deploys">
              <thead>
                <tr><th>When</th><th>Result</th><th>Version</th><th>Started by</th></tr>
              </thead>
              <tbody>
                {data.history.map((h, i) => (
                  <tr key={`${h.at}-${i}`} title={h.message ?? undefined}>
                    <td>{when(h.at)}</td>
                    <td><span className={`chip ${result(h.status).chip}`}>{result(h.status).text}</span></td>
                    <td>
                      {h.from && h.to && h.from !== h.to
                        ? <><code>{short(h.from)}</code> → <code>{short(h.to)}</code></>
                        : <code>{short(h.to)}</code>}
                    </td>
                    <td>{h.by ?? "Nightly / server"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {confirming && (
        <div className="adm-modal-backdrop" role="presentation" onClick={closeConfirm}>
          <div
            className="card adm-modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby="deploy-title"
            onClick={(e) => e.stopPropagation()}
          >
            <h3 id="deploy-title">
              Put {pending?.commit_count} {pending?.commit_count === 1 ? "change" : "changes"} live now?
            </h3>
            <p className="muted" style={{ margin: 0 }}>
              From <code>{short(pending?.server?.commit)}</code> to <code>{short(newest?.commit)}</code>. The site keeps
              running while the new version is built, then restarts for a moment. If the new version doesn&apos;t start,
              the server goes back to the old one.
              {(pending?.refills_neo4j || pending?.longer_build) &&
                " This one takes longer than usual: " +
                  [pending.longer_build && "packages changed", pending.refills_neo4j && "the course data is refilled"]
                    .filter(Boolean).join(", and ") + "."}
            </p>
            <div className="adm-inline-actions" style={{ justifyContent: "flex-end" }}>
              <button type="button" className="btn outline" onClick={closeConfirm}>Cancel</button>
              <button type="button" className="btn" autoFocus onClick={() => void deploy()}>Deploy now</button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}
