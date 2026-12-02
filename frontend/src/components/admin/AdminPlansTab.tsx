import { useCallback, useEffect, useState, type FormEvent } from "react";
import type { SupabaseClient } from "@supabase/supabase-js";
import {
  adminApi,
  type AdminBillingSummary,
  type AdminPlan,
  type AdminPlanLimit,
} from "../../api/adminClient";

interface AdminPlansTabProps {
  sb: SupabaseClient | null;
  onOpenUser: (userId: string) => void;
  onAuthFailure: (message: string) => void;
  onToast: (message: string) => void;
}

const FEATURES: [string, string][] = [
  ["chat", "Course chat"],
  ["ai_recommendations", "AI recommendations"],
  ["research", "Career research"],
];

function fmtLimit(lim?: AdminPlanLimit): string {
  if (!lim) return "—";
  const d = lim.day == null ? "∞/day" : `${lim.day}/day`;
  const m = lim.month == null ? "∞/mo" : `${lim.month}/mo`;
  return `${d} · ${m}`;
}

function emptyLimits(): Record<string, { day: string; month: string }> {
  return {
    chat: { day: "150", month: "3000" },
    ai_recommendations: { day: "30", month: "" },
    research: { day: "10", month: "100" },
  };
}

export function AdminPlansTab({
  sb,
  onOpenUser,
  onAuthFailure,
  onToast,
}: AdminPlansTabProps) {
  const [plans, setPlans] = useState<AdminPlan[]>([]);
  const [billing, setBilling] = useState<AdminBillingSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [editing, setEditing] = useState<AdminPlan | "new" | null>(null);
  const [planId, setPlanId] = useState("");
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [priceLkr, setPriceLkr] = useState("");
  const [priceUsd, setPriceUsd] = useState("");
  const [interval, setInterval] = useState<"" | "month" | "year">("month");
  const [sortOrder, setSortOrder] = useState("10");
  const [limits, setLimits] = useState<Record<string, { day: string; month: string }>>(emptyLimits);
  const [reason, setReason] = useState("");
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState("");

  const [quickModal, setQuickModal] = useState<
    { kind: "default" | "archive" | "restore"; plan: AdminPlan } | null
  >(null);
  const [quickReason, setQuickReason] = useState("");
  const [quickError, setQuickError] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [p, b] = await Promise.all([
        adminApi<AdminPlan[]>("/plans", sb, undefined, onAuthFailure),
        adminApi<AdminBillingSummary>("/billing/summary", sb, undefined, onAuthFailure),
      ]);
      setPlans(p);
      setBilling(b);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load plans and billing.");
    } finally {
      setLoading(false);
    }
  }, [sb, onAuthFailure]);

  useEffect(() => {
    void load();
  }, [load]);

  const openCreate = () => {
    setEditing("new");
    setPlanId("");
    setName("");
    setDescription("");
    setPriceLkr("");
    setPriceUsd("");
    setInterval("month");
    setSortOrder(String((plans.length + 1) * 10));
    setLimits(emptyLimits());
    setReason("");
    setFormError("");
  };

  const openEdit = (p: AdminPlan) => {
    setEditing(p);
    setPlanId(p.id);
    setName(p.name);
    setDescription(p.description || "");
    setPriceLkr(p.price_lkr != null ? String(p.price_lkr) : "");
    setPriceUsd(p.price_usd != null ? String(p.price_usd) : "");
    setInterval(p.billing_interval ?? "");
    setSortOrder(String(p.sort ?? 0));
    const nextLim: Record<string, { day: string; month: string }> = {};
    for (const [k] of FEATURES) {
      const cur = p.limits?.[k];
      nextLim[k] = {
        day: cur?.day != null ? String(cur.day) : "",
        month: cur?.month != null ? String(cur.month) : "",
      };
    }
    setLimits(nextLim);
    setReason("");
    setFormError("");
  };

  const savePlan = async (e: FormEvent) => {
    e.preventDefault();
    if (!editing) return;
    if (reason.trim().length < 3) {
      setFormError("Please enter a reason (at least 3 characters).");
      return;
    }
    setSaving(true);
    setFormError("");
    const parsedLimits: Record<string, AdminPlanLimit> = {};
    for (const [k] of FEATURES) {
      const row = limits[k] ?? { day: "", month: "" };
      parsedLimits[k] = {
        day: row.day.trim() ? Number(row.day.trim()) : null,
        month: row.month.trim() ? Number(row.month.trim()) : null,
      };
    }
    const payload = {
      ...(editing === "new" ? { id: planId.trim() } : {}),
      name: name.trim(),
      description: description.trim() || null,
      price_lkr: priceLkr.trim() ? Number(priceLkr.trim()) : null,
      price_usd: priceUsd.trim() ? Number(priceUsd.trim()) : null,
      billing_interval: interval || null,
      sort: Number(sortOrder || 0),
      limits: parsedLimits,
      reason: reason.trim(),
    };
    try {
      if (editing === "new") {
        await adminApi<AdminPlan>("/plans", sb, payload, onAuthFailure);
        onToast(`Created plan ${payload.name}.`);
      } else {
        await adminApi<AdminPlan>(`/plans/${encodeURIComponent(editing.id)}`, sb, payload, onAuthFailure);
        onToast(`Updated plan ${payload.name}.`);
      }
      setEditing(null);
      await load();
    } catch (err) {
      setFormError(err instanceof Error ? err.message : "Could not save plan.");
    } finally {
      setSaving(false);
    }
  };

  const submitQuick = async (e: FormEvent) => {
    e.preventDefault();
    if (!quickModal) return;
    if (quickReason.trim().length < 3) {
      setQuickError("Please enter a reason (at least 3 characters).");
      return;
    }
    setSaving(true);
    setQuickError("");
    try {
      const body =
        quickModal.kind === "default"
          ? { is_default: true, reason: quickReason.trim() }
          : { active: quickModal.kind === "restore", reason: quickReason.trim() };
      await adminApi<AdminPlan>(
        `/plans/${encodeURIComponent(quickModal.plan.id)}`,
        sb,
        body,
        onAuthFailure,
      );
      onToast(`Updated ${quickModal.plan.name}.`);
      setQuickModal(null);
      await load();
    } catch (err) {
      setQuickError(err instanceof Error ? err.message : "Update failed.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <>
      <section className="card">
        <div className="adm-row-between">
          <div>
            <span className="label">Subscription tiers</span>
            <h2>Plans</h2>
          </div>
          <div className="adm-inline-actions">
            <button type="button" className="btn outline sm" onClick={() => void load()}>
              Refresh
            </button>
            <button type="button" className="btn sm" onClick={openCreate}>
              + New plan
            </button>
          </div>
        </div>

        {error ? (
          <p className="warn-text" style={{ marginTop: 14 }}>{error}</p>
        ) : loading && plans.length === 0 ? (
          <div className="empty">Loading plans…</div>
        ) : (
          <div className="adm-plan-grid">
            {plans.map((p) => (
              <div key={p.id} className={`item ${!p.active ? "decided" : ""}`}>
                <div className="item-head">
                  <div>
                    <h3>{p.name}</h3>
                    <span className="muted">
                      <code>{p.id}</code>
                      {p.price_lkr != null || p.price_usd != null
                        ? ` · ${p.price_lkr != null ? `LKR ${p.price_lkr}` : ""}${p.price_lkr != null && p.price_usd != null ? " / " : ""}${p.price_usd != null ? `$${p.price_usd}` : ""}${p.billing_interval ? ` per ${p.billing_interval}` : ""}`
                        : " · Free"}
                    </span>
                  </div>
                  <div className="chips">
                    {p.is_default && <span className="chip ok">Default</span>}
                    {!p.active && <span className="chip no">Archived</span>}
                    {p.subscribers != null && <span className="chip plain">{p.subscribers} active</span>}
                  </div>
                </div>

                {p.description && <p className="muted" style={{ margin: 0 }}>{p.description}</p>}

                <div className="box">
                  {FEATURES.map(([k, label]) => (
                    <div key={k} className="adm-row-between" style={{ padding: "3px 0" }}>
                      <span>{label}</span>
                      <strong>{fmtLimit(p.limits?.[k])}</strong>
                    </div>
                  ))}
                </div>

                <div className="adm-inline-actions">
                  <button type="button" className="btn outline sm" onClick={() => openEdit(p)}>
                    Edit
                  </button>
                  {!p.is_default && p.active && (
                    <button
                      type="button"
                      className="btn outline sm"
                      onClick={() => {
                        setQuickModal({ kind: "default", plan: p });
                        setQuickReason("");
                        setQuickError("");
                      }}
                    >
                      Make default
                    </button>
                  )}
                  {!p.is_default && (
                    <button
                      type="button"
                      className="btn outline sm"
                      onClick={() => {
                        setQuickModal({ kind: p.active ? "archive" : "restore", plan: p });
                        setQuickReason("");
                        setQuickError("");
                      }}
                    >
                      {p.active ? "Archive" : "Restore"}
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      {billing && (
        <section className="card">
          <span className="label">Subscriptions overview</span>
          <h2>Billing summary</h2>

          <div className="kpis" style={{ marginTop: 14 }}>
            <div className="kpi">
              <div className="k-label">Active subscribers</div>
              <div className="k-val">{billing.total_subscribers}</div>
              <div className="k-sub">{billing.manual} granted by admin</div>
            </div>
            <div className="kpi">
              <div className="k-label">Default plan</div>
              <div className="k-val">{billing.default_plan?.name || "Free"}</div>
              <div className="k-sub">Without a subscription</div>
            </div>
            <div className="kpi">
              <div className="k-label">Ending in 7 days</div>
              <div className="k-val">{billing.ending_in_7_days?.length ?? 0}</div>
              <div className="k-sub">{billing.ended_last_30_days} ended in last 30d</div>
            </div>
            <div className="kpi">
              <div className="k-label">Gateway revenue</div>
              <div className="k-val">{billing.revenue ? "Connected" : "—"}</div>
              <div className="k-sub">{billing.revenue ? "Live billing" : "Connect gateway later"}</div>
            </div>
          </div>

          {billing.ending_in_7_days?.length > 0 && (
            <div className="box" style={{ marginTop: 16 }}>
              <span className="label">Ending in the next 7 days</span>
              <div className="tbl-wrap">
                <table className="tbl adm-click-rows">
                  <thead>
                    <tr>
                      <th>Student</th>
                      <th>Plan</th>
                      <th>Status</th>
                      <th>Ends</th>
                    </tr>
                  </thead>
                  <tbody>
                    {billing.ending_in_7_days.map((row, idx) => (
                      <tr key={`${row.user_id}-${idx}`} onClick={() => onOpenUser(row.user_id)}>
                        <td>{row.email || row.user_id}</td>
                        <td>{row.plan_name || row.plan_id}</td>
                        <td><span className="chip plain">{row.status}</span></td>
                        <td>{row.ends_at?.slice(0, 10)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </section>
      )}

      {editing && (
        <div className="adm-modal-backdrop" role="presentation" onClick={() => !saving && setEditing(null)}>
          <form className="card adm-modal wide" onClick={(e) => e.stopPropagation()} onSubmit={savePlan}>
            <h3>{editing === "new" ? "Create plan" : `Edit ${editing.name}`}</h3>

            {editing === "new" && (
              <div className="field">
                <label htmlFor="pl-id">Plan slug ID (lowercase, permanent)</label>
                <input
                  id="pl-id"
                  className="input"
                  required
                  pattern="^[a-z0-9][a-z0-9-]{1,29}$"
                  placeholder="e.g. plus"
                  value={planId}
                  onChange={(e) => setPlanId(e.target.value)}
                />
              </div>
            )}

            <div className="two">
              <div className="field">
                <label htmlFor="pl-name">Display name</label>
                <input id="pl-name" className="input" required value={name} onChange={(e) => setName(e.target.value)} />
              </div>
              <div className="field">
                <label htmlFor="pl-sort">Sort order</label>
                <input id="pl-sort" className="input" type="number" value={sortOrder} onChange={(e) => setSortOrder(e.target.value)} />
              </div>
            </div>

            <div className="field">
              <label htmlFor="pl-desc">Description</label>
              <input id="pl-desc" className="input" value={description} onChange={(e) => setDescription(e.target.value)} />
            </div>

            <div className="adm-three">
              <div className="field">
                <label htmlFor="pl-lkr">Price (LKR)</label>
                <input id="pl-lkr" className="input" type="number" min={0} placeholder="Free" value={priceLkr} onChange={(e) => setPriceLkr(e.target.value)} />
              </div>
              <div className="field">
                <label htmlFor="pl-usd">Price (USD)</label>
                <input id="pl-usd" className="input" type="number" min={0} step="0.01" placeholder="Free" value={priceUsd} onChange={(e) => setPriceUsd(e.target.value)} />
              </div>
              <div className="field">
                <label htmlFor="pl-int">Interval</label>
                <select id="pl-int" className="select" value={interval} onChange={(e) => setInterval(e.target.value as "" | "month" | "year")}>
                  <option value="">None (free)</option>
                  <option value="month">Monthly</option>
                  <option value="year">Yearly</option>
                </select>
              </div>
            </div>

            <div className="box">
              <span className="label">Feature limits (leave blank for unlimited)</span>
              {FEATURES.map(([k, label]) => (
                <div key={k} className="adm-limit-row">
                  <span>{label}</span>
                  <input
                    className="input"
                    type="number"
                    min={0}
                    placeholder="Day"
                    value={limits[k]?.day ?? ""}
                    onChange={(e) =>
                      setLimits((prev) => ({ ...prev, [k]: { ...prev[k], day: e.target.value } }))
                    }
                  />
                  <input
                    className="input"
                    type="number"
                    min={0}
                    placeholder="Month"
                    value={limits[k]?.month ?? ""}
                    onChange={(e) =>
                      setLimits((prev) => ({ ...prev, [k]: { ...prev[k], month: e.target.value } }))
                    }
                  />
                </div>
              ))}
            </div>

            <div className="field">
              <label htmlFor="pl-reason">Reason (audit log)</label>
              <input
                id="pl-reason"
                className="input"
                required
                minLength={3}
                placeholder="e.g. Launch Plus tier"
                value={reason}
                onChange={(e) => setReason(e.target.value)}
              />
            </div>

            {formError && <p className="warn-text">{formError}</p>}

            <div className="actions" style={{ justifyContent: "flex-end" }}>
              <button type="button" className="btn outline sm" disabled={saving} onClick={() => setEditing(null)}>
                Cancel
              </button>
              <button type="submit" className="btn sm" disabled={saving}>
                {saving ? "Saving…" : "Save plan"}
              </button>
            </div>
          </form>
        </div>
      )}

      {quickModal && (
        <div className="adm-modal-backdrop" role="presentation" onClick={() => !saving && setQuickModal(null)}>
          <form className="card adm-modal" onClick={(e) => e.stopPropagation()} onSubmit={submitQuick}>
            <h3>
              {quickModal.kind === "default" && `Make ${quickModal.plan.name} the default plan`}
              {quickModal.kind === "archive" && `Archive ${quickModal.plan.name}`}
              {quickModal.kind === "restore" && `Restore ${quickModal.plan.name}`}
            </h3>
            <div className="field">
              <label htmlFor="qk-reason">Reason (audit log)</label>
              <input
                id="qk-reason"
                className="input"
                required
                minLength={3}
                value={quickReason}
                onChange={(e) => setQuickReason(e.target.value)}
              />
            </div>
            {quickError && <p className="warn-text">{quickError}</p>}
            <div className="actions" style={{ justifyContent: "flex-end" }}>
              <button type="button" className="btn outline sm" disabled={saving} onClick={() => setQuickModal(null)}>
                Cancel
              </button>
              <button type="submit" className="btn sm" disabled={saving}>
                {saving ? "Saving…" : "Confirm"}
              </button>
            </div>
          </form>
        </div>
      )}
    </>
  );
}
