import { Fragment } from "react";
import type { RecommendationReport } from "../../api/types.ts";
import { cx } from "../../styles/tiles/cx.ts";
import page from "../../styles/tiles/order.module.css";
import { newCourses } from "../../utils/course.ts";
import { AskIcon, linkTo } from "./parts.tsx";

const c = cx(page);

interface NewCoursesProps {
  report: RecommendationReport;
  courseList: string[];
  onToggleCourse: (uniCode: string) => void;
  onNavigate: (hash: string) => void;
}

/** Above every suggested order: new courses have no cut-off to rank them by, but a student may still want them. */
export function NewCourses({ report, courseList, onToggleCourse, onNavigate }: NewCoursesProps) {
  const { close, others } = newCourses(report);
  if (close.length + others.length === 0) return null;
  const open = (code: string) => `#/course/${encodeURIComponent(code)}`;
  return (
    <section className={c("newc")} aria-label="New courses">
      {close.length > 0 && (
        <>
          <h2>New courses for you</h2>
          <p className={c("muted sm")}>
            {close.length === 1 ? "This course is" : "These courses are"} new this year and close to your interests, so
            worth a look! There are no past cut-offs yet. Want to know more? Ask AI.
          </p>
          {close.map((r) => {
            const at = courseList.indexOf(r.uni_code);
            return (
              <article key={r.uni_code} className={c("r fresh b-new")}>
                <div className={c("pos")}>New</div>
                <div>
                  <h3>
                    <a {...linkTo(open(r.uni_code), onNavigate)}>{r.course_name}</a>
                  </h3>
                  <p className={c("t")}>{r.university}</p>
                  <p className={c("nt")}>Suggested because it’s close to your interests.</p>
                </div>
                <div className={c("end two")}>
                  <a className={c("save ask")} aria-label={`Ask AI about ${r.course_name}`} {...linkTo(`${open(r.uni_code)}/ask`, onNavigate)}>
                    <AskIcon />
                    Ask AI
                  </a>
                  <button
                    type="button"
                    className={c("save", at >= 0 && "on")}
                    aria-pressed={at >= 0}
                    aria-label={`${r.course_name}: ${at >= 0 ? `number ${at + 1} in my list` : "add to my list"}`}
                    onClick={() => onToggleCourse(r.uni_code)}
                  >
                    {at < 0 ? "+ My list" : `✓\u00a0 No. ${at + 1}`}
                  </button>
                </div>
              </article>
            );
          })}
        </>
      )}
      {others.length > 0 && (
        <p className={c("muted sm")}>
          {others.length} {close.length > 0 && "more "}new {others.length === 1 ? "course" : "courses"} this year:{" "}
          {others.map((r, i) => (
            <Fragment key={r.uni_code}>
              {i > 0 && ", "}
              <a {...linkTo(open(r.uni_code), onNavigate)}>
                {r.course_name} ({r.university ?? r.uni_code})
              </a>
            </Fragment>
          ))}
          .
        </p>
      )}
    </section>
  );
}
