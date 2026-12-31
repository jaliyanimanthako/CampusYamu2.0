import { useEffect, useMemo, useRef, useState } from "react";
import type { BandKey, RecommendationReport } from "../api/types.ts";
import { cx } from "../styles/tiles/cx.ts";
import page from "../styles/tiles/courses.module.css";
import { BANDS, bandsIn, cardTint, chanceClass, chanceLabel, fmtMargin, fmtMinutes, NEW_COURSE_NOTE, outsideStream, rareNote } from "../utils/course.ts";
import { keepTabInView } from "../utils/tabs.ts";
import { MoreBelow } from "./tiles/MoreBelow.tsx";
import { AskIcon, Crest, linkTo, TintNote } from "./tiles/parts.tsx";

const c = cx(page);

interface ResultsViewProps {
  report: RecommendationReport;
  courseList: string[];
  onToggleCourse: (uniCode: string) => void;
  onEditResults: () => void;
  onOpenRankings: () => void;
  onNavigate: (hash: string) => void;
}

const FIRST = 12;

export function ResultsView({
  report,
  courseList,
  onToggleCourse,
  onEditResults,
  onOpenRankings,
  onNavigate,
}: ResultsViewProps) {
  const [band, setBand] = useState<BandKey>(
    () => BANDS.find((b) => (report.bands[b.id]?.length ?? 0) > 0)?.id ?? "strong",
  );
  const [query, setQuery] = useState("");
  const [showAll, setShowAll] = useState(false);
  const tabsRef = useRef<HTMLDivElement>(null);
  const allRef = useRef<HTMLDivElement>(null);
  const titleRef = useRef<HTMLHeadingElement>(null);

  const rows = useMemo(() => BANDS.flatMap((b) => report.bands[b.id] ?? []), [report]);
  const counts = report.counts ?? {};
  const profile = report.profile;
  const eligible = (counts.can_apply ?? 0) + (counts.with_conditions ?? 0);
  // University entry needs at least 30 in the Common General Test (UGC handbook); below that no course is open.
  const cgt = profile.common_general_test;
  const cgtTooLow = typeof cgt === "number" && cgt < 30;
  const intake = (rows.find((r) => r.forecast_year)?.forecast_year ?? "2025/2026").replace("_", "/");

  const q = query.trim().toLowerCase();
  const found = q
    ? rows.filter((r) => `${r.course_name} ${r.university} ${r.uni_code}`.toLowerCase().includes(q))
    : (report.bands[band] ?? []);
  const shown = q || showAll ? found : found.slice(0, FIRST);
  const about = q
    ? `${found.length} found in all groups.`
    : `${BANDS.find((b) => b.id === band)?.desc.replace("your district", profile.admission_district)}. Nearest first.`;

  useEffect(() => {
    const pressed = tabsRef.current?.querySelector<HTMLButtonElement>('[aria-pressed="true"]');
    if (tabsRef.current && pressed) keepTabInView(tabsRef.current, pressed);
  }, [band]);

  const goToCourses = () => {
    const calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    // keyboard and screen reader users carry on from the list, not from the button
    titleRef.current?.focus({ preventScroll: true });
    allRef.current?.scrollIntoView({ behavior: calm ? "auto" : "smooth" });
  };

  return (
    <div className={c("page")}>
      <p className={c("kick")}>{intake} intake</p>
      <div className={c("head")}>
        <div>
          <h1>
            {eligible} {eligible === 1 ? "course" : "courses"} <em>you can apply for</em>
          </h1>
          {rows.length > eligible && (
            <p className={c("muted choices")}>
              That’s <b className={c("num")}>{rows.length} choices</b>, because some courses are at more than one university.
            </p>
          )}
        </div>
        <div className={c("row")}>
          {rows.length > 0 && (
            <button type="button" className={c("btn down")} onClick={goToCourses}>
              See my courses <i aria-hidden="true">↓</i>
            </button>
          )}
          <button type="button" className={c("btn line")} onClick={onOpenRankings}>
            Which should I put first? <i aria-hidden="true">→</i>
          </button>
        </div>
      </div>

      <MoreBelow count={q ? 0 : found.length} onGo={goToCourses} />

      {cgtTooLow && (
        <div className={c("banner warn low")} role="status">
          <span className={c("tag band b-reach")}>General Test</span>
          <span>
            You entered <b>{cgt}</b> for the Common General Test. University entry needs at least <b>30</b>, so no
            course is open with this mark. If that was a typo, fix it and search again.
          </span>
          <button type="button" className={c("btn line small push")} onClick={onEditResults}>
            Edit results
          </button>
        </div>
      )}

      <div className={c("find")} ref={allRef}>
        <h2 tabIndex={-1} ref={titleRef}>
          All courses
        </h2>
        <input
          className={c("input")}
          type="search"
          placeholder="Search course or university"
          aria-label="Search course or university"
          value={query}
          onChange={(e) => {
            setQuery(e.target.value);
          }}
        />
      </div>
      <div className={c("row")}>
        <div className={c("tabs")} data-tip="chances" ref={tabsRef}>
          {bandsIn(report).map((b) => (
            <button
              key={b.id}
              type="button"
              aria-pressed={!q && band === b.id}
              onClick={() => {
                setBand(b.id);
                setShowAll(false);
                setQuery("");
              }}
            >
              {b.label} <small>{report.bands[b.id]?.length ?? 0}</small>
            </button>
          ))}
        </div>
        <span className={c("muted sm push from")}>
          From past cut-offs in {profile.admission_district}. Not a guarantee.
        </span>
      </div>
      <div className={c("row about")}>
        <p className={c("muted sm")} role="status">
          {about}
        </p>
        <TintNote
          outside={shown.some((r) => cardTint(r, outsideStream(report, r)) === "other")}
          fresh={shown.some((r) => r.new_course)}
          rare={q ? shown.map((r) => rareNote(report, r)).find(Boolean) : null}
        />
      </div>

      <div className={c("grid")}>
        {shown.length === 0 && <div className={c("box none")}>No courses here.</div>}
        {shown.map((r, i) => {
          const at = courseList.indexOf(r.uni_code);
          const outside = outsideStream(report, r);
          const rare = rareNote(report, r);
          const open = `#/course/${encodeURIComponent(r.uni_code)}`;
          return (
            <article key={r.uni_code} className={c("c rise", chanceClass(r), cardTint(r, outside))} style={{ ["--i" as string]: i % 6 }}>
              <div className={c("in")}>
                <div className={c("hd")}>
                  <Crest university={r.university} />
                  <span className={c("tag band")}>{chanceLabel(r)}</span>
                </div>
                <h3 data-tip={i === 0 ? "open-course" : undefined}>
                  <a {...linkTo(open, onNavigate)}>{r.course_name}</a>
                </h3>
                <p className={c("muted sm")}>
                  {outside && <b>{outside} · </b>}
                  {r.university ?? "University not available"}
                </p>
                <div className={c("z num")}>
                  {rare ? (
                    `${rare[0].toUpperCase()}${rare.slice(1)}. You can still apply, but don’t rely on it.`
                  ) : r.new_course ? (
                    NEW_COURSE_NOTE
                  ) : r.expected_margin == null ? (
                    r.zscore_note || "No cut-off history to compare"
                  ) : (
                    <>
                      <span>Cut-off {r.predicted_cutoff?.toFixed(4) ?? "—"}</span>
                      <b>You {fmtMargin(r.expected_margin)}</b>
                    </>
                  )}
                </div>
                <div className={c("ft")}>
                  <span className={c("muted")}>
                    {[
                      fmtMinutes(r.car_min),
                      r.group === "with_conditions" && "Conditions",
                      r.aptitude_test && "Aptitude test",
                      r.proposed_intake && `${r.proposed_intake} places`,
                    ]
                      .filter(Boolean)
                      .join(" · ")}
                  </span>
                  <a className={c("save ai")} aria-label={`Ask AI about ${r.course_name}, ${r.university}`} {...linkTo(`${open}/ask`, onNavigate)}>
                    <AskIcon />
                    Ask AI
                  </a>
                  <button
                    type="button"
                    className={c("save", at >= 0 && "on")}
                    data-tip={i === 0 ? "save" : undefined}
                    aria-pressed={at >= 0}
                    aria-label={`${r.course_name}, ${r.university}: ${at >= 0 ? `number ${at + 1} in my list` : "add to my list"}`}
                    onClick={() => onToggleCourse(r.uni_code)}
                  >
                    {at < 0 ? "+ My list" : `✓\u00a0 No. ${at + 1}`}
                  </button>
                </div>
              </div>
            </article>
          );
        })}
      </div>
      {shown.length > 0 && !q && (
        <div className={c("row more")}>
          {found.length > shown.length && (
            <button type="button" className={c("btn line")} onClick={() => setShowAll(true)}>
              Show all {found.length}
            </button>
          )}
          <button type="button" className={c("btn")} onClick={onOpenRankings}>
            See them in order <i aria-hidden="true">→</i>
          </button>
        </div>
      )}

      {report.notes && report.notes.length > 0 && (
        <div className={c("muted sm foot")}>
          {report.notes.map((n, i) => (
            <p key={i}>{n}</p>
          ))}
        </div>
      )}
    </div>
  );
}
