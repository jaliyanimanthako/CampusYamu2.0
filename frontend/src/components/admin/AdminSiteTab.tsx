import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import type { SupabaseClient } from "@supabase/supabase-js";
import {
  adminApi,
  type AdminAnnouncement,
  type AdminSetupStatus,
  type AdminSiteFeature,
  type AdminSiteOverview,
} from "../../api/adminClient";
import { Check, Dialog, FEATURE_NAMES, Field, Loading, REASON_SHORT, Reason, Status, c, fmtDateTime } from "./parts.tsx";

interface AdminSiteTabProps {
  sb: SupabaseClient | null;
  onSiteChanged: (overview: AdminSiteOverview) => void;
  onAuthFailure: (message: string) => void;
  onToast: (message: string) => void;
}

const LANGUAGES = { si: "Sinhala", ta: "Tamil" };

type SwitchDialog =
  | { kind: "maintenance"; nextOn: boolean }
  | { kind: "signups"; nextPaused: boolean }
  | { kind: "language"; code: "si" | "ta"; nextOn: boolean }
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
      setSwError(REASON_SHORT);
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
      } else if (switchDlg.kind === "language") {
        const now = site?.languages?.value;
        next = await adminApi<AdminSiteOverview>(
          "/site/languages",
          sb,
          { si: Boolean(now?.si), ta: Boolean(now?.ta), [switchDlg.code]: switchDlg.nextOn, reason: swReason.trim() },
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
      setAnnError(REASON_SHORT);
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

  const confirmEndAnnouncement = async (e: FormEvent) => {
    e.preventDefault();
    if (!endModal) return;
    const why = endReason.trim();
    if (why.length < 3) {
      setEndError(REASON_SHORT);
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

  if (error || !site) {
    return (
      <>
        <div className={c("head")}><h1>Site and notices</h1></div>
        {error ? (
          <>
            <p className={c("err")} role="alert" style={{ marginBottom: 14 }}>{error}</p>
            <button type="button" className={c("btn line small")} onClick={() => void load()}>Try again</button>
          </>
        ) : (
          loading && <Loading />
        )}
      </>
    );
  }

  const maintOn = Boolean(site.maintenance?.value?.on);
  const signupsOpen = !site.signups?.value?.paused;
  const now = Date.now();

  const row = (key: string, name: string, about: string, on: boolean, dlg: SwitchDialog, warn = false) => (
    <div key={key} className={c("sw")}>
      <div>
        <b>{name}</b>
        <p className={c("wrapx")}>{about}</p>
      </div>
      <button type="button" role="switch" className={c("tog", warn && "w")} aria-checked={on} aria-label={name} onClick={() => openSwitch(dlg)} />
    </div>
  );

  const switchTitle = (d: SwitchDialog) => {
    if (d.kind === "maintenance") return `Turn ${d.nextOn ? "on" : "off"} maintenance mode?`;
    if (d.kind === "signups") return d.nextPaused ? "Pause new sign-ups?" : "Open new sign-ups again?";
    if (d.kind === "language") return `Turn ${d.nextOn ? "on" : "off"} ${LANGUAGES[d.code]}?`;
    return `${d.nextPaused ? "Pause" : "Start"} ${FEATURE_NAMES[d.feature.feature] || d.feature.feature}?`;
  };

  return (
    <>
      <div className={c("head")}>
        <h1>Site and notices</h1>
        <button type="button" className={c("btn line push")} onClick={() => void load()}>Refresh</button>
      </div>

      <div className={c("g2")}>
        <section className={c("box")}>
          <div className={c("bh")}><h2>The site</h2></div>
          {row(
            "maint",
            "Maintenance mode",
            maintOn ? `Students see: “${site.maintenance.value.message || "We’ll be right back."}”` : "Off. The site is open.",
            maintOn,
            { kind: "maintenance", nextOn: !maintOn },
            true,
          )}
          {row(
            "signups",
            "New sign-ups",
            signupsOpen ? "New students can join." : "Paused. Nobody new can join.",
            signupsOpen,
            { kind: "signups", nextPaused: signupsOpen },
          )}
          {(["si", "ta"] as const).map((code) => {
            const on = Boolean(site.languages?.value?.[code]);
            return row(
              code,
              LANGUAGES[code],
              on ? `Students can choose ${LANGUAGES[code]}.` : `Students can’t choose ${LANGUAGES[code]}.`,
              on,
              { kind: "language", code, nextOn: !on },
            );
          })}
        </section>

        <section className={c("box")}>
          <div className={c("bh")}><h2>AI features</h2></div>
          {site.features.map((f) =>
            row(
              f.feature,
              FEATURE_NAMES[f.feature] || f.feature,
              !f.paused
                ? "Running."
                : f.by === "budget"
                  ? `Paused by the budget${f.until ? ` until ${fmtDateTime(f.until)}` : ""}.`
                  : `Paused by an admin.${f.message ? ` Students see: “${f.message}”` : ""}`,
              !f.paused,
              { kind: "feature", feature: f, nextPaused: !f.paused },
            ),
          )}
          {setup && (
            <div className={c("sw")}>
              <div>
                <b>Set-up check</b>
                {setup.problems?.length ? (
                  <ul className={c("dots")}>{setup.problems.map((p) => <li key={p}>{p}</li>)}</ul>
                ) : (
                  <p>Database and settings</p>
                )}
              </div>
              <Status tone={setup.ready ? "" : "bad"}>{setup.ready ? "Ready" : "Needs a look"}</Status>
            </div>
          )}
        </section>
      </div>

      <section className={c("box")}>
        <div className={c("bh")}>
          <h2>Announcements</h2>
          <button type="button" className={c("btn small push")} onClick={() => openAnnouncement("new")}>New announcement</button>
        </div>
        {site.announcements.length === 0 ? (
          <p className={c("muted")}>Nothing is being shown to students.</p>
        ) : (
          <ul className={c("plain")}>
            {site.announcements.map((a) => {
              const ended = Boolean(a.ends_at) && new Date(a.ends_at!).getTime() <= now;
              return (
                <li key={a.id}>
                  <span style={{ flex: "1 1 260px" }}>
                    <b className={c("wrapx")}>{a.text_en}</b>
                    {[a.text_si, a.text_ta].filter(Boolean).map((text) => (
                      <span key={text} className={c("muted wrapx")}><br />{text}</span>
                    ))}
                    <br />
                    <Status tone={ended ? "off" : a.level === "warning" ? "warn" : ""}>
                      {ended ? "Ended" : a.level === "warning" ? "Warning" : "Info"}
                    </Status>{" "}
                    <span className={c("muted sm")}>
                      {ended ? fmtDateTime(a.ends_at) : a.dismissible ? "Students can close it" : "Always shown"}
                      {!ended && a.ends_at ? ` · ends ${fmtDateTime(a.ends_at)}` : ""}
                    </span>
                  </span>
                  <button type="button" className={c("btn line small")} onClick={() => openAnnouncement(a)}>Edit</button>
                  {!ended && (
                    <button type="button" className={c("btn line small")} onClick={() => endAnnouncementNow(a)}>End now</button>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </section>

      {switchDlg && (
        <Dialog
          title={switchTitle(switchDlg)}
          text={switchDlg.kind === "maintenance" && switchDlg.nextOn ? "Students can’t use the site until you turn this off." : undefined}
          busy={saving}
          error={swError}
          onClose={() => setSwitchDlg(null)}
          onSubmit={(e) => void submitSwitch(e)}
        >
          {((switchDlg.kind === "maintenance" && switchDlg.nextOn) || (switchDlg.kind === "feature" && switchDlg.nextPaused)) && (
            <Field id="sw-msg" label="Message for students (optional)">
              <input id="sw-msg" className={c("input")} maxLength={300} value={swMessage} onChange={(e) => setSwMessage(e.target.value)} />
            </Field>
          )}
          <Reason value={swReason} onChange={setSwReason} />
        </Dialog>
      )}

      {annModal && (
        <Dialog
          title={annModal === "new" ? "New announcement" : "Edit announcement"}
          ok={annModal === "new" ? "Show to students" : "Save"}
          busy={saving}
          error={annError}
          onClose={() => setAnnModal(null)}
          onSubmit={(e) => void saveAnnouncement(e)}
        >
          <Field id="an-en" label="English">
            <textarea id="an-en" className={c("input")} required minLength={3} value={annEn} onChange={(e) => setAnnEn(e.target.value)} />
          </Field>
          <Field id="an-si" label="Sinhala (optional)" size="h">
            <input id="an-si" className={c("input")} value={annSi} onChange={(e) => setAnnSi(e.target.value)} />
          </Field>
          <Field id="an-ta" label="Tamil (optional)" size="h">
            <input id="an-ta" className={c("input")} value={annTa} onChange={(e) => setAnnTa(e.target.value)} />
          </Field>
          <Field id="an-lvl" label="Type" size="h">
            <select id="an-lvl" className={c("input")} value={annLevel} onChange={(e) => setAnnLevel(e.target.value as "info" | "warning")}>
              <option value="info">Info</option>
              <option value="warning">Warning</option>
            </select>
          </Field>
          <Check className="field h ck" checked={annDismissible} onChange={setAnnDismissible}>Students can close it</Check>
          <Reason value={annReason} onChange={setAnnReason} />
        </Dialog>
      )}

      {endModal && (
        <Dialog
          title="End this announcement?"
          text={endModal.text_en}
          ok="End now"
          busyText="Ending…"
          busy={saving}
          error={endError}
          onClose={() => setEndModal(null)}
          onSubmit={(e) => void confirmEndAnnouncement(e)}
        >
          <Reason value={endReason} onChange={setEndReason} />
        </Dialog>
      )}
    </>
  );
}
