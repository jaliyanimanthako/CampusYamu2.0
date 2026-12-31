import { Fragment, useCallback, useEffect, useState, type FormEvent } from "react";
import type { SupabaseClient } from "@supabase/supabase-js";
import {
  adminApi,
  type AdminBillingSummary,
  type AdminPlan,
  type AdminPlanLimit,
} from "../../api/adminClient";
import { Dialog, FEATURES, Field, Loading, REASON_SHORT, Reason, Table, Who, c, fmtDate } from "./parts.tsx";

interface AdminPlansTabProps {
  sb: SupabaseClient | null;
  onOpenUser: (userId: string) => void;
  onAuthFailure: (message: string) => void;
  onToast: (message: string) => void;
}

function fmtLimit(lim?: AdminPlanLimit): string {
  if (!lim) return "—";
  const parts = [lim.day != null && `${lim.day} a day`, lim.month != null && `${lim.month} a month`].filter(Boolean);
  return parts.join(", ") || "No limit";
}

function fmtPrice(p: AdminPlan): string {
  const amounts = [p.price_lkr != null && `Rs. ${p.price_lkr}`, p.price_usd != null && `$${Number(p.price_usd).toFixed(2)}`].filter(Boolean);
  if (amounts.length) return amounts.join(" / ") + (p.billing_interval ? ` a ${p.billing_interval}` : "");
  return p.is_default ? "Free" : "Price not set";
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
      setFormError(REASON_SHORT);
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
      setQuickError(REASON_SHORT);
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

  const soon = billing?.ending_in_7_days ?? [];
  const openQuick = (kind: "default" | "archive" | "restore", plan: AdminPlan) => {
    setQuickModal({ kind, plan });
    setQuickReason("");
    setQuickError("");
  };
  const quickTitle = { default: "Make", archive: "Archive", restore: "Restore" };

  return (
    <>
      <div className={c("head")}>
        <h1>Plans</h1>
        <button type="button" className={c("btn push")} onClick={openCreate}>New plan</button>
      </div>

      {error && <p className={c("err")} role="alert" style={{ marginBottom: 16 }}>{error}</p>}
      {loading && plans.length === 0 && <Loading>Loading plans…</Loading>}

      {billing && (
        <section className={c("box figs")}>
          <div>
            <span>On a paid plan</span>
            <b className={c("num")}>{billing.total_subscribers}</b>
            <span>{billing.manual} given by an admin</span>
          </div>
          <div>
            <span>Default plan</span>
            <b>{billing.default_plan?.name || "Free"}</b>
            <span>For everyone else</span>
          </div>
          <div>
            <span>Ending in 7 days</span>
            <b className={c("num")}>{soon.length}</b>
            <span>{billing.ended_last_30_days} ended in the last 30 days</span>
          </div>
          <div>
            <span>Online payments</span>
            <b>{billing.revenue ? "On" : "Not yet"}</b>
            <span>{billing.revenue ? "Payment service connected" : "No payment service"}</span>
          </div>
        </section>
      )}

      <div className={c("g2")} style={{ marginTop: 16 }}>
        {plans.map((p) => (
          <section key={p.id} className={c("box plan")}>
            <div className={c("bh")} style={{ margin: 0 }}>
              <h2>{p.name}</h2>
              {p.is_default && <span className={c("tag")}>Default</span>}
              {!p.active && <span className={c("tag out")}>Archived</span>}
              {p.subscribers != null && !p.is_default && <span className={c("muted sm push")}>{p.subscribers} on it now</span>}
            </div>
            <p className={c("muted sm")}>{p.description || <code>{p.id}</code>}</p>
            <p className={c("price")}>{fmtPrice(p)}</p>
            <dl>
              {FEATURES.map(([k, label]) => (
                <Fragment key={k}>
                  <dt>{label}</dt>
                  <dd>{fmtLimit(p.limits?.[k])}</dd>
                </Fragment>
              ))}
            </dl>
            <div className={c("act")}>
              <button type="button" className={c("btn line")} onClick={() => openEdit(p)}>Edit</button>
              {!p.is_default && p.active && (
                <button type="button" className={c("btn line")} onClick={() => openQuick("default", p)}>Make default</button>
              )}
              {!p.is_default && (
                <button type="button" className={c("btn line")} onClick={() => openQuick(p.active ? "archive" : "restore", p)}>
                  {p.active ? "Archive" : "Restore"}
                </button>
              )}
            </div>
          </section>
        ))}
      </div>

      {billing && (
        <section className={c("box")}>
          <div className={c("bh")}><h2>Ending soon</h2></div>
          {soon.length === 0 ? (
            <p className={c("muted")}>No plan ends in the next 7 days.</p>
          ) : (
            <Table heads={[["Student"], ["Plan"], ["Status", "hp"], ["Ends"]]}>
              {soon.map((row, idx) => (
                <tr key={`${row.user_id}-${idx}`} data-go="" onClick={() => onOpenUser(row.user_id)}>
                  <td><Who person={{ id: row.user_id, email: row.email }} onOpen={() => onOpenUser(row.user_id)} /></td>
                  <td>{row.plan_name || row.plan_id}</td>
                  <td className={c("hp")}>{row.status}</td>
                  <td>{fmtDate(row.ends_at)}</td>
                </tr>
              ))}
            </Table>
          )}
        </section>
      )}

      {editing && (
        <Dialog
          title={editing === "new" ? "New plan" : `Edit ${editing.name}`}
          ok="Save plan"
          busy={saving}
          error={formError}
          onClose={() => setEditing(null)}
          onSubmit={(e) => void savePlan(e)}
        >
          {editing === "new" && (
            <Field id="pl-id" label="Short id (small letters, can't be changed later)">
              <input id="pl-id" className={c("input")} required pattern="[a-z0-9][a-z0-9\-]{1,29}" title="Small letters, numbers and dashes, 2 to 30" placeholder="e.g. plus" value={planId} onChange={(e) => setPlanId(e.target.value)} />
            </Field>
          )}
          <Field id="pl-name" label="Name" size="h">
            <input id="pl-name" className={c("input")} required value={name} onChange={(e) => setName(e.target.value)} />
          </Field>
          <Field id="pl-sort" label="Place in the list" size="h">
            <input id="pl-sort" className={c("input")} type="number" value={sortOrder} onChange={(e) => setSortOrder(e.target.value)} />
          </Field>
          <Field id="pl-desc" label="Short description">
            <input id="pl-desc" className={c("input")} value={description} onChange={(e) => setDescription(e.target.value)} />
          </Field>
          <Field id="pl-lkr" label="Price (Rs.)" size="t">
            <input id="pl-lkr" className={c("input")} type="number" min={0} step="any" placeholder="Not set" value={priceLkr} onChange={(e) => setPriceLkr(e.target.value)} />
          </Field>
          <Field id="pl-usd" label="Price (USD)" size="t">
            <input id="pl-usd" className={c("input")} type="number" min={0} step="0.01" placeholder="Not set" value={priceUsd} onChange={(e) => setPriceUsd(e.target.value)} />
          </Field>
          <Field id="pl-int" label="Paid every" size="t">
            <select id="pl-int" className={c("input")} value={interval} onChange={(e) => setInterval(e.target.value as "" | "month" | "year")}>
              <option value="">None</option>
              <option value="month">Month</option>
              <option value="year">Year</option>
            </select>
          </Field>
          <div className={c("lims")}>
            <b>Limits</b>
            <b>A day</b>
            <b>A month</b>
            {FEATURES.map(([k, label]) => (
              <Fragment key={k}>
                <span>{label}</span>
                {(["day", "month"] as const).map((per) => (
                  <input
                    key={per}
                    className={c("input")}
                    type="number"
                    min={0}
                    placeholder="No limit"
                    aria-label={`${label} a ${per}`}
                    value={limits[k]?.[per] ?? ""}
                    onChange={(e) => {
                      const value = e.target.value;
                      setLimits((prev) => ({ ...prev, [k]: { ...prev[k], [per]: value } }));
                    }}
                  />
                ))}
              </Fragment>
            ))}
          </div>
          <Reason value={reason} onChange={setReason} />
        </Dialog>
      )}

      {quickModal && (
        <Dialog
          title={`${quickTitle[quickModal.kind]} ${quickModal.plan.name}${quickModal.kind === "default" ? " the default plan" : ""}?`}
          text={quickModal.kind === "default" ? "Everyone without a plan moves to it." : undefined}
          busy={saving}
          error={quickError}
          onClose={() => setQuickModal(null)}
          onSubmit={(e) => void submitQuick(e)}
        >
          <Reason value={quickReason} onChange={setQuickReason} />
        </Dialog>
      )}
    </>
  );
}
