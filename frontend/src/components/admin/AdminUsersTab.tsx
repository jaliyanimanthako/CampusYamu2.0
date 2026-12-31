import { useCallback, useEffect, useState, type ChangeEvent, type FormEvent } from "react";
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
import {
  Action,
  Check,
  Dialog,
  Empty,
  Face,
  FEATURE_NAMES,
  FEATURES,
  Field,
  Loading,
  REASON_SHORT,
  Reason,
  Status,
  Table,
  Tabs,
  Who,
  c,
  fmtDate,
  fmtDateTime,
} from "./parts.tsx";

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

const TITLES: Record<ModalAction["kind"], (m: ModalAction) => string> = {
  role: (m) => (m.kind === "role" && m.role === "admin" ? "Make this user an admin?" : "Remove admin?"),
  suspend: () => "Suspend this user?",
  reactivate: () => "Reactivate this user?",
  sign_out: () => "Sign out everywhere?",
  reset_usage: (m) => `Reset ${(m.kind === "reset_usage" && (FEATURE_NAMES[m.action] || m.action)) || ""} for today?`,
  grant_quota: () => "Give extra use",
  revoke_quota: () => "Take back extra use?",
  grant_sub: () => "Give a plan",
  extend_sub: () => "Extend the plan",
  cancel_sub: () => "Cancel the plan?",
  notify: () => "Send a notification",
};
const OK: Partial<Record<ModalAction["kind"], string>> = {
  suspend: "Suspend",
  sign_out: "Sign out",
  reset_usage: "Reset",
  revoke_quota: "Take back",
  cancel_sub: "Cancel plan",
  notify: "Send",
};

const SUB_LIVE = ["active", "trialing", "past_due"];

export function AdminUsersTab({
  sb,
  selectedUserId,
  onSelectUser,
  onAuthFailure,
  onToast,
}: AdminUsersTabProps) {
  const [tab, setTab] = useState<"all" | "shared">("all");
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
      setModalError(REASON_SHORT);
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
    const suspended = detail?.status === "suspended";
    return (
      <>
        <p style={{ marginBottom: 16 }}>
          <button type="button" className={c("asA sm")} onClick={() => onSelectUser(null)}>← All users</button>
        </p>
        {detailLoading && !detail ? (
          <Loading>Loading user…</Loading>
        ) : detailError ? (
          <p className={c("err")} role="alert">{detailError}</p>
        ) : detail ? (
          <>
            <div className={c("head")}>
              <Face person={detail} size={68} photo />
              <div style={{ minWidth: 0 }}>
                <h1 className={c("wrapx")}>{detail.name || detail.email || detail.id}</h1>
                <span className={c("muted wrapx")}>{detail.email || detail.id}</span>
              </div>
              <span className={c("row push")}>
                {detail.role === "admin" && <span className={c("tag")}>Admin</span>}
                <Status tone={suspended ? "bad" : ""}>{suspended ? "Suspended" : "Active"}</Status>
              </span>
            </div>

            {suspended && (
              <div className={c("alert")}>
                Suspended{detail.status_reason ? `: ${detail.status_reason}` : ""}
                {detail.suspended_until ? ` (until ${fmtDateTime(detail.suspended_until)})` : " (until reactivated)"}
              </div>
            )}

            <div className={c("act")} style={{ marginBottom: 20 }}>
              <button type="button" className={c("btn")} onClick={() => openModal({ kind: "grant_sub" })}>Give plan</button>
              <button
                type="button"
                className={c("btn line")}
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
              <button type="button" className={c("btn line")} onClick={() => openModal({ kind: "grant_quota" })}>Give extra use</button>
              <button type="button" className={c("btn line")} onClick={() => openModal({ kind: "sign_out" })}>Sign out everywhere</button>
              <button
                type="button"
                className={c("btn line")}
                onClick={() => openModal({ kind: "role", role: detail.role === "student" ? "admin" : "student" })}
              >
                {detail.role === "student" ? "Make admin" : "Remove admin"}
              </button>
              <button
                type="button"
                className={c("btn line")}
                onClick={() => openModal({ kind: suspended ? "reactivate" : "suspend" })}
              >
                {suspended ? "Reactivate" : "Suspend"}
              </button>
              <button type="button" className={c("asA sm push")} onClick={() => void loadDetail(detail.id)}>Refresh</button>
            </div>

            <div className={c("g2")}>
              <section className={c("box")}>
                <div className={c("bh")}><h2>Used today</h2></div>
                {Object.entries(detail.usage?.today ?? {}).map(([act, u]) => (
                  <div key={act} className={c("sw")}>
                    <div>
                      <div className={c("row")}>
                        <b>{FEATURE_NAMES[act] || act}</b>
                        <span className={c("muted sm push num")}>
                          {u.used} {u.limit ? `of ${u.limit}` : "used, no limit"}
                          {u.bonus ? ` (+${u.bonus} extra)` : ""}
                          {u.month_limit ? ` · month ${u.month_used ?? 0} of ${u.month_limit}` : ""}
                        </span>
                      </div>
                      <div className={c("meter")}>
                        <i style={{ width: `${u.limit > 0 ? Math.min(100, (u.used / u.limit) * 100) : 0}%` }} />
                      </div>
                    </div>
                    <button
                      type="button"
                      className={c("btn line small")}
                      aria-label={`Reset ${FEATURE_NAMES[act] || act}`}
                      disabled={!u.used}
                      onClick={() => openModal({ kind: "reset_usage", action: act })}
                    >
                      Reset
                    </button>
                  </div>
                ))}
              </section>

              <section className={c("box")}>
                <div className={c("bh")}><h2>About</h2></div>
                <dl className={c("kv")}>
                  <dt>Joined</dt>
                  <dd>{fmtDateTime(detail.created_at)}</dd>
                  <dt>Signs in with</dt>
                  <dd>{detail.providers.join(", ") || "—"}</dd>
                  <dt>Last sign-in</dt>
                  <dd>{fmtDateTime(detail.last_sign_in_at)}</dd>
                  <dt>Last active</dt>
                  <dd>{fmtDate(detail.last_active)}</dd>
                  <dt>Course chats</dt>
                  <dd>
                    {detail.chats?.count ?? 0}
                    {detail.chats?.last_at ? ` (last ${fmtDate(detail.chats.last_at)})` : ""}
                  </dd>
                  <dt>Saved search</dt>
                  <dd>
                    {detail.saved_search
                      ? `${String(detail.saved_search.stream || "—")}, Z-score ${String(detail.saved_search.z_score ?? "—")}`
                      : "None"}
                  </dd>
                </dl>
              </section>

              <section className={c("box")}>
                <div className={c("bh")}>
                  <h2>Plan</h2>
                  <span className={c("tag push")}>Now: {detail.plan?.name || "Free"}</span>
                </div>
                {detail.subscriptions.length === 0 ? (
                  <p className={c("muted")}>On the default plan.</p>
                ) : (
                  <ul className={c("plain")}>
                    {detail.subscriptions.map((sub) => {
                      const isLive = SUB_LIVE.includes(sub.status);
                      return (
                        <li key={sub.id}>
                          <span>
                            <b>{sub.plan_name || sub.plan_id}</b>{" "}
                            <Status tone={isLive ? "" : "off"}>{sub.status.replace(/_/g, " ")}</Status>
                            <br />
                            <span className={c("muted sm")}>
                              {isLive ? "Ends" : "Ended"} {fmtDate(sub.ends_at)}
                              {sub.reason ? ` · ${sub.reason}` : ""}
                            </span>
                          </span>
                          {isLive && (
                            <span className={c("row push")}>
                              <button type="button" className={c("btn line small")} onClick={() => openModal({ kind: "extend_sub", subId: sub.id })}>
                                Extend
                              </button>
                              <button type="button" className={c("btn line small")} onClick={() => openModal({ kind: "cancel_sub", subId: sub.id })}>
                                Cancel plan
                              </button>
                            </span>
                          )}
                        </li>
                      );
                    })}
                  </ul>
                )}
              </section>

              <section className={c("box")}>
                <div className={c("bh")}><h2>Extra use given</h2></div>
                {detail.quota_grants.length === 0 ? (
                  <p className={c("muted")}>None.</p>
                ) : (
                  <ul className={c("plain")}>
                    {detail.quota_grants.map((g) => (
                      <li key={g.id}>
                        <span>
                          <b>+{g.extra} a day, {FEATURE_NAMES[g.action] || g.action}</b>
                          <br />
                          <span className={c("muted sm")}>
                            {g.revoked_at ? "Taken back" : `Until ${fmtDate(g.ends_at)}`}
                            {g.reason ? ` · ${g.reason}` : ""}
                          </span>
                        </span>
                        {!g.revoked_at && (
                          <button type="button" className={c("btn line small push")} onClick={() => openModal({ kind: "revoke_quota", grantId: g.id })}>
                            Take back
                          </button>
                        )}
                      </li>
                    ))}
                  </ul>
                )}
              </section>
            </div>

            <section className={c("box")}>
              <div className={c("bh")}><h2>What admins did here</h2></div>
              {detail.audit.length === 0 ? (
                <p className={c("muted")}>Nothing yet.</p>
              ) : (
                <Table heads={[["When"], ["What"], ["Admin", "hp"], ["Reason"]]}>
                  {detail.audit.map((a, idx) => (
                    <tr key={`${a.at}-${idx}`}>
                      <td>{fmtDateTime(a.at)}</td>
                      <td><Action name={a.action} /></td>
                      <td className={c("hp wrapx")}>{a.email || a.admin}</td>
                      <td className={c("muted wrapx")}>{a.reason || "—"}</td>
                    </tr>
                  ))}
                </Table>
              )}
            </section>
          </>
        ) : null}

        {modal && (
          <Dialog
            title={TITLES[modal.kind](modal)}
            text={
              modal.kind === "sign_out"
                ? "They must sign in again on every device."
                : modal.kind === "role" && modal.role === "admin"
                  ? "They will be able to open this panel."
                  : undefined
            }
            ok={OK[modal.kind]}
            busy={submitting}
            error={modalError}
            onClose={() => setModal(null)}
            onSubmit={(e) => void handleActionSubmit(e)}
          >
            {modal.kind === "suspend" && (
              <Field id="susp-days" label="Days (empty means until you reactivate)">
                <input id="susp-days" className={c("input")} type="number" min={1} max={3650} placeholder="e.g. 7" value={suspendDays} onChange={(e) => setSuspendDays(e.target.value)} />
              </Field>
            )}

            {modal.kind === "grant_quota" && (
              <>
                <Field id="q-action" label="Feature">
                  <select id="q-action" className={c("input")} value={quotaAction} onChange={(e) => setQuotaAction(e.target.value)}>
                    {FEATURES.map(([id, name]) => <option key={id} value={id}>{name}</option>)}
                  </select>
                </Field>
                <Field id="q-extra" label="Extra each day" size="h">
                  <input id="q-extra" className={c("input")} type="number" required min={1} max={1000} value={quotaExtra} onChange={(e) => setQuotaExtra(e.target.value)} />
                </Field>
                <Field id="q-days" label="For how many days (up to 90)" size="h">
                  <input id="q-days" className={c("input")} type="number" required min={1} max={90} value={quotaDays} onChange={(e) => setQuotaDays(e.target.value)} />
                </Field>
              </>
            )}

            {modal.kind === "grant_sub" && (
              <>
                <Field id="sub-plan" label="Plan">
                  <select id="sub-plan" className={c("input")} value={subPlanId} onChange={(e) => setSubPlanId(e.target.value)}>
                    {plans.filter((p) => p.active).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
                  </select>
                </Field>
                <Field id="sub-days" label="For how many days" size="h">
                  <input id="sub-days" className={c("input")} type="number" required min={1} max={3650} value={subDays} onChange={(e) => setSubDays(e.target.value)} />
                </Field>
                <Check className="field h ck" checked={subTrial} onChange={setSubTrial}>Mark as a trial</Check>
              </>
            )}

            {modal.kind === "extend_sub" && (
              <Field id="ext-days" label="Extra days">
                <input id="ext-days" className={c("input")} type="number" required min={1} max={3650} value={extendDays} onChange={(e) => setExtendDays(e.target.value)} />
              </Field>
            )}

            {modal.kind === "notify" && (
              <>
                <Field id="notif-level" label="Type">
                  <select id="notif-level" className={c("input")} value={notifLevel} onChange={(e) => setNotifLevel(e.target.value === "warning" ? "warning" : "info")}>
                    <option value="info">Info</option>
                    <option value="warning">Warning</option>
                  </select>
                </Field>
                <Field id="notif-title-en" label="Title in English">
                  <input id="notif-title-en" className={c("input")} required maxLength={120} value={notifTitleEn} onChange={(e) => setNotifTitleEn(e.target.value)} />
                </Field>
                <Field id="notif-body-en" label="Message in English">
                  <textarea id="notif-body-en" className={c("input")} required maxLength={1000} rows={3} value={notifBodyEn} onChange={(e) => setNotifBodyEn(e.target.value)} />
                </Field>
                <Field id="notif-title-si" label="Title in Sinhala (optional)" size="h">
                  <input id="notif-title-si" className={c("input")} maxLength={120} value={notifTitleSi} onChange={(e) => setNotifTitleSi(e.target.value)} />
                </Field>
                <Field id="notif-title-ta" label="Title in Tamil (optional)" size="h">
                  <input id="notif-title-ta" className={c("input")} maxLength={120} value={notifTitleTa} onChange={(e) => setNotifTitleTa(e.target.value)} />
                </Field>
                <Field id="notif-body-si" label="Message in Sinhala (optional)" size="h">
                  <textarea id="notif-body-si" className={c("input")} maxLength={1000} rows={2} value={notifBodySi} onChange={(e) => setNotifBodySi(e.target.value)} />
                </Field>
                <Field id="notif-body-ta" label="Message in Tamil (optional)" size="h">
                  <textarea id="notif-body-ta" className={c("input")} maxLength={1000} rows={2} value={notifBodyTa} onChange={(e) => setNotifBodyTa(e.target.value)} />
                </Field>
              </>
            )}

            <Reason value={reason} onChange={setReason} />
          </Dialog>
        )}
      </>
    );
  }

  const totalPages = list ? Math.max(1, Math.ceil(list.total / list.per_page)) : 1;
  const pick = (set: (v: string) => void) => (e: ChangeEvent<HTMLSelectElement>) => {
    set(e.target.value);
    setPage(1);
  };

  return (
    <>
      <div className={c("head")}>
        <h1>Users</h1>
        {tab === "all" && list && <span className={c("tag")}>{list.total}</span>}
      </div>
      <Tabs label="Users" value={tab} onChange={setTab} items={[["all", "All users"], ["shared", "Shared accounts"]]} />

      {tab === "shared" ? (
        <AdminSharingCard sb={sb} onSelectUser={onSelectUser} onAuthFailure={onAuthFailure} />
      ) : (
        <section className={c("box")}>
          <form
            className={c("fil")}
            onSubmit={(e) => {
              e.preventDefault();
              setPage(1);
              setQ(searchInput.trim());
            }}
          >
            <input
              className={c("input")}
              type="search"
              aria-label="Search users"
              placeholder="Search by email or name, then press Enter"
              value={searchInput}
              onChange={(e) => {
                setSearchInput(e.target.value);
                if (!e.target.value) {                     // cleared: everybody again
                  setPage(1);
                  setQ("");
                }
              }}
            />
            <select className={c("input")} aria-label="Role" value={roleFilter} onChange={pick(setRoleFilter)}>
              <option value="">All roles</option>
              <option value="student">Students</option>
              <option value="admin">Admins</option>
            </select>
            <select className={c("input")} aria-label="Status" value={statusFilter} onChange={pick(setStatusFilter)}>
              <option value="">Any status</option>
              <option value="active">Active</option>
              <option value="suspended">Suspended</option>
            </select>
            <select className={c("input")} aria-label="Plan" value={planFilter} onChange={pick(setPlanFilter)}>
              <option value="">All plans</option>
              {plans.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
            </select>
            <button type="submit" className={c("btn line small")}>Search</button>
          </form>

          {error ? (
            <p className={c("err")} role="alert">{error}</p>
          ) : loading && !list ? (
            <Loading>Loading users…</Loading>
          ) : !list || list.users.length === 0 ? (
            <Empty whale>Nobody matches. Try another word or filter.</Empty>
          ) : (
            <>
              <Table heads={[["User"], ["Plan", "hp"], ["Status"], ["Last active", "hp"], ["Joined", "hp"]]}>
                {list.users.map((u: AdminUserSummary) => (
                  <tr key={u.id} data-go="" onClick={() => onSelectUser(u.id)}>
                    <td><Who person={u} onOpen={() => onSelectUser(u.id)} /></td>
                    <td className={c("hp")}>{u.role === "admin" ? "Admin" : plans.find((p) => p.id === u.plan)?.name || u.plan || "Free"}</td>
                    <td>
                      <Status tone={u.status === "suspended" ? "bad" : ""}>{u.status === "suspended" ? "Suspended" : "Active"}</Status>
                    </td>
                    <td className={c("hp")}>{fmtDate(u.last_active)}</td>
                    <td className={c("hp")}>{fmtDate(u.created_at)}</td>
                  </tr>
                ))}
              </Table>
              {totalPages > 1 && (
                <div className={c("pager")}>
                  <span className={c("muted sm")}>Page {list.page} of {totalPages}</span>
                  <button type="button" className={c("btn line small push")} disabled={page <= 1} onClick={() => setPage((p) => Math.max(1, p - 1))}>
                    Previous
                  </button>
                  <button type="button" className={c("btn line small")} disabled={page >= totalPages} onClick={() => setPage((p) => p + 1)}>
                    Next
                  </button>
                </div>
              )}
            </>
          )}
        </section>
      )}
    </>
  );
}
