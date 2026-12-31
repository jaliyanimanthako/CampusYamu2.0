import { useCallback, useEffect, useState, type FormEvent, type ReactNode } from "react";
import type { SupabaseClient } from "@supabase/supabase-js";
import {
  adminApi,
  buildQuery,
  type AdminAuditEntry,
  type AdminCosts,
  type AdminUsageResponse,
} from "../../api/adminClient";
import {
  Action,
  Bars,
  Check,
  DayChart,
  Dialog,
  Empty,
  FEATURE_NAMES,
  FEATURES,
  Field,
  Loading,
  REASON_SHORT,
  Reason,
  Status,
  Table,
  Tabs,
  c,
  fmtDate,
  fmtDateTime,
  usd,
} from "./parts.tsx";

interface AdminCostsTabProps {
  sb: SupabaseClient | null;
  liveYear?: string | null;
  onAuthFailure: (message: string) => void;
  onToast: (message: string) => void;
}

const TABS = [
  ["spend", "Spending"],
  ["students", "Students"],
  ["book", "Handbook update"],
  ["health", "Health"],
  ["log", "Activity log"],
] as const;
type Tab = (typeof TABS)[number][0];

const int = (v?: number | null) => Number(v || 0).toLocaleString("en");
const message = (err: unknown, fallback: string) => (err instanceof Error ? err.message : fallback);

/** The server leaves out the days without a call: put them back as zero, up to today (Sri Lanka time). */
function everyDay(costs: AdminCosts): { day: string; usd: number }[] {
  const spent = new Map(costs.by_day.map((d) => [d.day, d.cost_usd]));
  const today = new Date(new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Colombo" }));   // midnight UTC
  return Array.from({ length: costs.days }, (_, i) => {
    const day = new Date(today.getTime() - (costs.days - 1 - i) * 86_400_000).toISOString().slice(0, 10);
    return { day, usd: spent.get(day) ?? 0 };
  });
}

/** Spending comes from the student API's own count; students, handbook update and health come from Langfuse. */
export function AdminCostsTab({ sb, liveYear, onAuthFailure, onToast }: AdminCostsTabProps) {
  const [tab, setTab] = useState<Tab>("spend");
  const [days, setDays] = useState(30);
  const [costs, setCosts] = useState<AdminCosts | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [usage, setUsage] = useState<AdminUsageResponse | null>(null);
  const [usageError, setUsageError] = useState<string | null>(null);
  const [loadingUsage, setLoadingUsage] = useState(true);
  const [audit, setAudit] = useState<AdminAuditEntry[] | null>(null);
  const [auditError, setAuditError] = useState<string | null>(null);
  const [auditFilter, setAuditFilter] = useState("");

  const [budgetOpen, setBudgetOpen] = useState(false);
  const [dailyUsd, setDailyUsd] = useState("");
  const [monthlyUsd, setMonthlyUsd] = useState("");
  const [autoPause, setAutoPause] = useState<string[]>(["research"]);
  const [budgetReason, setBudgetReason] = useState("");
  const [savingBudget, setSavingBudget] = useState(false);
  const [budgetError, setBudgetError] = useState("");

  // Each one loads by itself: Langfuse can be slow or off, and must not hold back the spending.
  // `live` drops an answer that comes after the period or filter has changed again.
  useEffect(() => {
    let live = true;
    setError(null);
    adminApi<AdminCosts>(`/costs?days=${days}`, sb, undefined, onAuthFailure)
      .then((res) => live && setCosts(res))
      .catch((err) => live && setError(message(err, "Could not load costs.")));
    return () => { live = false; };
  }, [days, sb, onAuthFailure]);

  const loadUsage = useCallback(() => {
    let live = true;
    setLoadingUsage(true);
    setUsageError(null);
    adminApi<AdminUsageResponse>(`/usage${buildQuery({ days, year: liveYear || null })}`, sb, undefined, onAuthFailure)
      .then((res) => {
        if (!live) return;
        setUsage(res.unavailable ? null : res);
        if (res.unavailable) setUsageError(res.unavailable);
      })
      .catch((err) => {
        if (!live) return;
        setUsage(null);
        setUsageError(message(err, "Could not read Langfuse."));
      })
      .finally(() => live && setLoadingUsage(false));
    return () => { live = false; };
  }, [days, liveYear, sb, onAuthFailure]);
  useEffect(() => loadUsage(), [loadUsage]);

  useEffect(() => {
    let live = true;
    setAuditError(null);
    adminApi<AdminAuditEntry[]>(`/audit${buildQuery({ limit: 50, action: auditFilter || null })}`, sb, undefined, onAuthFailure)
      .then((res) => live && setAudit(res))
      .catch((err) => live && setAuditError(message(err, "Could not load the activity log.")));
    return () => { live = false; };
  }, [auditFilter, sb, onAuthFailure]);

  const openBudget = () => {
    const b = costs?.status?.budget;
    setDailyUsd(b?.daily_usd != null ? String(b.daily_usd) : "");
    setMonthlyUsd(b?.monthly_usd != null ? String(b.monthly_usd) : "");
    setAutoPause(b?.auto_pause ?? ["research"]);
    setBudgetReason("");
    setBudgetError("");
    setBudgetOpen(true);
  };

  const saveBudget = async (e: FormEvent) => {
    e.preventDefault();
    if (budgetReason.trim().length < 3) {
      setBudgetError(REASON_SHORT);
      return;
    }
    setSavingBudget(true);
    setBudgetError("");
    try {
      const next = await adminApi<AdminCosts>(
        "/costs/budget",
        sb,
        {
          daily_usd: dailyUsd.trim() ? Number(dailyUsd.trim()) : null,
          monthly_usd: monthlyUsd.trim() ? Number(monthlyUsd.trim()) : null,
          alert_at: [50, 80, 100],
          auto_pause: autoPause,
          reason: budgetReason.trim(),
        },
        onAuthFailure,
      );
      // The answer always covers 30 days: keep the period on screen and take only the new budget from it.
      setCosts((now) => (now ? { ...now, status: next.status, alerts: next.alerts } : next));
      setBudgetOpen(false);
      onToast("AI budget saved.");
    } catch (err) {
      setBudgetError(message(err, "Could not save the budget."));
    } finally {
      setSavingBudget(false);
    }
  };

  const limitOf = (percent?: number | null, limit?: number | null) =>
    limit ? (
      <>
        <span>of {usd(limit)}</span>
        <div className={c("meter")}>
          <i className={c((percent ?? 0) >= 100 && "over")} style={{ width: `${Math.min(100, percent ?? 0)}%` }} />
        </div>
      </>
    ) : (
      <span>No limit set</span>
    );

  const spending = () => {
    if (error) return <p className={c("err")} role="alert">{error}</p>;
    if (!costs) return <Loading>Loading AI costs…</Loading>;
    const chart = everyDay(costs);
    const st = costs.status;
    const bars = (rows: AdminCosts["by_feature"]) =>
      rows.map((r) => ({
        name: FEATURE_NAMES[r.name] ?? r.name,
        value: r.cost_usd,
        text: usd(r.cost_usd),
        title: `${int(r.calls)} calls, ${int(r.input_tokens)} tokens in, ${int(r.output_tokens)} out`,
      }));
    return (
      <>
        <section className={c("box figs")}>
          <div>
            <span>Today</span>
            <b className={c("num")}>{usd(st?.today_usd)}</b>
            {limitOf(st?.day_percent, st?.budget?.daily_usd)}
          </div>
          <div>
            <span>This month</span>
            <b className={c("num")}>{usd(st?.month_usd)}</b>
            {limitOf(st?.month_percent, st?.budget?.monthly_usd)}
          </div>
          <div>
            <span>Last {costs.days} days</span>
            <b className={c("num")}>{usd(costs.total_usd)}</b>
            <span>{usd(costs.total_usd / costs.days)} a day</span>
          </div>
          <div>
            <span>Students helped</span>
            <b className={c("num")}>{usage ? int(usage.totals.students_period) : "—"}</b>
            <span>{usage ? `${int(usage.totals.students_today)} today` : loadingUsage ? "Reading Langfuse…" : "Langfuse is off"}</span>
          </div>
        </section>

        {costs.unpriced_models.length > 0 && (
          <p className={c("warnbox warn")} style={{ marginTop: 16 }}>
            No price known, so not counted in dollars: {costs.unpriced_models.map((m) => m.model).join(", ")}
          </p>
        )}

        <section className={c("box")} style={{ marginTop: 16 }}>
          <div className={c("bh")}><h2>AI cost per day</h2></div>
          {costs.total_usd > 0 ? (
            <>
              <DayChart days={chart} />
              <details style={{ marginTop: 14 }}>
                <summary>Show as a table</summary>
                <Table heads={[["Day"], ["Cost", "r"]]}>
                  {[...chart].reverse().map((d) => (
                    <tr key={d.day}><td>{d.day}</td><td className={c("r")}>{usd(d.usd)}</td></tr>
                  ))}
                </Table>
              </details>
            </>
          ) : (
            <p className={c("muted")}>No AI cost in this period.</p>
          )}
        </section>

        {costs.total_usd > 0 && (
          <div className={c("g2")} style={{ marginTop: 16 }}>
            <section className={c("box")}>
              <div className={c("bh")}><h2>By feature</h2></div>
              <Bars rows={bars(costs.by_feature)} />
            </section>
            <section className={c("box")}>
              <div className={c("bh")}><h2>By AI model</h2></div>
              <Bars rows={bars(costs.by_model)} />
            </section>
          </div>
        )}

        {costs.alerts.length > 0 && (
          <section className={c("box")}>
            <div className={c("bh")}><h2>Budget alerts and changes</h2></div>
            <ul className={c("plain")}>
              {costs.alerts.map((al, i) => (
                <li key={i}><Action name={al.action} /><span className={c("muted sm push")}>{fmtDateTime(al.at)}</span></li>
              ))}
            </ul>
          </section>
        )}
      </>
    );
  };

  /** The tabs that need Langfuse. */
  const fromLangfuse = (show: (u: AdminUsageResponse) => ReactNode) =>
    usage ? (
      show(usage)
    ) : loadingUsage ? (
      <Loading>Reading Langfuse…</Loading>
    ) : (
      <section className={c("box")}>
        <Status tone="bad">Langfuse can’t be read</Status>
        <p className={c("wrapx")} style={{ margin: "8px 0" }}>{usageError}</p>
        <p className={c("muted sm")} style={{ marginBottom: 14 }}>
          It has to run while students use the app: calls made while it is off are not recorded here.
        </p>
        <button type="button" className={c("btn line small")} onClick={() => loadUsage()}>Try again</button>
      </section>
    );

  const students = (u: AdminUsageResponse) => (
    <>
      <section className={c("box figs")}>
        <div><span>Students today</span><b className={c("num")}>{int(u.totals.students_today)}</b><span>{int(u.totals.students_7d)} in 7 days</span></div>
        <div><span>Chat questions</span><b className={c("num")}>{int(u.totals.chats_7d)}</b><span>In 7 days</span></div>
        <div><span>Recommendations</span><b className={c("num")}>{int(u.totals.recommendations_7d)}</b><span>In 7 days</span></div>
        <div><span>Career research</span><b className={c("num")}>{int(u.totals.career_7d)}</b><span>In 7 days</span></div>
      </section>
      <section className={c("box")}>
        <div className={c("bh")}>
          <h2>Who uses AI the most</h2>
          <span className={c("muted sm")}>Short account ids, not names</span>
        </div>
        {u.students.length === 0 ? (
          <p className={c("muted")}>Nobody in this period.</p>
        ) : (
          <Table heads={[["Student"], ["Chat", "r hp"], ["Recommendations", "r hp"], ["Career", "r hp"], ["Cost", "r"], ["Last active", "hp"]]}>
            {u.students.map((s) => (
              <tr key={s.student}>
                <td><code>{String(s.student).slice(0, 8)}</code></td>
                <td className={c("r hp")}>{int(s.chat)}</td>
                <td className={c("r hp")}>{int(s.recommendations)}</td>
                <td className={c("r hp")}>{int(s.career)}</td>
                <td className={c("r")}>{usd(s.cost)}</td>
                <td className={c("hp")}>{fmtDate(s.last_day)}</td>
              </tr>
            ))}
          </Table>
        )}
      </section>
    </>
  );

  const handbook = (u: AdminUsageResponse) => {
    const h = u.handbook_update;
    if (!h) return <section className={c("box")}><p className={c("muted")}>No handbook update to show.</p></section>;
    return (
      <section className={c("box")}>
        <div className={c("bh")}><h2>{h.year}: guess and real cost</h2></div>
        <dl className={c("kv")} style={{ marginBottom: 18 }}>
          <dt>Guess before the steps ran</dt>
          <dd>{usd(h.estimate_usd)}</dd>
          <dt>Real cost, from Langfuse</dt>
          <dd>{h.actual ? `${usd(h.actual.cost)} (${int(h.actual.calls)} calls)` : "Not recorded"}</dd>
        </dl>
        {(h.steps ?? []).length > 0 && (
          <Table heads={[["Paid step"], ["Guess", "r"], ["When"]]}>
            {(h.steps ?? []).map((x, i) => (
              <tr key={i}>
                <td><b>{x.step}</b></td>
                <td className={c("r")} title={x.approximate ?? undefined}>
                  {x.estimate_usd == null ? "No price then" : `${x.approximate ? "≈ " : ""}${usd(x.estimate_usd)}`}
                </td>
                <td>{x.at}</td>
              </tr>
            ))}
          </Table>
        )}
      </section>
    );
  };

  const health = (u: AdminUsageResponse) => (
    <>
      <section className={c("box")}>
        <div className={c("bh")}>
          <h2>Problems in the last {u.days} days</h2>
          <span className={c("muted sm")}>{int(u.health.calls)} AI calls in all</span>
        </div>
        {u.health.problems.length === 0 ? (
          <p className={c("muted")}>No failed or flagged calls.</p>
        ) : (
          <Table heads={[["Feature"], ["Level"], ["Calls", "r"]]}>
            {u.health.problems.map((p, i) => (
              <tr key={i}>
                <td><b>{p.feature}</b></td>
                <td>
                  <Status tone={p.level === "ERROR" ? "bad" : "warn"}>{p.level === "ERROR" ? "Failed" : "Warning"}</Status>
                </td>
                <td className={c("r")}>{int(p.count)}</td>
              </tr>
            ))}
          </Table>
        )}
      </section>
      <section className={c("box")}>
        <div className={c("bh")}>
          <h2>How long answers take</h2>
          <span className={c("muted sm")}>19 of 20 answers are faster than this</span>
        </div>
        <Bars
          rows={u.features.filter((f) => f.p95_latency_s).map((f) => ({
            name: f.feature,
            value: Number(f.p95_latency_s),
            text: `${Number(f.p95_latency_s).toFixed(1)} s`,
          }))}
        />
      </section>
      <section className={c("box")}>
        <div className={c("bh")}><h2>Every feature</h2></div>
        <Table heads={[["Feature"], ["For", "hp"], ["Runs", "r"], ["Cost", "r"], ["Each run", "r hp"]]}>
          {u.features.map((f) => (
            <tr key={f.feature}>
              <td><b>{f.feature}</b></td>
              <td className={c("hp")}>{f.audience}</td>
              <td className={c("r")}>{int(f.runs)}</td>
              <td className={c("r")}>{usd(f.cost)}</td>
              <td className={c("r hp")}>{usd(f.avg_cost)}</td>
            </tr>
          ))}
        </Table>
      </section>
      <section className={c("box")}>
        <div className={c("bh")}><h2>Every AI model</h2></div>
        <Table heads={[["Model"], ["Calls", "r hp"], ["Tokens in", "r hp"], ["Tokens out", "r hp"], ["Cost", "r"]]}>
          {u.models.map((m) => (
            <tr key={m.model}>
              <td><code>{m.model}</code></td>
              <td className={c("r hp")}>{int(m.calls)}</td>
              <td className={c("r hp")}>{int(m.input_tokens)}</td>
              <td className={c("r hp")}>{int(m.output_tokens)}</td>
              <td className={c("r")}>{usd(m.cost)}</td>
            </tr>
          ))}
        </Table>
        <details style={{ marginTop: 14 }}>
          <summary>Every day</summary>
          <Table heads={[["Day"], ["Runs", "r"], ["Students", "r"], ["Cost", "r"], ["Cost by feature", "hp"]]}>
            {[...u.daily].reverse().map((d) => (
              <tr key={d.date}>
                <td>{d.date}</td>
                <td className={c("r")}>{int(d.runs)}</td>
                <td className={c("r")}>{int(d.students)}</td>
                <td className={c("r")}>{usd(d.cost)}</td>
                <td className={c("hp muted")}>
                  {Object.entries(d.by_feature ?? {}).filter(([, v]) => v > 0).map(([f, v]) => `${f} ${usd(v)}`).join(", ") || "—"}
                </td>
              </tr>
            ))}
          </Table>
        </details>
      </section>
    </>
  );

  const log = () => (
    <section className={c("box")}>
      <div className={c("bh")}>
        <h2>What admins did</h2>
        <select className={c("input pick push")} aria-label="Show" value={auditFilter} onChange={(e) => setAuditFilter(e.target.value)}>
          <option value="">Everything</option>
          <option value="user.*">Users</option>
          <option value="plan.*">Plans</option>
          <option value="site.*">Site</option>
          <option value="cost.*">Costs</option>
          <option value="deploy.*">Deploy</option>
        </select>
      </div>
      {auditError ? (
        <p className={c("err")} role="alert">{auditError}</p>
      ) : !audit ? (
        <Loading />
      ) : audit.length === 0 ? (
        <Empty whale>Nothing here yet.</Empty>
      ) : (
        <Table heads={[["When"], ["What"], ["Admin", "hp"], ["Reason", "hp"]]}>
          {audit.map((a, i) => (
            <tr key={`${a.at}-${i}`}>
              <td>{fmtDateTime(a.at)}</td>
              <td><Action name={a.action} /></td>
              <td className={c("hp wrapx")}>{a.email || a.admin}</td>
              <td className={c("hp muted wrapx")}>{a.reason || "—"}</td>
            </tr>
          ))}
        </Table>
      )}
    </section>
  );

  return (
    <>
      <div className={c("head")}>
        <h1>Costs and activity</h1>
        {tab !== "log" && tab !== "book" && (
          <select className={c("input pick push")} aria-label="Period" value={days} onChange={(e) => setDays(Number(e.target.value))}>
            {[7, 30, 90].map((n) => <option key={n} value={n}>Last {n} days</option>)}
          </select>
        )}
        {tab === "spend" && (
          <button type="button" className={c("btn")} disabled={!costs} onClick={openBudget}>Set budget</button>
        )}
        {tab !== "spend" && tab !== "log" && usage?.langfuse && (
          <a className={c("btn line", tab === "book" && "push")} href={usage.langfuse} target="_blank" rel="noopener noreferrer">Open Langfuse</a>
        )}
      </div>
      <Tabs label="Costs and activity" items={TABS} value={tab} onChange={setTab} />

      {tab === "spend" && spending()}
      {tab === "students" && fromLangfuse(students)}
      {tab === "book" && fromLangfuse(handbook)}
      {tab === "health" && fromLangfuse(health)}
      {tab === "log" && log()}

      {budgetOpen && (
        <Dialog
          title="Set the AI budget"
          ok="Save budget"
          busy={savingBudget}
          error={budgetError}
          onClose={() => setBudgetOpen(false)}
          onSubmit={(e) => void saveBudget(e)}
        >
          <Field id="bg-day" label="Each day (USD)" size="h">
            <input id="bg-day" className={c("input")} type="number" min="0.01" step="0.01" placeholder="No limit" value={dailyUsd} onChange={(e) => setDailyUsd(e.target.value)} />
          </Field>
          <Field id="bg-mo" label="Each month (USD)" size="h">
            <input id="bg-mo" className={c("input")} type="number" min="0.01" step="0.01" placeholder="No limit" value={monthlyUsd} onChange={(e) => setMonthlyUsd(e.target.value)} />
          </Field>
          <div className={c("checks")}>
            {FEATURES.map(([id, name]) => (
              <Check
                key={id}
                checked={autoPause.includes(id)}
                onChange={(on) => setAutoPause((prev) => (on ? [...prev, id] : prev.filter((x) => x !== id)))}
              >
                Pause {name} when the budget is used up
              </Check>
            ))}
          </div>
          <Reason value={budgetReason} onChange={setBudgetReason} />
        </Dialog>
      )}
    </>
  );
}
