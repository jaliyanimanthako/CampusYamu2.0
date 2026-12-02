import { useCallback, useEffect, useState, type FormEvent } from "react";
import type { SupabaseClient } from "@supabase/supabase-js";
import {
  adminApi,
  buildQuery,
  type AdminAuditEntry,
  type AdminCosts,
  type AdminUsageResponse,
} from "../../api/adminClient";

interface AdminCostsTabProps {
  sb: SupabaseClient | null;
  liveYear?: string | null;
  onAuthFailure: (message: string) => void;
  onToast: (message: string) => void;
}

function money(v?: number | null, digits = 2): string {
  return `$${Number(v || 0).toFixed(digits)}`;
}

export function AdminCostsTab({
  sb,
  liveYear,
  onAuthFailure,
  onToast,
}: AdminCostsTabProps) {
  const [days, setDays] = useState(30);
  const [costs, setCosts] = useState<AdminCosts | null>(null);
  const [usage, setUsage] = useState<AdminUsageResponse | null>(null);
  const [audit, setAudit] = useState<AdminAuditEntry[]>([]);
  const [auditFilter, setAuditFilter] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [budgetOpen, setBudgetOpen] = useState(false);
  const [dailyUsd, setDailyUsd] = useState("");
  const [monthlyUsd, setMonthlyUsd] = useState("");
  const [autoPause, setAutoPause] = useState<string[]>(["research"]);
  const [budgetReason, setBudgetReason] = useState("");
  const [savingBudget, setSavingBudget] = useState(false);
  const [budgetError, setBudgetError] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [c, u, a] = await Promise.all([
        adminApi<AdminCosts>(`/costs?days=${days}`, sb, undefined, onAuthFailure),
        adminApi<AdminUsageResponse>(
          `/usage${buildQuery({ days, year: liveYear || null })}`,
          sb,
          undefined,
          onAuthFailure,
        ).catch(() => null),
        adminApi<AdminAuditEntry[]>(
          `/audit${buildQuery({ limit: 50, action: auditFilter || null })}`,
          sb,
          undefined,
          onAuthFailure,
        ).catch(() => []),
      ]);
      setCosts(c);
      setUsage(u);
      setAudit(a);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load costs.");
    } finally {
      setLoading(false);
    }
  }, [days, liveYear, auditFilter, sb, onAuthFailure]);

  useEffect(() => {
    void load();
  }, [load]);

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
      setBudgetError("Please enter a reason (at least 3 characters).");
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
      setCosts(next);
      setBudgetOpen(false);
      onToast("AI spend budget updated.");
    } catch (err) {
      setBudgetError(err instanceof Error ? err.message : "Could not save budget.");
    } finally {
      setSavingBudget(false);
    }
  };

  const toggleAutoPause = (feat: string) => {
    setAutoPause((prev) => (prev.includes(feat) ? prev.filter((x) => x !== feat) : [...prev, feat]));
  };

  return (
    <>
      <section className="card">
        <div className="adm-row-between">
          <div>
            <span className="label">Student API AI spend</span>
            <h2>Costs &amp; budget</h2>
          </div>
          <div className="adm-inline-actions">
            <select className="select" style={{ width: "auto", height: 38 }} value={days} onChange={(e) => setDays(Number(e.target.value))}>
              <option value={7}>Last 7 days</option>
              <option value={30}>Last 30 days</option>
              <option value={90}>Last 90 days</option>
            </select>
            <button type="button" className="btn outline sm" onClick={openBudget}>
              Set budget
            </button>
          </div>
        </div>

        {error ? (
          <p className="warn-text" style={{ marginTop: 14 }}>{error}</p>
        ) : loading && !costs ? (
          <div className="empty">Loading AI costs…</div>
        ) : costs ? (
          <>
            <div className="kpis" style={{ marginTop: 14 }}>
              <div className="kpi">
                <div className="k-label">Today</div>
                <div className="k-val">{money(costs.status?.today_usd, 3)}</div>
                <div className="k-sub">
                  {costs.status?.budget?.daily_usd
                    ? `of ${money(costs.status.budget.daily_usd)} (${costs.status.day_percent ?? 0}%)`
                    : "No daily cap"}
                </div>
              </div>
              <div className="kpi">
                <div className="k-label">This month</div>
                <div className="k-val">{money(costs.status?.month_usd, 2)}</div>
                <div className="k-sub">
                  {costs.status?.budget?.monthly_usd
                    ? `of ${money(costs.status.budget.monthly_usd)} (${costs.status.month_percent ?? 0}%)`
                    : "No monthly cap"}
                </div>
              </div>
              <div className="kpi">
                <div className="k-label">Period total ({costs.days}d)</div>
                <div className="k-val">{money(costs.total_usd, 2)}</div>
                <div className="k-sub">Status: {costs.status?.level || "ok"}</div>
              </div>
              <div className="kpi">
                <div className="k-label">Langfuse</div>
                <div className="k-val">{usage && !usage.unavailable ? money(usage.totals?.cost_period, 2) : "—"}</div>
                <div className="k-sub">{usage?.unavailable ? "Offline" : `${usage?.totals?.students_period ?? 0} students`}</div>
              </div>
            </div>

            {costs.unpriced_models?.length > 0 && (
              <div className="issue" style={{ marginTop: 14 }}>
                Unpriced models (tokens counted, USD unknown):{" "}
                {costs.unpriced_models.map((m) => m.model).join(", ")}
              </div>
            )}

            <div className="two" style={{ marginTop: 16 }}>
              <div className="box">
                <span className="label">By feature</span>
                {costs.by_feature.length === 0 ? (
                  <p className="muted" style={{ margin: 0 }}>No calls recorded in this window.</p>
                ) : (
                  <div className="tbl-wrap">
                    <table className="tbl">
                      <thead>
                        <tr>
                          <th>Feature</th>
                          <th>Calls</th>
                          <th>Cost</th>
                        </tr>
                      </thead>
                      <tbody>
                        {costs.by_feature.map((f) => (
                          <tr key={f.feature}>
                            <td>{f.feature}</td>
                            <td>{f.calls}</td>
                            <td>{money(f.usd, 4)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>

              <div className="box">
                <span className="label">By model</span>
                {costs.by_model.length === 0 ? (
                  <p className="muted" style={{ margin: 0 }}>No model calls recorded.</p>
                ) : (
                  <div className="tbl-wrap">
                    <table className="tbl">
                      <thead>
                        <tr>
                          <th>Model</th>
                          <th>Calls</th>
                          <th>Cost</th>
                        </tr>
                      </thead>
                      <tbody>
                        {costs.by_model.map((m) => (
                          <tr key={m.model}>
                            <td><code>{m.model}</code></td>
                            <td>{m.calls}</td>
                            <td>{money(m.usd, 4)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            </div>

            {costs.alerts?.length > 0 && (
              <div className="box" style={{ marginTop: 14 }}>
                <span className="label">Budget alerts &amp; auto-pauses</span>
                <ul className="summary">
                  {costs.alerts.map((al, i) => (
                    <li key={i}>
                      <code>{al.action}</code> · {al.at.slice(0, 16).replace("T", " ")}
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </>
        ) : null}
      </section>

      <section className="card">
        <div className="adm-row-between">
          <div>
            <span className="label">Activity trail</span>
            <h2>Audit log</h2>
          </div>
          <select
            className="select"
            style={{ width: "auto", height: 38 }}
            value={auditFilter}
            onChange={(e) => setAuditFilter(e.target.value)}
          >
            <option value="">All actions</option>
            <option value="user.*">User actions</option>
            <option value="plan.*">Plan actions</option>
            <option value="site.*">Site switches</option>
            <option value="cost.*">Cost alerts</option>
          </select>
        </div>

        {audit.length === 0 ? (
          <div className="empty">No audit entries matching this filter.</div>
        ) : (
          <div className="tbl-wrap" style={{ marginTop: 10 }}>
            <table className="tbl">
              <thead>
                <tr>
                  <th>When</th>
                  <th>Action</th>
                  <th>Admin</th>
                  <th>Reason</th>
                </tr>
              </thead>
              <tbody>
                {audit.map((a, i) => (
                  <tr key={`${a.at}-${i}`}>
                    <td>{a.at.slice(0, 16).replace("T", " ")}</td>
                    <td><code>{a.action}</code></td>
                    <td>{a.email || a.admin}</td>
                    <td>{a.reason || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {budgetOpen && (
        <div className="adm-modal-backdrop" role="presentation" onClick={() => !savingBudget && setBudgetOpen(false)}>
          <form className="card adm-modal" onClick={(e) => e.stopPropagation()} onSubmit={saveBudget}>
            <h3>Set AI spend budget</h3>
            <div className="two">
              <div className="field">
                <label htmlFor="bg-day">Daily limit (USD)</label>
                <input id="bg-day" className="input" type="number" min="0.01" step="0.01" placeholder="No limit" value={dailyUsd} onChange={(e) => setDailyUsd(e.target.value)} />
              </div>
              <div className="field">
                <label htmlFor="bg-mo">Monthly limit (USD)</label>
                <input id="bg-mo" className="input" type="number" min="0.01" step="0.01" placeholder="No limit" value={monthlyUsd} onChange={(e) => setMonthlyUsd(e.target.value)} />
              </div>
            </div>
            <div className="field">
              <label>Auto-pause at 100%</label>
              <div className="adm-inline-actions" style={{ gap: 14, flexWrap: "wrap" }}>
                {["chat", "ai_recommendations", "research"].map((f) => (
                  <label key={f} className="check">
                    <input type="checkbox" checked={autoPause.includes(f)} onChange={() => toggleAutoPause(f)} />
                    {f}
                  </label>
                ))}
              </div>
            </div>
            <div className="field">
              <label htmlFor="bg-reason">Reason (audit log)</label>
              <input id="bg-reason" className="input" required minLength={3} value={budgetReason} onChange={(e) => setBudgetReason(e.target.value)} />
            </div>
            {budgetError && <p className="warn-text">{budgetError}</p>}
            <div className="actions" style={{ justifyContent: "flex-end" }}>
              <button type="button" className="btn outline sm" disabled={savingBudget} onClick={() => setBudgetOpen(false)}>
                Cancel
              </button>
              <button type="submit" className="btn sm" disabled={savingBudget}>
                {savingBudget ? "Saving…" : "Save budget"}
              </button>
            </div>
          </form>
        </div>
      )}
    </>
  );
}
