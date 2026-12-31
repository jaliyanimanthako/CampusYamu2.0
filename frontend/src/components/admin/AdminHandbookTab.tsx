import { useEffect, useRef, useState, type ReactNode } from "react";
import type {
  AdminBookUpload,
  AdminCard,
  AdminCategory,
  AdminEditionsResponse,
  AdminFinding,
  AdminReview,
  AdminRun,
  AdminStatus,
} from "../../api/adminClient.ts";
import { Check, Dialog, Loading, Status, c, fmtDateTime, plural } from "./parts.tsx";

const STAGES: readonly [string, string][] = [
  ["preflight", "First check"],
  ["convert", "Convert"],
  ["verify", "AI reader"],
  ["rules", "Rules"],
  ["ai_rules", "AI rules"],
  ["review", "Your review"],
  ["build", "Build"],
  ["tests", "Tests"],
  ["go_live", "Go live?"],
  ["swap", "Swap"],
  ["load", "Course map"],
  ["done", "Done"],
];
const HUMAN_STAGES = new Set(["review", "go_live"]);

const plainHandbookText = (text: string) =>
  String(text || "")
    .replace(/\*\*/g, "")
    .replace(/^\s*-\s+/gm, "• ")
    .replace(/^\s*•\s*$/gm, "");

const Tick = () => (
  <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12.5l4.5 4.5L19 7.5" /></svg>
);
const Person = () => (
  <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="8" r="4" /><path d="M4.5 21a7.5 7.5 0 0 1 15 0" /></svg>
);

type Item =
  | { key: string; kind: "finding"; done: boolean; data: AdminFinding }
  | { key: string; kind: "rule"; done: boolean; data: AdminCard }
  | { key: string; kind: "category"; done: boolean; data: AdminCategory };

const itemsOf = (review: AdminReview): Item[] => [
  ...review.findings.map((f) => ({ key: `f:${f.id}`, kind: "finding" as const, done: Boolean(f.ack), data: f })),
  ...review.cards.map((r) => ({
    key: `r:${r.id}`,
    kind: "rule" as const,
    done: r.status === "approved" || r.status === "rejected",
    data: r,
  })),
  ...review.categories.map((g) => ({ key: `c:${g.code}`, kind: "category" as const, done: Boolean(g.accepted), data: g })),
];

export interface AdminHandbookTabProps {
  status: AdminStatus | null;
  run: AdminRun | null;
  review: AdminReview | null;
  loadingReview: boolean;
  editions: AdminEditionsResponse | null;
  lines: string[];
  book: AdminBookUpload | null;
  uploading: boolean;
  onChooseYear: (key: string) => void;
  onUpload: (file: File) => void;
  onForgetBook: () => void;
  onStart: (book: string, options: { yes: boolean; no_neo4j: boolean }) => void;
  onRun: (action: "continue" | "go_live", options: { yes: boolean; no_neo4j: boolean }) => void;
  onSwitch: (edition: string, reloadNeo4j: boolean) => void;
  onDecide: (path: string, body: unknown, doneMsg: string) => Promise<boolean>;
}

/** The yearly handbook update: where it is, what needs the admin's decision, and the saved editions. */
export function AdminHandbookTab(props: AdminHandbookTabProps) {
  const { status, run, review, loadingReview, editions, lines, book } = props;
  const [paid, setPaid] = useState(false);
  const [skipMap, setSkipMap] = useState(false);
  const [showOutput, setShowOutput] = useState(false);
  const [goingLive, setGoingLive] = useState(false);
  const [switchTo, setSwitchTo] = useState<AdminEditionsResponse["editions"][number] | null>(null);
  const [reloadMap, setReloadMap] = useState(true);
  const outputRef = useRef<HTMLDivElement>(null);

  const isRunning = run?.state === "running";
  const options = { yes: paid, no_neo4j: skipMap };

  useEffect(() => {
    if (outputRef.current) outputRef.current.scrollTop = outputRef.current.scrollHeight;
  }, [lines, showOutput]);

  const output = lines.length > 0 && (
    <details open={showOutput} onToggle={(e) => setShowOutput(e.currentTarget.open)}>
      <summary>Show the output</summary>
      <div className={c("output")} ref={outputRef}>
        {lines.map((line, i) => {
          const cls = /^\s*✓/.test(line) ? "lok" : /^\s*[!$]/.test(line) ? "lwarn" : /⏸|error/i.test(line) ? "lstop" : "";
          return <div key={i} className={c(cls)}>{line}</div>;
        })}
      </div>
    </details>
  );

  const startBook = book ? (
    <div className={c("by")}>
      <span className={c("wrapx")}>
        <b>{book.name}</b>{" "}
        <span className={c("muted")}>
          {(Number(book.size || 0) / 1048576).toFixed(1)} MB
          {book.year ? `, the ${book.year} handbook` : ""}
        </span>
      </span>
      {!book.year && <Status tone="warn">No handbook year found in it. Is this the UGC handbook?</Status>}
      <div className={c("act")}>
        <button type="button" className={c("btn")} disabled={isRunning} onClick={() => props.onStart(book.name, options)}>
          Start {book.year ? `${book.year} ` : ""}update
        </button>
        <button type="button" className={c("btn line")} onClick={props.onForgetBook}>Choose another</button>
      </div>
    </div>
  ) : (
    <label className={c("drop")}>
      <input
        type="file"
        accept="application/pdf,.pdf"
        disabled={props.uploading}
        onChange={(e) => {
          const file = e.target.files?.[0];
          e.target.value = "";                               // the same file can be chosen again
          if (file) props.onUpload(file);
        }}
      />
      {props.uploading ? (
        <Loading>Uploading…</Loading>
      ) : (
        <>
          <b>{status?.year ? "Start another handbook" : "Start with the new handbook"}</b>
          <span className={c("muted sm")}>Choose the new UGC handbook PDF</span>
        </>
      )}
    </label>
  );

  const progress = () => {
    if (!status) return <section className={c("box")}><Loading /></section>;
    if (status.error) {
      return (
        <section className={c("box")}>
          <Status tone="bad">Could not load</Status>
          <p className={c("wrapx")} style={{ marginTop: 8 }}>{status.error}</p>
        </section>
      );
    }
    if (!status.year) {
      return (
        <section className={c("box")}>
          <h2>No update in progress</h2>
          <p className={c("muted")} style={{ marginTop: 6 }}>
            The update runs until it needs you: your review, then “go live?”. Nothing changes for students before you
            say go.
          </p>
          {startBook}
          {output && <div style={{ marginTop: 16 }}>{output}</div>}
        </section>
      );
    }

    const spent = Number(status.spent_usd || 0);
    const limit = Number(status.limit_usd || 0);
    const failed = (status.waiting || "").startsWith("failed:");
    const done = status.stage === "done";
    const open = review?.open;
    const left = open ? open.findings + open.cards + open.categories : 0;
    const reviewDone = status.stage === "review" && open && !left;
    const otherLive = done && status.live_year && status.live_year !== status.year;
    const message = isRunning
      ? run?.kind === "switch"
        ? "Switching the live edition…"
        : "This can take a while. You can leave this page open."
      : otherLive
        ? `The ${status.year} update finished, but ${status.live_year} is live now (switched under Saved editions).`
        : done
          ? `${status.year} is live.`
          : reviewDone
            ? "Your review is complete. Press Continue to build and test."
            : (status.waiting || "Ready to continue.").replace(/\n\s*(run )?make handbook-\S+.*$/s, "");
    const at = STAGES.findIndex(([id]) => id === status.stage);
    const goLive = status.stage === "go_live" && !isRunning;

    return (
      <section className={c("box")}>
        <div className={c("now")}>
          <span className={c("big num")}>{status.year}</span>
          <div style={{ flex: "1 1 260px", minWidth: 0 }}>
            <Status tone={isRunning ? "" : failed ? "bad" : done ? "" : "warn"}>
              {isRunning ? "Running" : failed ? "Stopped by a problem" : done ? "Finished" : "Waiting for you"}
            </Status>
            <p role="status" className={c("wrapx")}>{message}</p>
          </div>
          <div className={c("pay")}>
            <span className={c("muted")}>Paid steps</span>{" "}
            <b className={c("num")}>${spent.toFixed(2)} of ${limit.toFixed(2)}</b>
            <div className={c("meter")}>
              <i className={c(spent > limit && "over")} style={{ width: `${limit ? Math.min(100, (spent / limit) * 100) : 0}%` }} />
            </div>
          </div>
        </div>

        {((status.years ?? []).length > 1 || status.book) && (
          <div className={c("row")} style={{ marginTop: 14 }}>
            {(status.years ?? []).length > 1 && (
              <select
                className={c("input pick")}
                aria-label="Handbook update"
                value={status.key ?? ""}
                onChange={(e) => props.onChooseYear(e.target.value)}
              >
                {(status.years ?? []).map((y) => <option key={y.key} value={y.key}>{y.year}</option>)}
              </select>
            )}
            {status.book && <span className={c("muted sm wrapx")} title={status.book}>{status.book.split("/").pop()}</span>}
          </div>
        )}

        <ol className={c("steps")}>
          {STAGES.map(([id, label], i) => {
            const ok = done || i < at;
            const cur = i === at && !done;
            return (
              <li key={id} className={c(ok && "ok", cur && "cur", cur && isRunning && "run")} aria-current={cur ? "step" : undefined}>
                <i>{ok ? <Tick /> : HUMAN_STAGES.has(id) ? <Person /> : i + 1}</i>
                {label}
              </li>
            );
          })}
        </ol>
        <p className={c("stepn")}>Step {at + 1} of {STAGES.length}: {STAGES[at]?.[1] ?? status.stage}</p>

        {done ? (
          <>
            {startBook}
            {output && <div style={{ marginTop: 16 }}>{output}</div>}
          </>
        ) : (
          <div className={c("act")}>
            {goLive ? (
              <button type="button" className={c("btn")} onClick={() => setGoingLive(true)}>Go live now</button>
            ) : (
              <button type="button" className={c("btn")} disabled={isRunning} onClick={() => props.onRun("continue", options)}>
                Continue
              </button>
            )}
            <Check checked={paid} onChange={setPaid}>Approve the next paid step</Check>
            <Check checked={skipMap} onChange={setSkipMap}>Load the course map later</Check>
            {output}
          </div>
        )}
      </section>
    );
  };

  const results = () => {
    if (!status?.year) return null;
    const { change_summary: changes, tests, todo, backup } = status;
    return (
      <section className={c("box")}>
        <div className={c("bh")}><h2>What changes for students</h2></div>
        {!changes && !tests && !todo && (
          <p className={c("muted")}>You’ll see this after the tests, before anything goes live.</p>
        )}
        {tests && (
          <Status tone={tests.failures?.length ? "bad" : ""}>
            <span style={{ whiteSpace: "normal" }}>Tests: {tests.summary || "—"}</span>
          </Status>
        )}
        {changes && <ul className={c("dots")}>{changes.map((x, i) => <li key={i}>{x}</li>)}</ul>}
        {todo && todo.length > 0 && (
          <>
            <span className={c("sub")} style={{ margin: "16px 0 0" }}>Still for you</span>
            <ul className={c("dots")}>{todo.map((x, i) => <li key={i}>{x}</li>)}</ul>
          </>
        )}
        {backup && (
          <p className={c("muted sm wrapx")} style={{ marginTop: 12 }}>The edition before this one is saved: {backup}</p>
        )}
      </section>
    );
  };

  const saved = () => {
    if (!editions) return null;
    return (
      <section className={c("box")}>
        <div className={c("bh")}>
          <h2>Saved editions</h2>
          {!editions.error && <span className={c("tag push")}>Live: {editions.live_year || "—"}</span>}
        </div>
        {editions.error ? (
          <p className={c("err")}>{editions.error}</p>
        ) : editions.editions.length === 0 ? (
          <p className={c("muted")}>None yet. The first go-live saves one.</p>
        ) : (
          <ul className={c("plain")}>
            {editions.editions.map((ed) => (
              <li key={ed.name}>
                <span style={{ flex: "1 1 180px" }}>
                  <b>{ed.academic_year}</b> <span className={c("muted sm")}>{fmtDateTime(ed.created)}</span>
                  <br />
                  <span className={c("muted sm wrapx")}>{ed.reason}</span>
                </span>
                <button
                  type="button"
                  className={c("btn line small push")}
                  disabled={isRunning}
                  onClick={() => { setReloadMap(true); setSwitchTo(ed); }}
                >
                  Switch to this
                </button>
              </li>
            ))}
          </ul>
        )}
        {isRunning && <p className={c("muted sm")} style={{ marginTop: 12 }}>A step is running: switching waits until it finishes.</p>}
      </section>
    );
  };

  const live = editions?.live_year || status?.live_year || "the live edition";
  return (
    <>
      <div className={c("head")}><h1>Handbook update</h1></div>
      {progress()}
      {status?.year && loadingReview && !review && (
        <section className={c("box")}><Loading>Loading the review (the first time takes about half a minute)…</Loading></section>
      )}
      {status?.year && review?.error && !review.available && (
        <section className={c("box")}>
          <Status tone="bad">The review can’t be read</Status>
          <p className={c("wrapx")} style={{ marginTop: 8 }}>{review.error}</p>
        </section>
      )}
      {status?.year && review?.available && (
        <Review
          key={status.key ?? status.year}
          review={review}
          loading={loadingReview}
          atReview={status.stage === "review"}
          onDecide={props.onDecide}
        />
      )}
      <div className={c("g2")} style={{ marginTop: 16 }}>
        {results()}
        {saved()}
      </div>

      {goingLive && status && (
        <Dialog
          title={`Put ${status.year} live?`}
          text={`The ${live} edition is saved first, so you can go back.`}
          ok="Go live now"
          onClose={() => setGoingLive(false)}
          onSubmit={() => { setGoingLive(false); props.onRun("go_live", options); }}
        />
      )}
      {switchTo && (
        <Dialog
          title={`Switch to ${switchTo.academic_year}?`}
          text={`This puts back the edition saved on ${fmtDateTime(switchTo.created)}: handbook, rules, travel data and cut-offs. The live ${live} is saved first, so you can come back. Students get it from their next search.`}
          ok="Switch"
          onClose={() => setSwitchTo(null)}
          onSubmit={() => { setSwitchTo(null); props.onSwitch(switchTo.name, reloadMap); }}
        >
          <Check className="field" checked={reloadMap} onChange={setReloadMap}>
            Load the course map too, so the two match (Neo4j must be running)
          </Check>
        </Dialog>
      )}
    </>
  );
}

/** One item at a time: everything the AI wrote or doubted. After a decision the next open one comes up. */
function Review({ review, loading, atReview, onDecide }: {
  review: AdminReview;
  loading: boolean;
  atReview: boolean;
  onDecide: AdminHandbookTabProps["onDecide"];
}) {
  const [at, setAt] = useState<string | null>(null);
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [saving, setSaving] = useState(false);

  const items = itemsOf(review);
  const left = items.filter((x) => !x.done).length;
  if (items.length === 0) {
    return (
      <section className={c("box")}>
        <div className={c("bh")}><h2>Your review</h2></div>
        <p className={c("muted")}>
          Nothing to decide: every rule came from the handbook parsers or from last year.
          {atReview ? " Press Continue." : ""}
        </p>
      </section>
    );
  }
  const index = Math.max(0, items.findIndex((x) => (at ? x.key === at : !x.done)));
  const item = items[index];
  const note = notes[item.key] ?? "";

  const decide = async (path: string, body: unknown, doneMsg: string) => {
    const next = [...items.slice(index + 1), ...items.slice(0, index)].find((x) => !x.done);
    setSaving(true);
    if (await onDecide(path, body, doneMsg)) setAt(next?.key ?? item.key);
    setSaving(false);
  };

  const button = (text: string, path: string, body: object, doneMsg: string, main = true, disabled = false) => (
    <button
      type="button"
      className={c("btn", !main && "line")}
      disabled={saving || disabled}
      onClick={() => void decide(path, body, doneMsg)}
    >
      {text}
    </button>
  );
  const noteBox = (
    <input
      className={c("input")}
      aria-label="Note"
      placeholder="Note (optional)"
      value={note}
      onChange={(e) => { const text = e.target.value; setNotes((n) => ({ ...n, [item.key]: text })); }}
    />
  );
  const title = (name: string, kind: string, state: ReactNode) => (
    <div className={c("row")}>
      <h3 className={c("wrapx")}>{name}</h3>
      <span className={c("tag")}>{kind}</span>
      {state}
    </div>
  );

  const finding = (f: AdminFinding) => {
    const path = `/review/findings/${encodeURIComponent(f.id)}`;
    return (
      <>
        {title(
          `Page ${f.page}: ${f.title}`,
          f.kind ? `AI reader: ${f.kind}` : "AI reader",
          f.ack && <Status>{f.ack.verdict === "real" ? "Real problem, fixed" : "Not a problem"}</Status>,
        )}
        <p className={c("muted")} style={{ marginTop: 10 }}><b>{f.item}</b>: {f.explanation}</p>
        <div className={c("cmp")}>
          <div><span className={c("lbl")}>Our data</span><div className={c("wrapx scroll")}>{f.extracted || "—"}</div></div>
          <div><span className={c("lbl")}>The PDF, as the AI read it</span><div className={c("wrapx scroll")}>{f.pdf || "—"}</div></div>
        </div>
        {f.ack?.note && <p className={c("muted sm")} style={{ marginBottom: 14 }}>Note: {f.ack.note}</p>}
        <div className={c("act")}>
          {noteBox}
          {button("Not a problem", path, { verdict: "ok", note }, "Saved: not a problem", false)}
          {button("Real problem, fixed", path, { verdict: "real", note }, "Saved: real problem, fixed")}
        </div>
      </>
    );
  };

  const rule = (r: AdminCard) => {
    const path = `/review/rules/${encodeURIComponent(r.id)}`;
    return (
      <>
        {title(
          r.title,
          "AI rule",
          <>
            {r.status === "approved" && <Status>Approved</Status>}
            {r.status === "rejected" && <Status tone="bad">Rejected, back to the AI</Status>}
            {r.status === "stale" && <Status tone="warn">Changed since you approved it</Status>}
            {r.review_status === "unverified" && <Status tone="warn">Written by one model only: read it carefully</Status>}
            {r.blocked && <Status tone="bad">Fails the checks</Status>}
          </>,
        )}
        <div className={c("cmp")}>
          <div>
            <span className={c("lbl")}>The handbook says</span>
            <div className={c("wrapx scroll")}>{plainHandbookText(r.text)}</div>
          </div>
          <div>
            <span className={c("lbl")}>The rule the app will use</span>
            <ul className={c("scroll")}>
              {r.plain.map((line, i) => (
                <li key={i} className={c(/^(EITHER|OR) option/.test(line.trim()) ? "option" : line.startsWith("    ") && "sub2")}>
                  {line.trim()}
                </li>
              ))}
            </ul>
          </div>
        </div>
        {(r.eligible.length > 0 || r.not_eligible.length > 0) && (
          <>
            <span className={c("sub")}>Example students (* = a subject this section does not list)</span>
            <div className={c("ex")}>
              {r.eligible.map((s, i) => <span key={`y${i}`}><b>Can apply</b> {s}</span>)}
              {r.not_eligible.map((s, i) => <span key={`n${i}`} className={c("n")}><b>Can’t apply</b> {s}</span>)}
            </div>
          </>
        )}
        {r.issues.map((issue, i) => (
          <p key={i} className={c("warnbox", issue.level === "blocking" ? "bad" : issue.level === "warning" && "warn")}>{issue.message}</p>
        ))}
        <div className={c("act")}>
          {noteBox}
          {button("Reject", path, { decision: "rejected", note }, "Rejected: it goes back to the AI when you continue", false)}
          {button("Approve", path, { decision: "approved", note }, "Rule approved", true, Boolean(r.blocked))}
        </div>
      </>
    );
  };

  const category = (g: AdminCategory) => (
    <>
      {title(`${g.code} ${g.name}`, "New course", g.accepted && <Status>Confirmed</Status>)}
      <div className={c("cmp")}>
        <div>
          <span className={c("lbl")}>Copied from</span>
          <p className={c("wrapx")}>{g.copied_from || "—"}</p>
          <p className={c("muted sm")} style={{ marginTop: 8 }}>
            The most similar course already in PodiGuide. To change the marks, edit
            {" "}<code>data/reference/course_categories.json</code>.
          </p>
        </div>
        <div>
          <span className={c("lbl")}>Interest marks out of 10</span>
          <div className={c("hb")}>
            {Object.entries(g.marks).sort((a, b) => b[1] - a[1]).map(([k, v]) => (
              <div key={k}>
                <span>{k.replace(/_/g, " ")}</span>
                <span className={c("bar1")}><i style={{ width: `${v * 10}%` }} /></span>
                <b>{v}</b>
              </div>
            ))}
          </div>
        </div>
      </div>
      {!g.accepted && (
        <div className={c("act")}>
          {button("Confirm marks", `/review/categories/${encodeURIComponent(g.code)}`, {}, "Marks confirmed")}
        </div>
      )}
    </>
  );

  return (
    <section className={c("box")} aria-busy={saving || loading}>
      <div className={c("bh")}>
        <h2>Your review</h2>
        <span className={c("muted sm")}>{items.length - left} of {items.length} decided</span>
        {(loading || saving) && <span className={c("spin")} aria-hidden="true" />}
        <div className={c("pips")}>
          {items.map((x, i) => (
            <button
              key={x.key}
              type="button"
              className={c(x.done && "d")}
              aria-current={i === index ? "true" : undefined}
              aria-label={`Item ${i + 1}${x.done ? ", decided" : ""}`}
              onClick={() => setAt(x.key)}
            >
              {i + 1}
            </button>
          ))}
        </div>
      </div>
      {left === 0 && (
        <p className={c("muted")} style={{ marginBottom: 14 }}>
          {plural(items.length, "item")} decided.{atReview ? " Press Continue above." : ""}
        </p>
      )}
      {item.kind === "finding" ? finding(item.data) : item.kind === "rule" ? rule(item.data) : category(item.data)}
    </section>
  );
}
