import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import type { SupabaseClient } from "@supabase/supabase-js";
import {
  adminApi,
  type AdminAnnouncement,
  type AdminSetupStatus,
  type AdminSiteFeature,
  type AdminSiteOverview,
} from "../../api/adminClient";

interface AdminSiteTabProps {
  sb: SupabaseClient | null;
  onSiteChanged: (overview: AdminSiteOverview) => void;
  onAuthFailure: (message: string) => void;
  onToast: (message: string) => void;
}

const FEATURE_NAMES: Record<string, string> = {
  chat: "Course chat",
  ai_recommendations: "AI recommendations",
  research: "Career research",
};

type SwitchDialog =
  | { kind: "maintenance"; nextOn: boolean }
  | { kind: "signups"; nextPaused: boolean }
  | { kind: "languages" }
  | { kind: "feature"; feature: AdminSiteFeature; nextPaused: boolean };

export function AdminSiteTab({
  sb,
  onSiteChanged,
  onAuthFailure,
  onToast,
}: AdminSiteTabProps) {
  const [site, setSite] = useState<AdminSiteOverview | null>(null);
  const [setup, setSetup] = useState<AdminSetupStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [switchDlg, setSwitchDlg] = useState<SwitchDialog | null>(null);
  const [swMessage, setSwMessage] = useState("");
  const [swSi, setSwSi] = useState(false);
  const [swTa, setSwTa] = useState(false);
  const [swReason, setSwReason] = useState("");
  const [swError, setSwError] = useState("");
  const [saving, setSaving] = useState(false);

  const [annModal, setAnnModal] = useState<AdminAnnouncement | "new" | null>(null);
  const [annEn, setAnnEn] = useState("");
  const [annSi, setAnnSi] = useState("");
  const [annTa, setAnnTa] = useState("");
  const [annLevel, setAnnLevel] = useState<"info" | "warning">("info");
  const [annDismissible, setAnnDismissible] = useState(true);
  const [annReason, setAnnReason] = useState("");
  const [annError, setAnnError] = useState("");
  const [endModal, setEndModal] = useState<AdminAnnouncement | null>(null);
  const [endReason, setEndReason] = useState("No longer needed");
  const [endError, setEndError] = useState("");
  const onSiteChangedRef = useRef(onSiteChanged);
  onSiteChangedRef.current = onSiteChanged;

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [overview, setupRes] = await Promise.all([
        adminApi<AdminSiteOverview>("/site", sb, undefined, onAuthFailure),
        adminApi<AdminSetupStatus>("/setup", sb, undefined, onAuthFailure).catch(() => null),
      ]);
      setSite(overview);
      onSiteChangedRef.current(overview);
      if (setupRes) setSetup(setupRes);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load site settings.");
    } finally {
      setLoading(false);
    }
  }, [sb, onAuthFailure]);

  useEffect(() => {
    void load();
  }, [load]);

  const openSwitch = (dlg: SwitchDialog) => {
    setSwitchDlg(dlg);
    setSwReason("");
    setSwError("");
    if (dlg.kind === "maintenance") {
      setSwMessage(site?.maintenance?.value?.message || "");
    } else if (dlg.kind === "languages") {
      setSwSi(Boolean(site?.languages?.value?.si));
      setSwTa(Boolean(site?.languages?.value?.ta));
    } else if (dlg.kind === "feature") {
      setSwMessage(dlg.feature.message || "");
    } else {
      setSwMessage("");
    }
  };

  const submitSwitch = async (e: FormEvent) => {
    e.preventDefault();
    if (!switchDlg) return;
    if (swReason.trim().length < 3) {
      setSwError("Please enter a reason (at least 3 characters).");
      return;
    }
    setSaving(true);
    setSwError("");
    try {
      let next: AdminSiteOverview;
      if (switchDlg.kind === "maintenance") {
        next = await adminApi<AdminSiteOverview>(
          "/site/maintenance",
          sb,
          {
            on: switchDlg.nextOn,
            message: swMessage.trim() || null,
            reason: swReason.trim(),
          },
          onAuthFailure,
        );
      } else if (switchDlg.kind === "signups") {
        next = await adminApi<AdminSiteOverview>(
          "/site/signups",
          sb,
          { paused: switchDlg.nextPaused, reason: swReason.trim() },
          onAuthFailure,
        );
      } else if (switchDlg.kind === "languages") {
        next = await adminApi<AdminSiteOverview>(
          "/site/languages",
          sb,
          { si: swSi, ta: swTa, reason: swReason.trim() },
          onAuthFailure,
        );
      } else {
        next = await adminApi<AdminSiteOverview>(
          `/site/features/${encodeURIComponent(switchDlg.feature.feature)}`,
          sb,
          {
            paused: switchDlg.nextPaused,
            message: swMessage.trim() || null,
            reason: swReason.trim(),
          },
          onAuthFailure,
        );
      }
      setSite(next);
      onSiteChanged(next);
      setSwitchDlg(null);
      onToast(next.notes?.[0] || "Site setting updated.");
    } catch (err) {
      setSwError(err instanceof Error ? err.message : "Could not update setting.");
    } finally {
      setSaving(false);
    }
  };

  const openAnnouncement = (item: AdminAnnouncement | "new") => {
    setAnnModal(item);
    setAnnReason("");
    setAnnError("");
    if (item === "new") {
      setAnnEn("");
      setAnnSi("");
      setAnnTa("");
      setAnnLevel("info");
      setAnnDismissible(true);
    } else {
      setAnnEn(item.text_en || "");
      setAnnSi(item.text_si || "");
      setAnnTa(item.text_ta || "");
      setAnnLevel(item.level || "info");
      setAnnDismissible(Boolean(item.dismissible));
    }
  };

  const saveAnnouncement = async (e: FormEvent) => {
    e.preventDefault();
    if (!annModal) return;
    if (annReason.trim().length < 3) {
      setAnnError("Please enter a reason (at least 3 characters).");
      return;
    }
    setSaving(true);
    setAnnError("");
    try {
      if (annModal === "new") {
        await adminApi(
          "/announcements",
          sb,
          {
            text_en: annEn.trim(),
            text_si: annSi.trim() || null,
            text_ta: annTa.trim() || null,
            level: annLevel,
            dismissible: annDismissible,
            reason: annReason.trim(),
          },
          onAuthFailure,
        );
        onToast("Announcement published.");
      } else {
        await adminApi(
          `/announcements/${encodeURIComponent(annModal.id)}`,
          sb,
          {
            text_en: annEn.trim(),
            text_si: annSi.trim() || null,
            text_ta: annTa.trim() || null,
            level: annLevel,
            dismissible: annDismissible,
            reason: annReason.trim(),
          },
          onAuthFailure,
        );
        onToast("Announcement updated.");
      }
      setAnnModal(null);
      await load();
    } catch (err) {
      setAnnError(err instanceof Error ? err.message : "Could not save announcement.");
    } finally {
      setSaving(false);
    }
  };

  const endAnnouncementNow = (item: AdminAnnouncement) => {
    setEndReason("No longer needed");
    setEndError("");
    setEndModal(item);
  };

  const confirmEndAnnouncement = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!endModal) return;
    const why = endReason.trim();
    if (why.length < 3) {
      setEndError("Enter a reason (at least 3 characters).");
      return;
    }
    setSaving(true);
    setEndError("");
    try {
      await adminApi(
        `/announcements/${encodeURIComponent(endModal.id)}`,
        sb,
        { end_now: true, reason: why },
        onAuthFailure,
      );
      onToast("Announcement ended.");
      setEndModal(null);
      await load();
    } catch (err) {
      setEndError(err instanceof Error ? err.message : "Could not end announcement.");
    } finally {
      setSaving(false);
    }
  };

  if (error) {
    return (
      <section className="card">
        <p className="warn-text">{error}</p>
      </section>
    );
  }

  if (loading && !site) {
    return (
      <section className="card">
        <div className="empty">Loading site controls…</div>
      </section>
    );
  }

  if (!site) return null;

  const maintOn = Boolean(site.maintenance?.value?.on);
  const signupsPaused = Boolean(site.signups?.value?.paused);

  return (
    <>
      <section className="card">
        <div className="adm-row-between">
          <div>
            <span className="label">Live site switches</span>
            <h2>Site controls</h2>
          </div>
          <button type="button" className="btn outline sm" onClick={() => void load()}>
            Refresh
          </button>
        </div>

        <div className="adm-switch-grid">
          <div className="box adm-switch-card">
            <div className="adm-row-between">
              <strong>Maintenance mode</strong>
              <span className={`chip ${maintOn ? "no" : "ok"}`}>{maintOn ? "On" : "Off"}</span>
            </div>
            <p className="muted" style={{ margin: "6px 0 12px" }}>
              {maintOn
                ? site.maintenance.value.message || "Student API returns 503."
                : "Site is open to students."}
            </p>
            <button
              type="button"
              className="btn outline sm"
              onClick={() => openSwitch({ kind: "maintenance", nextOn: !maintOn })}
            >
              {maintOn ? "Turn off maintenance" : "Turn on maintenance"}
            </button>
          </div>

          <div className="box adm-switch-card">
            <div className="adm-row-between">
              <strong>New sign-ups</strong>
              <span className={`chip ${signupsPaused ? "no" : "ok"}`}>{signupsPaused ? "Paused" : "Open"}</span>
            </div>
            <p className="muted" style={{ margin: "6px 0 12px" }}>
              {signupsPaused ? "New accounts are blocked (403)." : "New students can sign up."}
            </p>
            <button
              type="button"
              className="btn outline sm"
              onClick={() => openSwitch({ kind: "signups", nextPaused: !signupsPaused })}
            >
              {signupsPaused ? "Resume sign-ups" : "Pause sign-ups"}
            </button>
          </div>

          <div className="box adm-switch-card">
            <div className="adm-row-between">
              <strong>Interface languages</strong>
              <span className="chip plain">
                EN{site.languages?.value?.si ? " · SI" : ""}{site.languages?.value?.ta ? " · TA" : ""}
              </span>
            </div>
            <p className="muted" style={{ margin: "6px 0 12px" }}>
              English is always offered; toggle Sinhala and Tamil.
            </p>
            <button
              type="button"
              className="btn outline sm"
              onClick={() => openSwitch({ kind: "languages" })}
            >
              Configure languages
            </button>
          </div>
        </div>

        <div className="box" style={{ marginTop: 16 }}>
          <span className="label">Paid AI features</span>
          <div className="adm-feature-list">
            {site.features.map((f) => (
              <div key={f.feature} className="adm-feature-row">
                <div>
                  <strong>{FEATURE_NAMES[f.feature] || f.feature}</strong>
                  <div className="muted" style={{ fontSize: 13 }}>
                    {f.paused
                      ? f.by === "budget"
                        ? `Paused by budget${f.until ? ` until ${f.until}` : ""}`
                        : f.message || "Paused by admin"
                      : "Running normally"}
                  </div>
                </div>
                <div className="adm-inline-actions">
                  <span className={`chip ${f.paused ? "no" : "ok"}`}>{f.paused ? "Paused" : "Active"}</span>
                  <button
                    type="button"
                    className="btn outline sm"
                    onClick={() => openSwitch({ kind: "feature", feature: f, nextPaused: !f.paused })}
                  >
                    {f.paused ? "Resume" : "Pause"}
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      </section>

      <section className="card">
        <div className="adm-row-between">
          <div>
            <span className="label">Student banners</span>
            <h2>Announcements</h2>
          </div>
          <button type="button" className="btn sm" onClick={() => openAnnouncement("new")}>
            + New announcement
          </button>
        </div>

        {site.announcements.length === 0 ? (
          <div className="empty">No announcements yet.</div>
        ) : (
          <div className="items" style={{ marginTop: 14 }}>
            {site.announcements.map((a) => (
              <div key={a.id} className="item">
                <div className="item-head">
                  <div>
                    <span className={`chip ${a.level === "warning" ? "no" : "ink"}`}>{a.level}</span>{" "}
                    <span className="chip plain">{a.dismissible ? "Dismissible" : "Pinned"}</span>
                  </div>
                  <div className="adm-inline-actions">
                    <button type="button" className="btn outline sm" onClick={() => openAnnouncement(a)}>
                      Edit
                    </button>
                    {!a.ends_at && (
                      <button type="button" className="btn outline sm" onClick={() => void endAnnouncementNow(a)}>
                        End now
                      </button>
                    )}
                  </div>
                </div>
                <p style={{ margin: 0 }}>{a.text_en}</p>
                {(a.text_si || a.text_ta) && (
                  <p className="muted" style={{ margin: 0, fontSize: 13 }}>
                    {a.text_si ? `SI: ${a.text_si} ` : ""}
                    {a.text_ta ? `TA: ${a.text_ta}` : ""}
                  </p>
                )}
              </div>
            ))}
          </div>
        )}
      </section>

      {setup && (
        <section className="card">
          <div className="adm-row-between">
            <div>
              <span className="label">Environment readiness</span>
              <h2>Admin setup check</h2>
            </div>
            <span className={`chip ${setup.ready ? "ok" : "no"}`}>{setup.ready ? "Ready" : "Needs attention"}</span>
          </div>
          {setup.problems && setup.problems.length > 0 ? (
            <ul className="summary">
              {setup.problems.map((p, i) => (
                <li key={i} className="warn-text">{p}</li>
              ))}
            </ul>
          ) : (
            <p className="muted" style={{ margin: "10px 0 0" }}>
              Database and admin configuration checks passed.
            </p>
          )}
        </section>
      )}

      {switchDlg && (
        <div className="adm-modal-backdrop" role="presentation" onClick={() => !saving && setSwitchDlg(null)}>
          <form className="card adm-modal" onClick={(e) => e.stopPropagation()} onSubmit={submitSwitch}>
            <h3>
              {switchDlg.kind === "maintenance" && (switchDlg.nextOn ? "Turn on maintenance" : "Turn off maintenance")}
              {switchDlg.kind === "signups" && (switchDlg.nextPaused ? "Pause new sign-ups" : "Resume new sign-ups")}
              {switchDlg.kind === "languages" && "Configure interface languages"}
              {switchDlg.kind === "feature" &&
                `${switchDlg.nextPaused ? "Pause" : "Resume"} ${FEATURE_NAMES[switchDlg.feature.feature] || switchDlg.feature.feature}`}
            </h3>

            {(switchDlg.kind === "maintenance" || switchDlg.kind === "feature") && (
              <div className="field">
                <label htmlFor="sw-msg">Message shown to students (optional)</label>
                <input
                  id="sw-msg"
                  className="input"
                  maxLength={300}
                  value={swMessage}
                  onChange={(e) => setSwMessage(e.target.value)}
                />
              </div>
            )}

            {switchDlg.kind === "languages" && (
              <div className="adm-inline-actions" style={{ gap: 18 }}>
                <label className="check">
                  <input type="checkbox" checked={swSi} onChange={(e) => setSwSi(e.target.checked)} />
                  Sinhala (si)
                </label>
                <label className="check">
                  <input type="checkbox" checked={swTa} onChange={(e) => setSwTa(e.target.checked)} />
                  Tamil (ta)
                </label>
              </div>
            )}

            <div className="field">
              <label htmlFor="sw-reason">Reason (audit log)</label>
              <input
                id="sw-reason"
                className="input"
                required
                minLength={3}
                value={swReason}
                onChange={(e) => setSwReason(e.target.value)}
              />
            </div>

            {swError && <p className="warn-text">{swError}</p>}

            <div className="actions" style={{ justifyContent: "flex-end" }}>
              <button type="button" className="btn outline sm" disabled={saving} onClick={() => setSwitchDlg(null)}>
                Cancel
              </button>
              <button type="submit" className="btn sm" disabled={saving}>
                {saving ? "Saving…" : "Confirm"}
              </button>
            </div>
          </form>
        </div>
      )}

      {annModal && (
        <div className="adm-modal-backdrop" role="presentation" onClick={() => !saving && setAnnModal(null)}>
          <form className="card adm-modal wide" onClick={(e) => e.stopPropagation()} onSubmit={saveAnnouncement}>
            <h3>{annModal === "new" ? "New announcement" : "Edit announcement"}</h3>
            <div className="field">
              <label htmlFor="an-en">English text (required)</label>
              <textarea id="an-en" className="input" required minLength={3} value={annEn} onChange={(e) => setAnnEn(e.target.value)} />
            </div>
            <div className="two">
              <div className="field">
                <label htmlFor="an-si">Sinhala text (optional)</label>
                <input id="an-si" className="input" value={annSi} onChange={(e) => setAnnSi(e.target.value)} />
              </div>
              <div className="field">
                <label htmlFor="an-ta">Tamil text (optional)</label>
                <input id="an-ta" className="input" value={annTa} onChange={(e) => setAnnTa(e.target.value)} />
              </div>
            </div>
            <div className="two">
              <div className="field">
                <label htmlFor="an-lvl">Level</label>
                <select id="an-lvl" className="select" value={annLevel} onChange={(e) => setAnnLevel(e.target.value as "info" | "warning")}>
                  <option value="info">Info</option>
                  <option value="warning">Warning</option>
                </select>
              </div>
              <label className="check" style={{ alignSelf: "end", paddingBottom: 12 }}>
                <input type="checkbox" checked={annDismissible} onChange={(e) => setAnnDismissible(e.target.checked)} />
                Allow students to dismiss
              </label>
            </div>
            <div className="field">
              <label htmlFor="an-reason">Reason (audit log)</label>
              <input id="an-reason" className="input" required minLength={3} value={annReason} onChange={(e) => setAnnReason(e.target.value)} />
            </div>
            {annError && <p className="warn-text">{annError}</p>}
            <div className="actions" style={{ justifyContent: "flex-end" }}>
              <button type="button" className="btn outline sm" disabled={saving} onClick={() => setAnnModal(null)}>
                Cancel
              </button>
              <button type="submit" className="btn sm" disabled={saving}>
                {saving ? "Saving…" : "Save"}
              </button>
            </div>
          </form>
        </div>
      )}

      {endModal && (
        <div
          className="adm-modal-backdrop"
          role="presentation"
          onClick={() => !saving && setEndModal(null)}
        >
          <form
            className="card adm-modal"
            role="dialog"
            aria-modal="true"
            onClick={(e) => e.stopPropagation()}
            onSubmit={confirmEndAnnouncement}
          >
            <h3>End announcement now?</h3>
            <p className="muted" style={{ margin: "6px 0 0", fontSize: 13.5 }}>
              {endModal.text_en}
            </p>
            <div className="field" style={{ marginTop: 12 }}>
              <label htmlFor="end-ann-reason">Reason (audit log, 3+ chars)</label>
              <input
                id="end-ann-reason"
                className="input"
                required
                minLength={3}
                disabled={saving}
                value={endReason}
                onChange={(e) => setEndReason(e.target.value)}
              />
            </div>
            {endError && <p className="warn-text">{endError}</p>}
            <div className="actions" style={{ justifyContent: "flex-end", marginTop: 12 }}>
              <button
                type="button"
                className="btn outline sm"
                disabled={saving}
                onClick={() => setEndModal(null)}
              >
                Cancel
              </button>
              <button type="submit" className="btn sm" disabled={saving}>
                {saving ? "Ending…" : "End now"}
              </button>
            </div>
          </form>
        </div>
      )}
    </>
  );
}
