import { useCallback, useEffect, useState, type FormEvent } from "react";
import type { SupabaseClient } from "@supabase/supabase-js";
import {
  adminApi,
  buildQuery,
  type AdminPlan,
  type AdminUserActionResult,
  type AdminUserDetail,
  type AdminUserList,
  type AdminUserSummary,
} from "../../api/adminClient";
import { AdminSharingCard } from "./AdminSharingCard";

interface AdminUsersTabProps {
  sb: SupabaseClient | null;
  selectedUserId: string | null;
  onSelectUser: (id: string | null) => void;
  onAuthFailure: (message: string) => void;
  onToast: (message: string) => void;
}

type ModalAction =
  | { kind: "role"; role: "admin" | "student" }
  | { kind: "suspend" }
  | { kind: "reactivate" }
  | { kind: "sign_out" }
  | { kind: "reset_usage"; action: string }
  | { kind: "grant_quota" }
  | { kind: "revoke_quota"; grantId: string }
  | { kind: "grant_sub" }
  | { kind: "extend_sub"; subId: string }
  | { kind: "cancel_sub"; subId: string }
  | { kind: "notify" };

const ACTION_LABELS: Record<string, string> = {
  chat: "Course chat",
  ai_recommendations: "AI recommendations",
  research: "Career research",
};

function fmtDate(iso?: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso.slice(0, 10);
  return d.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
}

function fmtDateTime(iso?: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

export function AdminUsersTab({
  sb,
  selectedUserId,
  onSelectUser,
  onAuthFailure,
  onToast,
}: AdminUsersTabProps) {
  const [q, setQ] = useState("");
  const [searchInput, setSearchInput] = useState("");
  const [roleFilter, setRoleFilter] = useState<string>("");
  const [statusFilter, setStatusFilter] = useState<string>("");
  const [planFilter, setPlanFilter] = useState<string>("");
  const [page, setPage] = useState(1);

  const [list, setList] = useState<AdminUserList | null>(null);
  const [plans, setPlans] = useState<AdminPlan[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [detail, setDetail] = useState<AdminUserDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState<string | null>(null);

  const [modal, setModal] = useState<ModalAction | null>(null);
  const [reason, setReason] = useState("");
  const [suspendDays, setSuspendDays] = useState("");
  const [quotaAction, setQuotaAction] = useState("chat");
  const [quotaExtra, setQuotaExtra] = useState("20");
  const [quotaDays, setQuotaDays] = useState("7");
  const [subPlanId, setSubPlanId] = useState("");
  const [subDays, setSubDays] = useState("30");
  const [subTrial, setSubTrial] = useState(false);
  const [extendDays, setExtendDays] = useState("30");
  const [notifTitleEn, setNotifTitleEn] = useState("");
  const [notifBodyEn, setNotifBodyEn] = useState("");
  const [notifTitleSi, setNotifTitleSi] = useState("");
  const [notifBodySi, setNotifBodySi] = useState("");
  const [notifTitleTa, setNotifTitleTa] = useState("");
  const [notifBodyTa, setNotifBodyTa] = useState("");
  const [notifLevel, setNotifLevel] = useState<"info" | "warning">("info");
  const [submitting, setSubmitting] = useState(false);
  const [modalError, setModalError] = useState("");

  const loadList = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const qs = buildQuery({
        q: q || null,
        role: roleFilter || null,
        status: statusFilter || null,
        plan: planFilter || null,
        page,
        per_page: 25,
      });
      const [usersRes, plansRes] = await Promise.all([
        adminApi<AdminUserList>(`/users${qs}`, sb, undefined, onAuthFailure),
        adminApi<AdminPlan[]>("/plans", sb, undefined, onAuthFailure).catch(() => []),
      ]);
      setList(usersRes);
      setPlans(plansRes);
      if (plansRes.length > 0) {
        const nonDefault = plansRes.find((p) => p.active && !p.is_default) ?? plansRes[0];
        if (nonDefault) {
          setSubPlanId((cur) => cur || nonDefault.id);
        }
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load users.");
    } finally {
      setLoading(false);
    }
  }, [q, roleFilter, statusFilter, planFilter, page, sb, onAuthFailure]);

  const loadDetail = useCallback(
    async (id: string) => {
      setDetailLoading(true);
      setDetailError(null);
      try {
        const res = await adminApi<AdminUserDetail>(`/users/${encodeURIComponent(id)}`, sb, undefined, onAuthFailure);
        setDetail(res);
      } catch (err) {
        setDetailError(err instanceof Error ? err.message : "Could not load user details.");
      } finally {
        setDetailLoading(false);
      }
    },
    [sb, onAuthFailure],
  );

  useEffect(() => {
    void loadList();
  }, [loadList]);

  useEffect(() => {
    if (selectedUserId) {
      void loadDetail(selectedUserId);
    } else {
      setDetail(null);
    }
  }, [selectedUserId, loadDetail]);

  const openModal = (action: ModalAction) => {
    setModal(action);
    setReason("");
    setModalError("");
    setSuspendDays("");
    setQuotaAction("chat");
    setQuotaExtra("20");
    setQuotaDays("7");
    setSubDays("30");
    setSubTrial(false);
    setExtendDays("30");
  };

  const handleActionSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (!modal || !detail) return;
    if (reason.trim().length < 3) {
      setModalError("Please enter a reason (at least 3 characters).");
      return;
    }
    setSubmitting(true);
    setModalError("");
    try {
      const uid = encodeURIComponent(detail.id);
      let res: AdminUserActionResult;
      if (modal.kind === "role") {
        res = await adminApi<AdminUserActionResult>(
          `/users/${uid}/role`,
          sb,
          { role: modal.role, reason: reason.trim() },
          onAuthFailure,
        );
      } else if (modal.kind === "suspend") {
        const d = suspendDays.trim() ? Number(suspendDays.trim()) : null;
        res = await adminApi<AdminUserActionResult>(
          `/users/${uid}/suspend`,
          sb,
          { days: d, reason: reason.trim() },
          onAuthFailure,
        );
      } else if (modal.kind === "reactivate") {
        res = await adminApi<AdminUserActionResult>(
          `/users/${uid}/reactivate`,
          sb,
          { reason: reason.trim() },
          onAuthFailure,
        );
      } else if (modal.kind === "sign_out") {
        res = await adminApi<AdminUserActionResult>(
          `/users/${uid}/sign-out`,
          sb,
          { reason: reason.trim() },
          onAuthFailure,
        );
      } else if (modal.kind === "reset_usage") {
        res = await adminApi<AdminUserActionResult>(
          `/users/${uid}/usage/reset`,
          sb,
          { action: modal.action, reason: reason.trim() },
          onAuthFailure,
        );
      } else if (modal.kind === "grant_quota") {
        res = await adminApi<AdminUserActionResult>(
          `/users/${uid}/quota-grants`,
          sb,
          {
            action: quotaAction,
            extra: Number(quotaExtra),
            days: Number(quotaDays),
            reason: reason.trim(),
          },
          onAuthFailure,
        );
      } else if (modal.kind === "revoke_quota") {
        res = await adminApi<AdminUserActionResult>(
          `/users/${uid}/quota-grants/${encodeURIComponent(modal.grantId)}/revoke`,
          sb,
          { reason: reason.trim() },
          onAuthFailure,
        );
      } else if (modal.kind === "grant_sub") {
        res = await adminApi<AdminUserActionResult>(
          `/users/${uid}/subscriptions`,
          sb,
          {
            plan_id: subPlanId,
            days: Number(subDays),
            trial: subTrial,
            reason: reason.trim(),
          },
          onAuthFailure,
        );
      } else if (modal.kind === "extend_sub") {
        res = await adminApi<AdminUserActionResult>(
          `/users/${uid}/subscriptions/${encodeURIComponent(modal.subId)}/extend`,
          sb,
          { days: Number(extendDays), reason: reason.trim() },
          onAuthFailure,
        );
      } else if (modal.kind === "notify") {
        res = await adminApi<AdminUserActionResult>(
          `/users/${uid}/notifications`,
          sb,
          {
            title_en: notifTitleEn.trim(),
            body_en: notifBodyEn.trim(),
            ...(notifTitleSi.trim() ? { title_si: notifTitleSi.trim() } : {}),
            ...(notifBodySi.trim() ? { body_si: notifBodySi.trim() } : {}),
            ...(notifTitleTa.trim() ? { title_ta: notifTitleTa.trim() } : {}),
            ...(notifBodyTa.trim() ? { body_ta: notifBodyTa.trim() } : {}),
            level: notifLevel,
            reason: reason.trim(),
          },
          onAuthFailure,
        );
      } else {
        res = await adminApi<AdminUserActionResult>(
          `/users/${uid}/subscriptions/${encodeURIComponent(modal.subId)}/cancel`,
          sb,
          { reason: reason.trim() },
          onAuthFailure,
        );
      }
      onToast(res.notes?.[0] || "Action completed.");
      setModal(null);
      await Promise.all([loadDetail(detail.id), loadList()]);
    } catch (err) {
      setModalError(err instanceof Error ? err.message : "Action failed.");
    } finally {
      setSubmitting(false);
    }
  };

  if (selectedUserId) {
    return (
      <>
        <section className="card">
          <div className="adm-row-between">
            <button type="button" className="btn outline sm" onClick={() => onSelectUser(null)}>
              ← Back to users
            </button>
            {detail && (
              <button type="button" className="btn outline sm" onClick={() => void loadDetail(detail.id)}>
                Refresh
              </button>
            )}
          </div>

          {detailLoading && !detail ? (
            <div className="empty">Loading user…</div>
          ) : detailError ? (
            <p className="warn-text" style={{ marginTop: 14 }}>{detailError}</p>
          ) : detail ? (
            <div className="adm-user-detail">
              <div className="adm-user-head">
                <div className="adm-user-id">
                  {detail.avatar_url ? (
                    <img className="adm-avatar-img" src={detail.avatar_url} alt="" />
                  ) : (
                    <div className="adm-avatar-fallback">{(detail.name || detail.email || "?")[0].toUpperCase()}</div>
                  )}
                  <div>
                    <span className="label">User account</span>
                    <h2>{detail.name || detail.email || detail.id}</h2>
                    <p className="muted" style={{ margin: "4px 0 0" }}>
                      {detail.email || detail.id} · Providers: {detail.providers.join(", ") || "—"}
                    </p>
                  </div>
                </div>
                <div className="adm-chips">
                  <span className={`chip ${detail.role === "admin" ? "ink" : "plain"}`}>{detail.role}</span>
                  <span className={`chip ${detail.status === "suspended" ? "no" : "ok"}`}>{detail.status}</span>
                  <span className="chip plain">Plan: {detail.plan?.name || "Free"}</span>
                </div>
              </div>

              {detail.status === "suspended" && detail.status_reason && (
                <div className="issue blocking" style={{ marginTop: 12 }}>
                  Suspended: {detail.status_reason}
                  {detail.suspended_until ? ` (until ${fmtDateTime(detail.suspended_until)})` : " (until reactivated)"}
                </div>
              )}

              <div className="actions" style={{ marginTop: 16 }}>
                {detail.role === "student" ? (
                  <button type="button" className="btn outline sm" onClick={() => openModal({ kind: "role", role: "admin" })}>
                    Make admin
                  </button>
                ) : (
                  <button type="button" className="btn outline sm" onClick={() => openModal({ kind: "role", role: "student" })}>
                    Remove admin
                  </button>
                )}
                {detail.status === "active" ? (
                  <button type="button" className="btn outline sm" onClick={() => openModal({ kind: "suspend" })}>
                    Suspend
                  </button>
                ) : (
                  <button type="button" className="btn good sm" onClick={() => openModal({ kind: "reactivate" })}>
                    Reactivate
                  </button>
                )}
                <button type="button" className="btn outline sm" onClick={() => openModal({ kind: "sign_out" })}>
                  Sign out everywhere
                </button>
                <button type="button" className="btn outline sm" onClick={() => openModal({ kind: "grant_quota" })}>
                  Give extra quota
                </button>
                <button
                  type="button"
                  className="btn outline sm"
                  onClick={() => {
                    setNotifTitleEn("");
                    setNotifBodyEn("");
                    setNotifTitleSi("");
                    setNotifBodySi("");
                    setNotifTitleTa("");
                    setNotifBodyTa("");
                    setNotifLevel("info");
                    openModal({ kind: "notify" });
                  }}
                >
                  Send notification
                </button>
                <button type="button" className="btn sm" onClick={() => openModal({ kind: "grant_sub" })}>
                  Give plan
                </button>
              </div>

              <div className="two" style={{ marginTop: 18 }}>
                <div className="box">
                  <span className="label">Today&apos;s usage</span>
                  <div className="adm-usage-list">
                    {Object.entries(detail.usage?.today ?? {}).map(([act, u]) => {
                      const pct = u.limit > 0 ? Math.min(100, (u.used / u.limit) * 100) : 0;
                      return (
                        <div key={act} className="adm-usage-row">
                          <div className="adm-row-between">
                            <strong>{ACTION_LABELS[act] || act}</strong>
                            <span className="muted">
                              {u.used} / {u.limit || "∞"}
                              {u.bonus ? ` (+${u.bonus} bonus)` : ""}
                              {u.month_limit ? ` · ${u.month_used ?? 0}/${u.month_limit} mo` : ""}
                            </span>
                          </div>
                          <div className="adm-bar-track">
                            <i style={{ width: `${pct}%` }} />
                          </div>
                          <button
                            type="button"
                            className="adm-link-btn"
                            onClick={() => openModal({ kind: "reset_usage", action: act })}
                          >
                            Reset today
                          </button>
                        </div>
                      );
                    })}
                  </div>
                </div>

                <div className="box">
                  <span className="label">Profile &amp; activity</span>
                  <dl className="adm-kv">
                    <dt>Created</dt>
                    <dd>{fmtDateTime(detail.created_at)}</dd>
                    <dt>Last sign-in</dt>
                    <dd>{fmtDateTime(detail.last_sign_in_at)}</dd>
                    <dt>Last active</dt>
                    <dd>{detail.last_active || "—"}</dd>
                    <dt>Chats</dt>
                    <dd>
                      {detail.chats?.count ?? 0}
                      {detail.chats?.last_at ? ` (last ${fmtDate(detail.chats.last_at)})` : ""}
                    </dd>
                    <dt>Saved search</dt>
                    <dd>
                      {detail.saved_search
                        ? `${String(detail.saved_search.stream || "—")} · Z ${String(detail.saved_search.z_score ?? "—")}`
                        : "None"}
                    </dd>
                  </dl>
                </div>
              </div>

              <div className="two" style={{ marginTop: 14 }}>
                <div className="box">
                  <span className="label">Subscriptions</span>
                  {detail.subscriptions.length === 0 ? (
                    <p className="muted" style={{ margin: 0 }}>On default plan ({detail.plan?.name || "Free"}).</p>
                  ) : (
                    <div className="adm-sub-list">
                      {detail.subscriptions.map((sub) => (
                        <div key={sub.id} className="adm-sub-item">
                          <div className="adm-row-between">
                            <strong>{sub.plan_name || sub.plan_id}</strong>
                            <span className="chip plain">{sub.status}</span>
                          </div>
                          <p className="muted" style={{ margin: "4px 0" }}>
                            Ends: {fmtDate(sub.ends_at)} {sub.reason ? `· ${sub.reason}` : ""}
                          </p>
                          {(sub.status === "active" || sub.status === "trialing" || sub.status === "past_due") && (
                            <div className="adm-inline-actions">
                              <button
                                type="button"
                                className="adm-link-btn"
                                onClick={() => openModal({ kind: "extend_sub", subId: sub.id })}
                              >
                                Extend
                              </button>
                              <button
                                type="button"
                                className="adm-link-btn danger"
                                onClick={() => openModal({ kind: "cancel_sub", subId: sub.id })}
                              >
                                Cancel
                              </button>
                            </div>
                          )}
                        </div>
                      ))}
                    </div>
                  )}
                </div>

                <div className="box">
                  <span className="label">Extra quota grants</span>
                  {detail.quota_grants.length === 0 ? (
                    <p className="muted" style={{ margin: 0 }}>No quota grants.</p>
                  ) : (
                    <div className="adm-sub-list">
                      {detail.quota_grants.map((g) => (
                        <div key={g.id} className="adm-sub-item">
                          <div className="adm-row-between">
                            <strong>
                              +{g.extra}/day {ACTION_LABELS[g.action] || g.action}
                            </strong>
                            <span className="chip plain">{g.revoked_at ? "revoked" : `until ${fmtDate(g.ends_at)}`}</span>
                          </div>
                          {g.reason && <p className="muted" style={{ margin: "4px 0" }}>{g.reason}</p>}
                          {!g.revoked_at && (
                            <button
                              type="button"
                              className="adm-link-btn danger"
                              onClick={() => openModal({ kind: "revoke_quota", grantId: g.id })}
                            >
                              Revoke
                            </button>
                          )}
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </div>

              <div className="box" style={{ marginTop: 14 }}>
                <span className="label">Admin audit history ({detail.audit.length})</span>
                {detail.audit.length === 0 ? (
                  <p className="muted" style={{ margin: 0 }}>No admin actions recorded for this user.</p>
                ) : (
                  <div className="tbl-wrap">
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
                        {detail.audit.map((a, idx) => (
                          <tr key={`${a.at}-${idx}`}>
                            <td>{fmtDateTime(a.at)}</td>
                            <td><code>{a.action}</code></td>
                            <td>{a.email || a.admin}</td>
                            <td>{a.reason || "—"}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            </div>
          ) : null}
        </section>

        {modal && (
          <div className="adm-modal-backdrop" role="presentation" onClick={() => !submitting && setModal(null)}>
            <form
              className="card adm-modal"
              onClick={(e) => e.stopPropagation()}
              onSubmit={handleActionSubmit}
            >
              <h3>
                {modal.kind === "role" && (modal.role === "admin" ? "Make admin" : "Remove admin")}
                {modal.kind === "suspend" && "Suspend user"}
                {modal.kind === "reactivate" && "Reactivate user"}
                {modal.kind === "sign_out" && "Sign out everywhere"}
                {modal.kind === "reset_usage" && `Reset today's ${ACTION_LABELS[modal.action] || modal.action}`}
                {modal.kind === "grant_quota" && "Give extra daily quota"}
                {modal.kind === "revoke_quota" && "Revoke quota grant"}
                {modal.kind === "grant_sub" && "Assign subscription plan"}
                {modal.kind === "extend_sub" && "Extend subscription"}
                {modal.kind === "cancel_sub" && "Cancel subscription"}
              </h3>

              {modal.kind === "suspend" && (
                <div className="field">
                  <label htmlFor="susp-days">Days (leave blank until reactivated)</label>
                  <input
                    id="susp-days"
                    className="input"
                    type="number"
                    min={1}
                    max={3650}
                    placeholder="e.g. 7"
                    value={suspendDays}
                    onChange={(e) => setSuspendDays(e.target.value)}
                  />
                </div>
              )}

              {modal.kind === "grant_quota" && (
                <>
                  <div className="field">
                    <label htmlFor="q-action">Feature</label>
                    <select id="q-action" className="select" value={quotaAction} onChange={(e) => setQuotaAction(e.target.value)}>
                      <option value="chat">Course chat</option>
                      <option value="ai_recommendations">AI recommendations</option>
                      <option value="research">Career research</option>
                    </select>
                  </div>
                  <div className="two">
                    <div className="field">
                      <label htmlFor="q-extra">Extra calls / day</label>
                      <input id="q-extra" className="input" type="number" min={1} max={1000} value={quotaExtra} onChange={(e) => setQuotaExtra(e.target.value)} />
                    </div>
                    <div className="field">
                      <label htmlFor="q-days">For days (max 90)</label>
                      <input id="q-days" className="input" type="number" min={1} max={90} value={quotaDays} onChange={(e) => setQuotaDays(e.target.value)} />
                    </div>
                  </div>
                </>
              )}

              {modal.kind === "grant_sub" && (
                <>
                  <div className="field">
                    <label htmlFor="sub-plan">Plan</label>
                    <select id="sub-plan" className="select" value={subPlanId} onChange={(e) => setSubPlanId(e.target.value)}>
                      {plans.filter((p) => p.active).map((p) => (
                        <option key={p.id} value={p.id}>
                          {p.name} ({p.id})
                        </option>
                      ))}
                    </select>
                  </div>
                  <div className="two">
                    <div className="field">
                      <label htmlFor="sub-days">Duration (days)</label>
                      <input id="sub-days" className="input" type="number" min={1} max={3650} value={subDays} onChange={(e) => setSubDays(e.target.value)} />
                    </div>
                    <label className="check" style={{ alignSelf: "end", paddingBottom: 12 }}>
                      <input type="checkbox" checked={subTrial} onChange={(e) => setSubTrial(e.target.checked)} />
                      Mark as trial
                    </label>
                  </div>
                </>
              )}

              {modal.kind === "extend_sub" && (
                <div className="field">
                  <label htmlFor="ext-days">Extra days</label>
                  <input id="ext-days" className="input" type="number" min={1} max={3650} value={extendDays} onChange={(e) => setExtendDays(e.target.value)} />
                </div>
              )}

              {modal.kind === "notify" && (
                <>
                  <div className="field">
                    <label htmlFor="notif-level">Level</label>
                    <select
                      id="notif-level"
                      className="input"
                      value={notifLevel}
                      onChange={(e) => setNotifLevel(e.target.value === "warning" ? "warning" : "info")}
                    >
                      <option value="info">Info</option>
                      <option value="warning">Warning</option>
                    </select>
                  </div>
                  <div className="field">
                    <label htmlFor="notif-title-en">Title (English, required)</label>
                    <input
                      id="notif-title-en"
                      className="input"
                      type="text"
                      required
                      maxLength={120}
                      value={notifTitleEn}
                      onChange={(e) => setNotifTitleEn(e.target.value)}
                    />
                  </div>
                  <div className="field">
                    <label htmlFor="notif-body-en">Message (English, required)</label>
                    <textarea
                      id="notif-body-en"
                      className="input"
                      required
                      maxLength={1000}
                      rows={3}
                      value={notifBodyEn}
                      onChange={(e) => setNotifBodyEn(e.target.value)}
                    />
                  </div>
                  <div className="two">
                    <div className="field">
                      <label htmlFor="notif-title-si">Title (Sinhala, optional)</label>
                      <input
                        id="notif-title-si"
                        className="input"
                        type="text"
                        maxLength={120}
                        value={notifTitleSi}
                        onChange={(e) => setNotifTitleSi(e.target.value)}
                      />
                    </div>
                    <div className="field">
                      <label htmlFor="notif-title-ta">Title (Tamil, optional)</label>
                      <input
                        id="notif-title-ta"
                        className="input"
                        type="text"
                        maxLength={120}
                        value={notifTitleTa}
                        onChange={(e) => setNotifTitleTa(e.target.value)}
                      />
                    </div>
                  </div>
                  <div className="two">
                    <div className="field">
                      <label htmlFor="notif-body-si">Message (Sinhala, optional)</label>
                      <textarea
                        id="notif-body-si"
                        className="input"
                        maxLength={1000}
                        rows={2}
                        value={notifBodySi}
                        onChange={(e) => setNotifBodySi(e.target.value)}
                      />
                    </div>
                    <div className="field">
                      <label htmlFor="notif-body-ta">Message (Tamil, optional)</label>
                      <textarea
                        id="notif-body-ta"
                        className="input"
                        maxLength={1000}
                        rows={2}
                        value={notifBodyTa}
                        onChange={(e) => setNotifBodyTa(e.target.value)}
                      />
                    </div>
                  </div>
                </>
              )}

              <div className="field">
                <label htmlFor="act-reason">Reason (recorded in audit log)</label>
                <input
                  id="act-reason"
                  className="input"
                  type="text"
                  required
                  minLength={3}
                  placeholder="e.g. Support ticket #12"
                  value={reason}
                  onChange={(e) => setReason(e.target.value)}
                />
              </div>

              {modalError && <p className="warn-text">{modalError}</p>}

              <div className="actions" style={{ justifyContent: "flex-end" }}>
                <button type="button" className="btn outline sm" disabled={submitting} onClick={() => setModal(null)}>
                  Cancel
                </button>
                <button type="submit" className="btn sm" disabled={submitting}>
                  {submitting ? "Saving…" : "Confirm"}
                </button>
              </div>
            </form>
          </div>
        )}
      </>
    );
  }

  const totalPages = list ? Math.max(1, Math.ceil(list.total / list.per_page)) : 1;

  return (
    <>
    <section className="card">
      <div className="adm-row-between">
        <div>
          <span className="label">User directory</span>
          <h2>Users {list ? `(${list.total})` : ""}</h2>
        </div>
        <button type="button" className="btn outline sm" onClick={() => void loadList()}>
          Refresh
        </button>
      </div>

      <form
        className="adm-filters"
        onSubmit={(e) => {
          e.preventDefault();
          setPage(1);
          setQ(searchInput.trim());
        }}
      >
        <input
          className="input"
          type="search"
          placeholder="Search email or name…"
          value={searchInput}
          onChange={(e) => setSearchInput(e.target.value)}
        />
        <select
          className="select"
          value={roleFilter}
          onChange={(e) => {
            setRoleFilter(e.target.value);
            setPage(1);
          }}
        >
          <option value="">All roles</option>
          <option value="student">Students</option>
          <option value="admin">Admins</option>
        </select>
        <select
          className="select"
          value={statusFilter}
          onChange={(e) => {
            setStatusFilter(e.target.value);
            setPage(1);
          }}
        >
          <option value="">All statuses</option>
          <option value="active">Active</option>
          <option value="suspended">Suspended</option>
        </select>
        <select
          className="select"
          value={planFilter}
          onChange={(e) => {
            setPlanFilter(e.target.value);
            setPage(1);
          }}
        >
          <option value="">All plans</option>
          {plans.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </select>
        <button type="submit" className="btn sm">
          Search
        </button>
      </form>

      {error ? (
        <p className="warn-text" style={{ marginTop: 14 }}>{error}</p>
      ) : loading && !list ? (
        <div className="empty">Loading users…</div>
      ) : !list || list.users.length === 0 ? (
        <div className="empty">No matching users found.</div>
      ) : (
        <>
          <div className="tbl-wrap">
            <table className="tbl adm-click-rows">
              <thead>
                <tr>
                  <th>User</th>
                  <th>Role</th>
                  <th>Status</th>
                  <th>Plan</th>
                  <th>Last active</th>
                  <th>Joined</th>
                </tr>
              </thead>
              <tbody>
                {list.users.map((u: AdminUserSummary) => (
                  <tr key={u.id} onClick={() => onSelectUser(u.id)}>
                    <td>
                      <div className="adm-user-cell">
                        <strong>{u.name || u.email || u.id}</strong>
                        {u.name && u.email && <span className="muted">{u.email}</span>}
                      </div>
                    </td>
                    <td>
                      <span className={`chip ${u.role === "admin" ? "ink" : "plain"}`}>{u.role}</span>
                    </td>
                    <td>
                      <span className={`chip ${u.status === "suspended" ? "no" : "ok"}`}>{u.status}</span>
                    </td>
                    <td>{u.plan || "free"}</td>
                    <td>{u.last_active || "—"}</td>
                    <td>{fmtDate(u.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="adm-pager">
            <span className="muted">
              Page {list.page} of {totalPages}
            </span>
            <div className="adm-inline-actions">
              <button
                type="button"
                className="btn outline sm"
                disabled={page <= 1}
                onClick={() => setPage((p) => Math.max(1, p - 1))}
              >
                Previous
              </button>
              <button
                type="button"
                className="btn outline sm"
                disabled={page >= totalPages}
                onClick={() => setPage((p) => p + 1)}
              >
                Next
              </button>
            </div>
          </div>
        </>
      )}
    </section>
    <AdminSharingCard sb={sb} onSelectUser={onSelectUser} onAuthFailure={onAuthFailure} />
    </>
  );
}
