import { useEffect, useRef, useState } from "react";
import type { CourseRow, RecommendationReport } from "../api/types.ts";
import {
  MAX_COURSE_LIST,
  type CourseListSaveState,
  type CourseListSyncChoice,
} from "../state/useCourseList.ts";
import { BANDS, fmtMinutes, pad2, RANKING_MODES, type RankingMode } from "../utils/course.ts";
import { keepTabInView } from "../utils/tabs.ts";

type RankingsTab = RankingMode | "my_list";

interface RankingsViewProps {
  report: RecommendationReport;
  initialTab?: RankingsTab;
  courseByCode: Map<string, CourseRow>;
  courseList: string[];
  notInResults: string[];
  saveState: CourseListSaveState;
  syncChoice: CourseListSyncChoice | null;
  onResolveSyncChoice: (choice: "local" | "server") => void;
  onToggleCourse: (uniCode: string) => void;
  onMoveCourse: (index: number, direction: -1 | 1) => void;
  onMoveToTop: (index: number) => void;
  onReplaceList: (codes: string[]) => void;
  onClearList: () => Promise<void>;
  onOpenCourse: (uniCode: string) => void;
  onToast: (msg: string) => void;
}

const SAVE_STATUS_LABEL: Record<CourseListSaveState, string> = {
  idle: "Ready",
  saving: "Saving…",
  saved: "Saved",
  local: "Saved on this device",
  error: "Save failed",
};

export function RankingsView({
  report,
  initialTab,
  courseByCode,
  courseList,
  notInResults,
  saveState,
  syncChoice,
  onResolveSyncChoice,
  onToggleCourse,
  onMoveCourse,
  onMoveToTop,
  onReplaceList,
  onClearList,
  onOpenCourse,
  onToast,
}: RankingsViewProps) {
  const [tab, setTab] = useState<RankingsTab>(
    () => initialTab ?? "distance",
  );
  const [confirmClear, setConfirmClear] = useState(false);
  const tabsRef = useRef<HTMLDivElement>(null);
  const inkRef = useRef<HTMLSpanElement>(null);

  useEffect(() => {
    if (initialTab) setTab(initialTab);
  }, [initialTab]);

  useEffect(() => {
    const tabsEl = tabsRef.current;
    const inkEl = inkRef.current;
    if (!tabsEl || !inkEl) return;
    const updateInk = () => {
      const activeBtn = tabsEl.querySelector<HTMLButtonElement>("button.active");
      if (!activeBtn) return;
      inkEl.style.width = `${activeBtn.offsetWidth}px`;
      inkEl.style.transform = `translateX(${activeBtn.offsetLeft}px)`;
      keepTabInView(tabsEl, activeBtn);
    };
    const raf = requestAnimationFrame(updateInk);
    window.addEventListener("resize", updateInk);
    return () => {
      cancelAnimationFrame(raf);
      window.removeEventListener("resize", updateInk);
    };
  }, [tab, courseList.length]);

  const fb = report.rankings.distance?.feedback;
  const courseNotes = fb?.course_notes ?? {};
  const isMyList = tab === "my_list";
  const suggestions = isMyList ? [] : (report.rankings[tab]?.suggestions ?? []);
  const notInResultsSet = new Set(notInResults);

  const handleCopyList = async () => {
    const lines = [
      `*My Draft UGC Order - ${report.profile.stream} (${report.profile.admission_district})*`,
      ...courseList.map((code, i) => {
        const row = courseByCode.get(code);
        return row
          ? `${i + 1}. ${row.course_name} - ${row.university} (${code})`
          : `${i + 1}. Course ${code}`;
      }),
      "",
      "Created with CampusYamu",
    ];
    try {
      await navigator.clipboard.writeText(lines.join("\n"));
      onToast("Copied your course list.");
    } catch {
      onToast("Could not copy to clipboard.");
    }
  };

  const handleUseSuggested = (mode: RankingMode) => {
    const codes = (report.rankings[mode]?.suggestions ?? []).map((s) => s.uni_code);
    if (codes.length === 0) return;
    onReplaceList(codes);
    setTab("my_list");
    onToast("Loaded into your final course list.");
  };

  return (
    <>
      <section className="rankings-screen-header">
        <span className="label reveal">Ranked order</span>
        <h1 className="reveal" style={{ ["--i" as string]: 1, marginTop: 12 }}>
          The order to <span className="accent">list them.</span>
        </h1>
        <p
          className="muted reveal"
          style={{ ["--i" as string]: 2, maxWidth: 620, margin: "16px 0 0", fontSize: 17 }}
        >
          Three ways to order the same courses, plus <b>My list</b> to build and save your final
          UGC preference order (up to {MAX_COURSE_LIST} courses).
        </p>
      </section>

      <div className="rank-layout">
        <div>
          <div className="tabs reveal" ref={tabsRef}>
            <span className="ink" ref={inkRef} />
            {RANKING_MODES.map((r) => (
              <button
                key={r.id}
                type="button"
                className={tab === r.id ? "active" : ""}
                onClick={() => setTab(r.id)}
              >
                {r.label}
              </button>
            ))}
            <button
              type="button"
              className={tab === "my_list" ? "active" : ""}
              onClick={() => setTab("my_list")}
            >
              My list
              <span className="n">{courseList.length}</span>
            </button>
          </div>

          {isMyList ? (
            <>
              {syncChoice && (
                <div className="card sync-banner" role="alert">
                  <div>
                    <strong style={{ fontSize: 14 }}>
                      Choose which course list to keep
                    </strong>
                    <div className="muted" style={{ fontSize: 13, marginTop: 2 }}>
                      This device has {syncChoice.localCodes.length} courses, while your account
                      already has {syncChoice.serverList.uni_codes.length} saved.
                    </div>
                  </div>
                  <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                    <button
                      type="button"
                      className="btn sm outline"
                      onClick={() => onResolveSyncChoice("local")}
                    >
                      Keep device ({syncChoice.localCodes.length})
                    </button>
                    <button
                      type="button"
                      className="btn sm"
                      onClick={() => onResolveSyncChoice("server")}
                    >
                      Use account ({syncChoice.serverList.uni_codes.length})
                    </button>
                  </div>
                </div>
              )}

              {notInResults.length > 0 && (
                <div className="card sync-banner warn" role="status">
                  <div>
                    <strong style={{ fontSize: 14 }}>
                      {notInResults.length} saved{" "}
                      {notInResults.length === 1 ? "course is" : "courses are"} no longer in your
                      latest search
                    </strong>
                    <div className="muted" style={{ fontSize: 13, marginTop: 2 }}>
                      They stay in your list until you remove them.
                    </div>
                  </div>
                </div>
              )}

              <div className="list-toolbar">
                <div className="list-toolbar-meta">
                  <span className="chip blue num">
                    {courseList.length} / {MAX_COURSE_LIST}
                  </span>
                  <span className={`chip ${saveState === "error" ? "ink" : "plain"}`}>
                    {SAVE_STATUS_LABEL[saveState]}
                  </span>
                </div>
                {courseList.length > 0 && (
                  <div className="list-toolbar-actions">
                    <button type="button" className="btn sm outline" onClick={() => void handleCopyList()}>
                      Copy
                    </button>
                    <button type="button" className="btn sm outline" onClick={() => window.print()}>
                      Print
                    </button>
                    {confirmClear ? (
                      <>
                        <button
                          type="button"
                          className="btn sm mustard"
                          onClick={() => {
                            setConfirmClear(false);
                            void onClearList();
                          }}
                        >
                          Confirm clear
                        </button>
                        <button
                          type="button"
                          className="btn sm outline"
                          onClick={() => setConfirmClear(false)}
                        >
                          Cancel
                        </button>
                      </>
                    ) : (
                      <button
                        type="button"
                        className="btn sm outline"
                        onClick={() => setConfirmClear(true)}
                      >
                        Clear
                      </button>
                    )}
                  </div>
                )}
              </div>

              {courseList.length === 0 ? (
                <div className="card empty">
                  <h3 style={{ marginBottom: 6 }}>Your final UGC list is empty</h3>
                  <p className="muted" style={{ maxWidth: 440, margin: "0 auto 18px" }}>
                    Add courses from the Courses page, or start from one of our suggested orders
                    and adjust it to match your true preferences.
                  </p>
                  <div style={{ display: "flex", gap: 8, justifyContent: "center", flexWrap: "wrap" }}>
                    {RANKING_MODES.map((r) => (
                      <button
                        key={r.id}
                        type="button"
                        className="btn sm outline"
                        onClick={() => handleUseSuggested(r.id)}
                      >
                        Start from {r.label}
                      </button>
                    ))}
                  </div>
                </div>
              ) : (
                <div className="rank-list">
                  {courseList.map((code, i) => {
                    const row = courseByCode.get(code);
                    const stale = notInResultsSet.has(code);
                    const band = row?.band ?? "no_history";
                    const bandLabel = row ? BANDS.find((b) => b.id === row.band)?.label : undefined;

                    return (
                      <article
                        key={code}
                        className={`card rank my-list-item band-${band}`}
                        onClick={() => {
                          if (row) onOpenCourse(code);
                        }}
                      >
                        <div className="pos num">{pad2(i + 1)}</div>
                        <div>
                          <div className="title-row">
                            <h3 style={{ fontSize: 17 }}>
                              {row ? row.course_name : `Course ${code}`}
                            </h3>
                            <span className="code-pill" title="UGC Uni-Code for application">
                              {code}
                            </span>
                          </div>
                          <div className="tags" style={{ marginTop: 4 }}>
                            {row && <span>{row.university}</span>}
                            {row && <span>{fmtMinutes(row.car_min)}</span>}
                            {bandLabel && <span>{bandLabel}</span>}
                            {stale && (
                              <span
                                style={{
                                  background: "var(--mustard-soft)",
                                  color: "var(--mustard-ink)",
                                  fontWeight: 600,
                                }}
                              >
                                Not in latest search
                              </span>
                            )}
                          </div>
                        </div>
                        <div
                          className="list-actions"
                          onClick={(e) => e.stopPropagation()}
                        >
                          <button
                            type="button"
                            className="icon-pill"
                            title="Move to top"
                            aria-label="Move to top"
                            disabled={i === 0}
                            onClick={() => onMoveToTop(i)}
                          >
                            ⤒
                          </button>
                          <button
                            type="button"
                            className="icon-pill"
                            title="Move up"
                            aria-label="Move up"
                            disabled={i === 0}
                            onClick={() => onMoveCourse(i, -1)}
                          >
                            ↑
                          </button>
                          <button
                            type="button"
                            className="icon-pill"
                            title="Move down"
                            aria-label="Move down"
                            disabled={i === courseList.length - 1}
                            onClick={() => onMoveCourse(i, 1)}
                          >
                            ↓
                          </button>
                          <button
                            type="button"
                            className="icon-pill danger"
                            title="Remove from list"
                            aria-label="Remove from list"
                            onClick={() => onToggleCourse(code)}
                          >
                            ✕
                          </button>
                        </div>
                      </article>
                    );
                  })}
                </div>
              )}

              {courseList.length > 0 && (
                <section className="print-sheet" aria-label="Printable course list">
                  <div className="print-head">
                    <div>
                      <div className="print-brand">CampusYamu</div>
                      <div className="print-meta">
                        My UGC Course List · {report.profile.stream} ({report.profile.admission_district})
                      </div>
                    </div>
                    <div className="print-meta">
                      {courseList.length} {courseList.length === 1 ? "course" : "courses"}
                    </div>
                  </div>
                  <table className="print-table">
                    <thead>
                      <tr>
                        <th className="col-num">#</th>
                        <th className="col-code">Uni-Code</th>
                        <th>Course Name</th>
                        <th>University</th>
                      </tr>
                    </thead>
                    <tbody>
                      {courseList.map((code, i) => {
                        const row = courseByCode.get(code);
                        return (
                          <tr key={code}>
                            <td className="col-num">{pad2(i + 1)}</td>
                            <td className="col-code">{code}</td>
                            <td>{row ? row.course_name : `Course ${code}`}</td>
                            <td>{row ? row.university : "—"}</td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </section>
              )}
            </>
          ) : (
            <>
              {suggestions.length > 0 && (
                <div
                  style={{
                    display: "flex",
                    justifyContent: "flex-end",
                    marginBottom: 12,
                  }}
                >
                  <button
                    type="button"
                    className="btn sm outline"
                    onClick={() => handleUseSuggested(tab)}
                  >
                    Use this order for My list
                  </button>
                </div>
              )}
              <div className="rank-list">
                {suggestions.slice(0, 10).map((sug, i) => {
                  const parts = sug.parts;
                  const tot = parts
                    ? Math.abs(parts.interest) + Math.abs(parts.cutoff) + Math.abs(parts.distance) || 1
                    : 0;
                  const bandLabel = BANDS.find((b) => b.id === sug.band)?.label;
                  const note = tab === "distance" ? courseNotes[sug.uni_code]?.note : undefined;
                  const listIndex = courseList.indexOf(sug.uni_code);

                  return (
                    <article
                      key={`${tab}-${sug.uni_code}`}
                      className={`card rank band-${sug.band} reveal`}
                      style={{ ["--i" as string]: i }}
                      onClick={() => onOpenCourse(sug.uni_code)}
                    >
                      <div className="pos num">{pad2(sug.position)}</div>
                      <div>
                        <div className="title-row">
                          <h3 style={{ fontSize: 17 }}>{sug.course_name}</h3>
                          <span className="code-pill" title="UGC Uni-Code for application">
                            {sug.uni_code}
                          </span>
                        </div>
                        <div className="tags" style={{ marginTop: 3 }}>
                          <span>{sug.university}</span>
                          <span>{fmtMinutes(sug.car_min)}</span>
                          {bandLabel && <span>{bandLabel}</span>}
                        </div>
                        {note && <div className="note">{note}</div>}
                      </div>
                      <div style={{ display: "grid", gap: 8, justifyItems: "end" }}>
                        {parts ? (
                          <div className="parts" style={{ width: "100%" }}>
                            <div className="parts-bar">
                              <i
                                style={{
                                  width: `${(Math.abs(parts.interest) / tot) * 100}%`,
                                  background: "var(--blue)",
                                }}
                                title={`Interest ${parts.interest}`}
                              />
                              <i
                                style={{
                                  width: `${(Math.abs(parts.cutoff) / tot) * 100}%`,
                                  background: "var(--lav)",
                                }}
                                title={`Demand ${parts.cutoff}`}
                              />
                              <i
                                style={{
                                  width: `${(Math.abs(parts.distance) / tot) * 100}%`,
                                  background: "var(--mustard)",
                                }}
                                title={`Distance ${parts.distance}`}
                              />
                            </div>
                            <div className="parts-legend">
                              <span>Interest</span>
                              <span>Demand</span>
                              <span>Distance</span>
                            </div>
                          </div>
                        ) : (
                          <div className="parts" style={{ width: "100%" }}>
                            <div className="margin-row">
                              <span>Last cut-off</span>
                              <b className="num">{sug.latest_cutoff?.toFixed(4) ?? "—"}</b>
                            </div>
                          </div>
                        )}
                        <button
                          type="button"
                          className={`list-toggle ${listIndex >= 0 ? "in-list" : ""}`}
                          onClick={(e) => {
                            e.stopPropagation();
                            onToggleCourse(sug.uni_code);
                          }}
                        >
                          {listIndex >= 0 ? `✓ #${listIndex + 1}` : "+ My list"}
                        </button>
                      </div>
                    </article>
                  );
                })}
              </div>
            </>
          )}
        </div>

        <aside className="card advice reveal" style={{ ["--i" as string]: 2 }}>
          <span className="chip">{isMyList ? "UGC list tips" : "Advice"}</span>
          {isMyList ? (
            <>
              <p>
                Put the courses you want most at the top. The UGC system places you in the highest
                preference your Z-score clears.
              </p>
              <div className="prio">
                <b>Dream choices first</b>
                Listing an ambitious course at #1 never hurts your chances for safer choices below it.
              </div>
              <div className="prio">
                <b>Keep safer backups</b>
                Include Strong and Competitive courses further down so you don&apos;t miss a seat.
              </div>
              <div className="prio">
                <b>Up to {MAX_COURSE_LIST} courses</b>
                No repeats allowed. Changes autosave to your account.
              </div>
            </>
          ) : (
            <>
              <p>
                {fb?.summary ||
                  "Select a course to explore cut-offs, handbook details, and career outlook."}
              </p>
              {(fb?.priorities ?? []).map((pr, idx) => (
                <div key={idx} className="prio">
                  <b>{pr.label ? pr.label[0].toUpperCase() + pr.label.slice(1) : "Priority"}</b>
                  {pr.advice}
                </div>
              ))}
            </>
          )}
        </aside>
      </div>
    </>
  );
}
