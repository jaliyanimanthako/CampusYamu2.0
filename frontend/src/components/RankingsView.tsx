import { Fragment, useEffect, useMemo, useRef, useState } from "react";
import type { CourseRow, RankingParts, RankingSuggestion, RecommendationReport } from "../api/types.ts";
import {
  MAX_COURSE_LIST,
  type CourseListSaveState,
  type CourseListSyncChoice,
} from "../state/useCourseList.ts";
import { cx } from "../styles/tiles/cx.ts";
import page from "../styles/tiles/order.module.css";
import { cardTint, chanceClass, chanceLabel, fmtMinutes, outsideStream, ownStreamOrder, RANKING_MODES, rareNote, type RankingMode } from "../utils/course.ts";
import { orderAdvice } from "../utils/orderAdvice.ts";
import { keepTabInView } from "../utils/tabs.ts";
import { NewCourses } from "./tiles/NewCourses.tsx";
import { linkTo, TintNote } from "./tiles/parts.tsx";

const c = cx(page);

interface RankingsViewProps {
  report: RecommendationReport;
  /** My list (`#/list`) or the suggested orders (`#/rankings`). */
  showList: boolean;
  onShowList: (on: boolean) => void;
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
  onNavigate: (hash: string) => void;
  onToast: (msg: string) => void;
}

const SAVE_STATUS_LABEL: Record<CourseListSaveState, string> = {
  idle: "Ready",
  saving: "Saving…",
  saved: "Saved",
  local: "Saved on this device",
  error: "Save failed",
};

const TIPS = [
  ["Dream choices first", "Listing an ambitious course first never hurts your chances for the safer choices below it."],
  ["Keep safer backups", "Put Strong and Competitive courses further down so you don’t miss a place."],
  [`Up to ${MAX_COURSE_LIST} courses`, "No repeats. Changes save by themselves."],
];

/** How many courses each suggested order shows; the server sends no more than this either. */
const TOP = 20;

/** The big whale from the logo, three in a row with a number each. */
const WHALE =
  "M41.0 560.0C129.0 541.0 191.0 568.3 242.0 639.0C238.0 547.0 280.3 494.3 369.0 469.0C380.3 548.3 358.2 626.0 301.0 678.0C520.0 764.0 470.0 389.0 719.9 343.3C851.5 320.0 1000.0 390.5 968.3 559.7C927.5 799.0 688.5 970.0 440.2 912.3C335.0 889.5 254.0 821.0 210.0 728.0C120.3 726.7 64.0 668.7 41.0 560.0Z";
const WHALES: [x: number, y: number, fill: string, ink: string][] = [
  [8, 34, "#4F6FE8", "#ECEAFF"],
  [102, 8, "#F2B84B", "#14185C"],
  [196, 34, "#4F6FE8", "#ECEAFF"],
];

export function RankingsView({
  report,
  showList: isMyList,
  onShowList,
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
  onNavigate,
  onToast,
}: RankingsViewProps) {
  const orders = useMemo<Record<RankingMode, RankingSuggestion[]>>(
    () => ({
      zscore: (report.rankings.zscore?.suggestions ?? []).slice(0, TOP),
      stream: ownStreamOrder(report).slice(0, TOP),
      preference: (report.rankings.preference?.suggestions ?? []).slice(0, TOP),
      distance: (report.rankings.distance?.suggestions ?? []).slice(0, TOP),
    }),
    [report],
  );
  // a stream with no courses of its own has no tab
  const modes = RANKING_MODES.filter((m) => m.id !== "stream" || orders.stream.length > 0);
  const outsideCount = useMemo(
    () => [...courseByCode.values()].filter((r) => outsideStream(report, r)).length,
    [report, courseByCode],
  );
  const [mode, setMode] = useState<RankingMode>(
    // the first order that has courses
    () => RANKING_MODES.find((m) => orders[m.id].length)?.id ?? "zscore",
  );
  const [confirmClear, setConfirmClear] = useState(false);
  const tabsRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    setConfirmClear(false);
    const pressed = tabsRef.current?.querySelector<HTMLButtonElement>('[aria-pressed="true"]');
    if (tabsRef.current && pressed) keepTabInView(tabsRef.current, pressed);
  }, [isMyList, mode]);

  // the server writes its advice about the balanced order only
  const feedback = mode === "distance" ? report.rankings.distance?.feedback : undefined;
  const suggestions = isMyList ? [] : orders[mode];
  const advice = orderAdvice(report, mode, orders[mode], courseByCode);
  const shown = isMyList ? courseList.flatMap((code) => courseByCode.get(code) ?? []) : suggestions;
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
      "Created with PodiGuide",
    ];
    try {
      await navigator.clipboard.writeText(lines.join("\n"));
      onToast("Copied your course list.");
    } catch {
      onToast("Could not copy to clipboard.");
    }
  };

  const useSuggested = (from: RankingMode) => {
    const codes = orders[from].map((s) => s.uni_code);
    if (codes.length === 0) return;
    // no order can hold a new course, so one the student added stays, at the top
    const added = courseList.filter((code) => courseByCode.get(code)?.new_course);
    onReplaceList([...added, ...codes].slice(0, MAX_COURSE_LIST));
    onShowList(true);
    onToast("Loaded into your list.");
  };

  const course = (code: string) => linkTo(`#/course/${encodeURIComponent(code)}`, () => onOpenCourse(code));
  const about = (r: { university: string | null; car_min?: number | null; band: CourseRow["band"]; new_course?: unknown }) =>
    // the orange line under it already says "Rarely selected"
    [r.university, fmtMinutes(r.car_min), r.band !== "rarely_selected" && chanceLabel(r)].filter(Boolean).join(" · ");

  return (
    <div className={c("page")}>
      <p className={c("kick")}>{isMyList ? "Your final list" : "Which should I put first?"}</p>
      <h1>
        {isMyList ? (
          <>
            My <em>list</em>
          </>
        ) : (
          <>
            The order to <em>list them</em>
          </>
        )}
      </h1>
      <p className={c("muted intro")}>
        {isMyList
          ? "Put these in the order you really want them. This is the order for your UGC application."
          : "A few ways to order your courses. Use one as a start, then make it your own in My list."}
      </p>

      <div className={c("tabs")} data-tip="orders" ref={tabsRef}>
        {modes.map((m) => (
          <button
            key={m.id}
            type="button"
            data-tip={`order-${m.id}`}
            aria-pressed={!isMyList && mode === m.id}
            onClick={() => {
              setMode(m.id);
              if (isMyList) onShowList(false);
            }}
          >
            {m.label}
          </button>
        ))}
        <button type="button" aria-pressed={isMyList} onClick={() => onShowList(true)}>
          My list <small>{courseList.length}</small>
        </button>
      </div>

      <div className={c("lay")}>
        <div>
          {isMyList && syncChoice && (
            <div className={c("banner warn")} role="alert">
              <span className={c("sm")}>
                <b>Choose which course list to keep.</b> This device has {syncChoice.localCodes.length} courses, while
                your account already has {syncChoice.serverList.uni_codes.length} saved.
              </span>
              <span className={c("row push")}>
                <button type="button" className={c("btn line small")} onClick={() => onResolveSyncChoice("local")}>
                  Keep device ({syncChoice.localCodes.length})
                </button>
                <button type="button" className={c("btn small")} onClick={() => onResolveSyncChoice("server")}>
                  Use account ({syncChoice.serverList.uni_codes.length})
                </button>
              </span>
            </div>
          )}
          {isMyList && notInResults.length > 0 && (
            <p className={c("banner sm")} role="status">
              <span>
                <b>
                  {notInResults.length} saved {notInResults.length === 1 ? "course is" : "courses are"} no longer in
                  your latest search.
                </b>{" "}
                They stay in your list until you remove them.
              </span>
            </p>
          )}

          <div className={c("tool")}>
            {!isMyList && suggestions.length > 0 && (
              <button type="button" className={c("btn line small push")} data-tip="use-order" onClick={() => useSuggested(mode)}>
                Use this order for My list
              </button>
            )}
            {isMyList && (
              <>
                <span className={c("tag num")}>
                  {courseList.length} / {MAX_COURSE_LIST}
                </span>
                <span className={c("tag", saveState === "error" ? "band b-reach" : "out")} role="status">
                  {SAVE_STATUS_LABEL[saveState]}
                </span>
                {courseList.length > 0 && (
                  <>
                    <span className={c("push")} />
                    <button type="button" className={c("btn line small")} onClick={() => void handleCopyList()}>
                      Copy
                    </button>
                    <button type="button" className={c("btn line small")} data-tip="print" onClick={() => window.print()}>
                      Print
                    </button>
                    {confirmClear ? (
                      <>
                        <button
                          type="button"
                          className={c("btn line small bad")}
                          onClick={() => {
                            setConfirmClear(false);
                            void onClearList();
                          }}
                        >
                          Yes, clear it
                        </button>
                        <button type="button" className={c("btn line small")} onClick={() => setConfirmClear(false)}>
                          Keep it
                        </button>
                      </>
                    ) : (
                      <button type="button" className={c("btn line small")} onClick={() => setConfirmClear(true)}>
                        Clear
                      </button>
                    )}
                  </>
                )}
              </>
            )}
          </div>

          <TintNote
            outside={shown.some((r) => cardTint(r, outsideStream(report, r)) === "other")}
            fresh={shown.some((r) => r.new_course)}
            rare={shown.map((r) => rareNote(report, r)).find(Boolean)}
          />
          {suggestions.length > 0 && (
            <NewCourses report={report} courseList={courseList} onToggleCourse={onToggleCourse} onNavigate={onNavigate} />
          )}
          <div>
            {suggestions.map((s, i) => {
              const at = courseList.indexOf(s.uni_code);
              const outside = outsideStream(report, s);
              const rare = rareNote(report, s);
              // the card already shows the place; results saved before 2026-12-31 repeat it as "#1 mainly because"
              const note = feedback?.course_notes?.[s.uni_code]?.note?.replace(/^#\d+ mainly because/, "Here mainly because");
              return (
                <article key={s.uni_code} className={c("r", chanceClass(s), cardTint(s, outside))}>
                  <div className={c("pos num")}>{s.position ?? i + 1}</div>
                  <div>
                    <h3>
                      <a {...course(s.uni_code)}>{s.course_name}</a>
                    </h3>
                    <p className={c("t")}>
                      {outside && <b>{outside} · </b>}
                      {about(s)} · {s.uni_code}
                    </p>
                    {rare && <RareLine note={rare} />}
                    {note && <p className={c("nt")}>{note}</p>}
                  </div>
                  <div className={c("end")}>
                    {s.parts ? (
                      <Parts parts={s.parts} />
                    ) : (
                      <p className={c("sm muted num was")}>
                        Last cut-off <b>{s.latest_cutoff?.toFixed(4) ?? "—"}</b>
                      </p>
                    )}
                    <button
                      type="button"
                      className={c("save", at >= 0 && "on")}
                      aria-pressed={at >= 0}
                      aria-label={`${s.course_name}: ${at >= 0 ? `number ${at + 1} in my list` : "add to my list"}`}
                      onClick={() => onToggleCourse(s.uni_code)}
                    >
                      {at < 0 ? "+ My list" : `✓\u00a0 No. ${at + 1}`}
                    </button>
                  </div>
                </article>
              );
            })}

            {!isMyList && suggestions.length === 0 && (
              <div className={c("box empty")}>
                <h2>{report.profile.z_score == null ? "Add your Z-score first" : "Nothing to order yet"}</h2>
                <p className={c("muted")}>
                  {report.profile.z_score == null
                    ? "These orders compare your Z-score with past cut-offs. You can still see every course you can apply for on the Courses page."
                    : "Tell us what you’d like to study and we can order your courses by it."}
                </p>
                <a className={c("btn small")} href="#/form">
                  Edit my results
                </a>
              </div>
            )}

            {isMyList &&
              courseList.map((code, i) => {
                const row = courseByCode.get(code);
                const name = row?.course_name ?? `Course ${code}`;
                const outside = row ? outsideStream(report, row) : null;
                const rare = row ? rareNote(report, row) : null;
                const moves: [string, string, boolean, () => void][] = [
                  ["⤒", "Move to top", i === 0, () => onMoveToTop(i)],
                  ["↑", "Move up", i === 0, () => onMoveCourse(i, -1)],
                  ["↓", "Move down", i === courseList.length - 1, () => onMoveCourse(i, 1)],
                  ["✕", "Remove", false, () => onToggleCourse(code)],
                ];
                return (
                  <article key={code} className={c("r", row ? chanceClass(row) : "b-no_history gone", row && cardTint(row, outside))}>
                    <div className={c("pos num")}>{i + 1}</div>
                    <div>
                      <h3>{row ? <a {...course(code)}>{name}</a> : name}</h3>
                      <p className={c("t")}>
                        {outside && <b>{outside} · </b>}
                        {row && `${about(row)} · `}
                        {code}
                        {notInResultsSet.has(code) && " · Not in your latest search"}
                      </p>
                      {rare && <RareLine note={rare} />}
                    </div>
                    <div className={c("end")}>
                      <div className={c("mv")} data-tip={i === 0 ? "move" : undefined}>
                        {moves.map(([sign, label, off, move]) => (
                          <button
                            key={label}
                            type="button"
                            className={c("ib")}
                            title={label}
                            aria-label={`${label}: ${name}`}
                            disabled={off}
                            onClick={move}
                          >
                            {sign}
                          </button>
                        ))}
                      </div>
                    </div>
                  </article>
                );
              })}

            {isMyList && courseList.length === 0 && (
              <div className={c("box empty")}>
                <h2>Your list is empty</h2>
                <p className={c("muted")}>
                  Add courses from the Courses page, or start from one of our suggested orders.
                </p>
                <div className={c("row")}>
                  {modes.filter((m) => orders[m.id].length > 0).map((m) => (
                    <button key={m.id} type="button" className={c("btn line small")} onClick={() => useSuggested(m.id)}>
                      Start from {m.label}
                    </button>
                  ))}
                </div>
              </div>
            )}
          </div>
        </div>

        <aside className={c("side")}>
          <div className={c("p")}>
            <h3>{isMyList ? "Tips for your list" : "Advice"}</h3>
            <p className={c("sm")}>
              {isMyList
                ? "Put the courses you want most at the top. The UGC places you in the highest choice your Z-score clears."
                : feedback?.summary || advice.summary}
            </p>
            {!isMyList && mode === "stream" && outsideCount > 0 && (
              <p className={c("sm more")}>
                You can also apply for <b>{outsideCount} more</b> outside your stream. See By chance, and add the ones you
                like before you finish your list.
              </p>
            )}
            <dl>
              {(isMyList
                ? TIPS
                : feedback?.priorities?.length
                  ? feedback.priorities.map((x) => [
                      x.label ? x.label[0].toUpperCase() + x.label.slice(1) : "Priority",
                      x.advice,
                    ])
                  : advice.points
              ).map(([title, text]) => (
                <Fragment key={title}>
                  <dt>{title}</dt>
                  <dd>{text}</dd>
                </Fragment>
              ))}
            </dl>
          </div>
          <svg viewBox="0 0 290 84" aria-hidden="true">
            {WHALES.map(([x, y, fill, ink], i) => (
              <g key={x}>
                <path fill={fill} transform={`translate(${x} ${y}) scale(${84 / 932}) translate(-41 -339)`} d={WHALE} />
                <text x={x + 57} y={y + 33} textAnchor="middle" fontSize="18" fontWeight="800" fill={ink}>
                  {i + 1}
                </text>
              </g>
            ))}
          </svg>
        </aside>
      </div>

      {/* on paper: only this table */}
      {isMyList && courseList.length > 0 && (
        <section className={c("sheet")} aria-hidden="true">
          <h2>My course list</h2>
          <p>
            {report.profile.stream}, {report.profile.admission_district}. PodiGuide, {courseList.length}{" "}
            {courseList.length === 1 ? "course" : "courses"} in order of preference. Check each Uni-code in the UGC
            Handbook.
          </p>
          <table>
            <thead>
              <tr>
                <th>No.</th>
                <th className={c("uc")}>Uni-code</th>
                <th>Course</th>
                <th>University</th>
              </tr>
            </thead>
            <tbody>
              {courseList.map((code, i) => {
                const row = courseByCode.get(code);
                return (
                  <tr key={code}>
                    <td>{i + 1}</td>
                    <td className={c("uc num")}>{code}</td>
                    <td>{row?.course_name ?? `Course ${code}`}</td>
                    <td>{row?.university?.replace("Univ.", "University") ?? "—"}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </section>
      )}
    </div>
  );
}

/** The warning on an orange card. */
const RareLine = ({ note }: { note: string }) => (
  <p className={c("nt")}>
    <b className={c("mark")}>Rarely selected:</b> {note}.
  </p>
);

/** How much interest, demand and distance each count in the balanced order. */
function Parts({ parts }: { parts: RankingParts }) {
  const shares = [
    ["Interest", parts.interest, "var(--blue)"],
    ["Demand", parts.cutoff, "var(--lav)"],
    ["Distance", parts.distance, "var(--mustard)"],
  ] as const;
  return (
    <div className={c("pt")}>
      <div aria-hidden="true">
        {shares.map(([name, value, colour]) => (
          <i key={name} style={{ flex: Math.abs(value) || 0.01, background: colour }} />
        ))}
      </div>
      <p>
        {shares.map(([name]) => (
          <span key={name}>{name}</span>
        ))}
      </p>
    </div>
  );
}
