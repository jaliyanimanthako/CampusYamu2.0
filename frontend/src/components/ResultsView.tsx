import { useEffect, useMemo, useRef, useState } from "react";
import type { BandKey, CourseRow, RecommendationReport } from "../api/types.ts";
import { cx } from "../styles/tiles/cx.ts";
import page from "../styles/tiles/courses.module.css";
import { bandLabel, BANDS, fmtMargin, fmtMinutes, outsideStream } from "../utils/course.ts";
import { keepTabInView } from "../utils/tabs.ts";
import { Crest, linkTo, TintNote } from "./tiles/parts.tsx";

const c = cx(page);

interface ResultsViewProps {
  report: RecommendationReport;
  courseList: string[];
  onToggleCourse: (uniCode: string) => void;
  onEditResults: () => void;
  onOpenRankings: () => void;
  onOpenCourse: (uniCode: string) => void;
}

const FIRST = 12;

export function ResultsView({
  report,
  courseList,
  onToggleCourse,
  onEditResults,
  onOpenRankings,
  onOpenCourse,
}: ResultsViewProps) {
  const [band, setBand] = useState<BandKey>(
    () => BANDS.find((b) => (report.bands[b.id]?.length ?? 0) > 0)?.id ?? "strong",
  );
  const [stat, setStat] = useState<number | null>(null);
  const [query, setQuery] = useState("");
  const [showAll, setShowAll] = useState(false);
  const tabsRef = useRef<HTMLDivElement>(null);
  const allRef = useRef<HTMLDivElement>(null);

  const rows = useMemo(() => BANDS.flatMap((b) => report.bands[b.id] ?? []), [report]);
  const counts = report.counts ?? {};
  const profile = report.profile;
  const town = report.origin?.town || report.origin?.ds_division || profile.home;
  const eligible = (counts.can_apply ?? 0) + (counts.with_conditions ?? 0);
  // University entry needs at least 30 in the Common General Test (UGC handbook); below that no course is open.
  const cgt = profile.common_general_test;
  const cgtTooLow = typeof cgt === "number" && cgt < 30;
  const intake = (rows.find((r) => r.forecast_year)?.forecast_year ?? "2025/2026").replace("_", "/");

  // the four numbers; choosing one shows exactly those courses
  const stats: { label: string; colour: string; desc: string; rows: CourseRow[] }[] = [
    {
      label: "Strong chance",
      colour: "lav",
      desc: "Your Z-score has cleared the cut-off in past years",
      rows: rows.filter((r) => r.band === "strong"),
    },
    {
      label: "Competitive or reach",
      colour: "blue-ink",
      desc: "Close to the cut-off, or somewhat below it",
      rows: rows.filter((r) => r.band === "competitive" || r.band === "reach"),
    },
    {
      label: "Within 45 min by car",
      colour: "blue",
      desc: `Up to 45 minutes from ${town ?? "home"} by car`,
      rows: rows.filter((r) => r.car_min != null && r.car_min <= 45),
    },
    {
      label: "With conditions",
      colour: "mustard",
      desc: "You can apply, but there is something extra to check",
      rows: rows.filter((r) => r.group === "with_conditions"),
    },
  ];

  const q = query.trim().toLowerCase();
  const found = q
    ? rows.filter((r) => `${r.course_name} ${r.university} ${r.uni_code}`.toLowerCase().includes(q))
    : stat != null
      ? stats[stat].rows
      : (report.bands[band] ?? []);
  const shown = q || showAll ? found : found.slice(0, FIRST);
  const about = q
    ? `${found.length} found in all groups.`
    : stat != null
      ? `${stats[stat].label}: ${found.length} ${found.length === 1 ? "course" : "courses"}. ${stats[stat].desc}.`
      : `${BANDS.find((b) => b.id === band)?.desc}. Nearest first.`;

  useEffect(() => {
    const pressed = tabsRef.current?.querySelector<HTMLButtonElement>('[aria-pressed="true"]');
    if (tabsRef.current && pressed) keepTabInView(tabsRef.current, pressed);
  }, [band, stat]);

  return (
    <div className={c("page")}>
      <div className={c("head")}>
        <div>
          <p className={c("kick")}>{intake} intake</p>
          <h1>
            {eligible} {eligible === 1 ? "course" : "courses"}
            <br />
            <em>you can apply for</em>
          </h1>
          <div className={c("facts")}>
            <span className={c("tag")}>{profile.stream}</span>
            <span className={c("tag")}>
              {profile.al_results
                .map(([sub, g]) => `${sub.replace("Combined Mathematics", "C. Maths")} ${g}`)
                .join(", ")}
            </span>
            {profile.z_score != null && (
              <span className={c("tag num")}>Z {Number(profile.z_score).toFixed(4)}</span>
            )}
            <span className={c("tag")}>
              {[town, profile.admission_district].filter(Boolean).join(", ")}
            </span>
          </div>
        </div>
        <div className={c("row")}>
          <button type="button" className={c("btn line")} onClick={onEditResults}>
            Edit results
          </button>
          <button type="button" className={c("btn")} onClick={onOpenRankings}>
            Ranked order <i aria-hidden="true">→</i>
          </button>
        </div>
      </div>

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

      <section className={c("stats")} aria-label="Summary">
        {stats.map((s, i) => (
          <button
            key={s.label}
            type="button"
            className={c("stat rise")}
            aria-pressed={!q && stat === i}
            style={{ ["--c" as string]: `var(--${s.colour})`, ["--i" as string]: i }}
            onClick={() => {
              setStat(i);
              setShowAll(false);
              setQuery("");
              const calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
              allRef.current?.scrollIntoView({ behavior: calm ? "auto" : "smooth" });
            }}
          >
            <span>{s.label}</span>
            <b className={c("num")}>
              {s.rows.length}
              <small>of {rows.length}</small>
            </b>
            <i aria-hidden="true">
              <svg viewBox="0 0 46 46">
                <circle cx="23" cy="23" r="20" />
                {s.rows.length > 0 && (
                  <circle
                    cx="23"
                    cy="23"
                    r="20"
                    pathLength={100}
                    strokeDasharray={`${(s.rows.length / rows.length) * 100} 100`}
                  />
                )}
              </svg>
              ↓
            </i>
          </button>
        ))}
      </section>

      <section className={c("box")}>
        <div className={c("row")}>
          <h3>Chance of admission</h3>
          <span className={c("muted sm push")}>
            From past cut-offs in {profile.admission_district}. Not a guarantee.
          </span>
        </div>
        <div className={c("dist")} aria-hidden="true">
          {BANDS.filter((b) => report.bands[b.id]?.length).map((b) => (
            <i key={b.id} className={c(`b-${b.id}`)} style={{ flex: report.bands[b.id].length }} />
          ))}
        </div>
        <div className={c("lg")}>
          {BANDS.map((b) => (
            <span key={b.id} className={c(`b-${b.id}`)}>
              <i />
              {b.label} <b className={c("num")}>{report.bands[b.id]?.length ?? 0}</b>
            </span>
          ))}
        </div>
      </section>

      <div className={c("find")} ref={allRef}>
        <h2>All courses</h2>
        <input
          className={c("input")}
          type="search"
          placeholder="Search course or university"
          aria-label="Search course or university"
          value={query}
          onChange={(e) => {
            setStat(null);
            setQuery(e.target.value);
          }}
        />
      </div>
      <div className={c("tabs")} data-tip="chances" ref={tabsRef}>
        {BANDS.map((b) => (
          <button
            key={b.id}
            type="button"
            aria-pressed={!q && stat == null && band === b.id}
            onClick={() => {
              setBand(b.id);
              setStat(null);
              setShowAll(false);
              setQuery("");
            }}
          >
            {b.label} <small>{report.bands[b.id]?.length ?? 0}</small>
          </button>
        ))}
      </div>
      <p className={c("muted sm about")} role="status">
        {about}
      </p>
      {shown.some((r) => outsideStream(report, r)) && <TintNote />}

      <div className={c("grid")}>
        {shown.length === 0 && <div className={c("box none")}>No courses here.</div>}
        {shown.map((r, i) => {
          const at = courseList.indexOf(r.uni_code);
          const outside = outsideStream(report, r);
          return (
            <article key={r.uni_code} className={c("c rise", `b-${r.band}`, outside && "other")} style={{ ["--i" as string]: i % 6 }}>
              <div className={c("in")}>
                <div className={c("hd")}>
                  <Crest university={r.university} />
                  <span className={c("tag band")}>{bandLabel(r.band)}</span>
                </div>
                <h3>
                  <a {...linkTo(`#/course/${encodeURIComponent(r.uni_code)}`, () => onOpenCourse(r.uni_code))}>
                    {r.course_name}
                  </a>
                </h3>
                <p className={c("muted sm")}>
                  {outside && <b>{outside} · </b>}
                  {r.university}
                </p>
                <div className={c("z num")}>
                  {r.expected_margin == null ? (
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
      {found.length > shown.length && (
        <div className={c("more")}>
          <button type="button" className={c("btn line")} onClick={() => setShowAll(true)}>
            Show all {found.length}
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
