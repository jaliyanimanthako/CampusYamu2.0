import { useCallback, useEffect, useRef, useState } from "react";
import type { SupabaseClient } from "@supabase/supabase-js";
import { adminFetch, type AdminDeploy, type AdminDeployRun } from "../../api/adminClient";
import { Check, Dialog, Empty, Loading, Status, Table, c, fmtDateTime as when, plural } from "./parts.tsx";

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

const RESULTS: Record<string, { text: string; tone: "" | "warn" | "bad" | "off" }> = {
  deployed: { text: "Live", tone: "" },
  up_to_date: { text: "Nothing new", tone: "off" },
  blocked: { text: "Stopped: nothing was changed", tone: "warn" },
  rolled_back: { text: "Went back to the old one", tone: "bad" },
  failed: { text: "Failed", tone: "bad" },
};
const result = (status: string) => RESULTS[status] ?? { text: status, tone: "off" as const };

const short = (commit?: string | null) => (commit ? commit.slice(0, 7) : "—");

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
      <>
        <div className={c("head")}><h1>Deploy</h1></div>
        {error ? (
          <>
            <p className={c("err")} role="alert" style={{ marginBottom: 14 }}>{error}</p>
            <button type="button" className={c("btn line small")} onClick={() => void load()}>Try again</button>
          </>
        ) : (
          <Loading />
        )}
      </>
    );
  }

  if (data.state === "unavailable") {
    return (
      <>
        <div className={c("head")}><h1>Deploy</h1></div>
        <section className={c("box")}>
          <Status tone="off">Not on this machine</Status>
          <h2 style={{ margin: "8px 0 6px" }}>Deploying is not set up here</h2>
          <p className={c("muted")}>Open the admin panel of the live server to deploy. Set-up: docs/DEPLOY.md.</p>
        </section>
      </>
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
  const changes = plural(pending?.commit_count ?? 0, "change");

  const top = running
    ? { tone: "warn" as const, word: "Putting it live", title: offline ? "Restarting…" : (data.running?.label ?? "Starting…") }
    : pending?.error
      ? { tone: "bad" as const, word: "Check failed", title: "Could not look for changes" }
      : isNew
        ? { tone: "warn" as const, word: "Not live yet", title: `${pending?.commit_count === 1 ? "1 new change is" : `${pending?.commit_count} new changes are`} ready` }
        : { tone: "" as const, word: "Live", title: "The live site is up to date" };

  return (
    <>
      <div className={c("head")}>
        <h1>Deploy</h1>
        <button
          type="button"
          className={c("btn line push")}
          disabled={checking || running}
          onClick={() => void check(pending?.checked_at ?? null)}
        >
          {checking ? "Checking…" : "Check for changes"}
        </button>
      </div>

      <section className={c("box")}>
        <div role="status">
          <Status tone={top.tone}>{top.word}</Status>
          <h2 style={{ fontSize: 27, marginTop: 8 }}>
            {running && <span className={c("spin")} aria-hidden="true" />} {top.title}
          </h2>
          <p className={c("muted")} style={{ marginTop: 6 }}>
            {running ? (
              <>
                {data.running && `Started ${minutesSince(data.running.started_at)} min ago. `}
                This takes a few minutes, and the admin panel restarts too. You can close this page: it keeps going.
              </>
            ) : (
              <>
                {data.nightly.on === false ? "The nightly update is paused. " : `The nightly update runs ${when(data.nightly.next)}. `}
                Last checked {when(pending?.checked_at)}.
              </>
            )}
          </p>
          {!running && finished && (
            <div className={c("warnbox", result(finished.status).tone)} style={{ margin: "16px 0 0" }}>
              <Status tone={result(finished.status).tone}>{result(finished.status).text}</Status>
              <div>{finished.message}</div>
              {finished.status === "deployed" && (
                <button type="button" className={c("btn line small")} style={{ marginTop: 10 }} onClick={() => window.location.reload()}>
                  Reload this page
                </button>
              )}
            </div>
          )}
        </div>

        {pending?.server && (
          <div className={c("path")}>
            <span title={pending.server.title}>
              <small>Live now</small>
              <code>{short(pending.server.commit)}</code>
            </span>
            {isNew && newest && (
              <>
                <i />
                <span className={c("new")} title={newest.title}>
                  <small>New</small>
                  <code>{short(newest.commit)}</code>
                </span>
              </>
            )}
          </div>
        )}

        {error && !running && <p className={c("err")} role="alert" style={{ marginBottom: 12 }}>{error}</p>}
        {!running && data.warnings.map((w) => <p key={w} className={c("warnbox warn")}>{w}</p>)}
        {!running && pending?.error && <p className={c("warnbox bad")}>{pending.error}</p>}

        {!running && isNew && (
          <>
            <ul className={c("plain")}>
              {(showAll ? commits : commits.slice(0, COMMITS_SHOWN)).map((cm) => (
                <li key={cm.commit}>
                  <b className={c("wrapx")}>{cm.title}</b>
                  <span className={c("muted sm push")}>{cm.author} · {when(cm.date)} · <code>{short(cm.commit)}</code></span>
                </li>
              ))}
            </ul>
            {commits.length > COMMITS_SHOWN && !showAll && (
              <button type="button" className={c("asA sm")} style={{ marginTop: 12 }} onClick={() => setShowAll(true)}>
                Show all {commits.length}
              </button>
            )}

            {migrations.length > 0 && (
              <div className={c("by")}>
                <span><b>Do this first in Supabase.</b> <span className={c("muted")}>The update can’t do it for you.</span></span>
                {migrations.map((m) => <code key={m}>{m}</code>)}
                <Check checked={migrationsDone} onChange={(on) => setMigrationsRun(on && newest ? newest.commit : null)}>
                  I ran {migrations.length === 1 ? "this" : "these"} in Supabase
                </Check>
              </div>
            )}
            {reminders.length > 0 && (
              <div className={c("by")}>
                <span><b>Changed on the server.</b> <span className={c("muted")}>Do these by hand if needed (docs/DEPLOY.md).</span></span>
                {reminders.map((r) => <code key={r}>{r}</code>)}
              </div>
            )}

            <div className={c("act")} style={{ marginTop: 18 }}>
              <button
                type="button"
                className={c("btn")}
                disabled={!data.can_deploy || !migrationsDone || checking}
                onClick={() => setConfirming(true)}
              >
                Deploy now
              </button>
              {(data.why_not || !migrationsDone) && (
                <span className={c("muted sm")}>{data.why_not ?? "Tick the box above first."}</span>
              )}
            </div>
          </>
        )}
      </section>

      <section className={c("box")}>
        <div className={c("bh")}><h2>Last updates</h2></div>
        {last && last.status !== "up_to_date" && last !== finished && last.message && (
          <p className={c("muted sm wrapx")} style={{ marginBottom: 12 }}>{last.message}</p>
        )}
        {data.history.length === 0 ? (
          <Empty>No updates yet.</Empty>
        ) : (
          <Table heads={[["When"], ["Result"], ["Version", "hp"], ["Started by", "hp"]]}>
            {data.history.map((h, i) => (
              <tr key={`${h.at}-${i}`} title={h.message ?? undefined}>
                <td>{when(h.at)}</td>
                <td><Status tone={result(h.status).tone}>{result(h.status).text}</Status></td>
                <td className={c("hp")}>
                  {h.from && h.to && h.from !== h.to && <><code>{short(h.from)}</code> → </>}
                  <code>{short(h.to)}</code>
                </td>
                <td className={c("hp wrapx")}>{h.by ?? "Nightly / server"}</td>
              </tr>
            ))}
          </Table>
        )}
      </section>

      {confirming && (
        <Dialog
          title={`Put ${changes} live?`}
          ok="Deploy now"
          text={
            <>
              From <code>{short(pending?.server?.commit)}</code> to <code>{short(newest?.commit)}</code>. The site keeps
              running while the new version is built, then restarts for a moment. If the new version doesn’t start, the
              old one comes back.
              {(pending?.refills_neo4j || pending?.longer_build) &&
                " This one takes longer than usual: " +
                  [pending.longer_build && "packages changed", pending.refills_neo4j && "the course data is refilled"]
                    .filter(Boolean).join(", and ") + "."}
            </>
          }
          onClose={() => setConfirming(false)}
          onSubmit={() => void deploy()}
        />
      )}
    </>
  );
}
