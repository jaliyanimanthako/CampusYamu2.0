import page from "../../styles/tiles/course.module.css";
import { cx } from "../../styles/tiles/cx.ts";

const c = cx(page);
const R = 19;
const LENGTH = 2 * Math.PI * R;

export type ResearchState = "running" | "done" | "failed";

const TEXT: Record<ResearchState, [string, string]> = {
  running: ["Researching this course on the web", "Usually 2–3 minutes. The answer will appear here."],
  done: ["Research ready", "Ask me about the modules, training or careers."],
  failed: ["The research didn’t finish", "It didn’t use up a daily try. Ask me to start it again."],
};

/** The web research as a circle that fills; `progress` (0-100) is the server's estimate. */
export function ResearchRing({ state, progress }: { state: ResearchState; progress: number }) {
  const value = state === "done" ? 100 : Math.min(100, Math.max(3, progress));
  const [title, line] = TEXT[state];
  return (
    <div className={c("job")}>
      <svg
        className={c("ring", state === "failed" && "off")}
        viewBox="0 0 46 46"
        role="progressbar"
        aria-label={title}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={Math.round(value)}
      >
        <circle cx="23" cy="23" r={R} />
        <circle cx="23" cy="23" r={R} strokeDasharray={LENGTH} strokeDashoffset={LENGTH * (1 - value / 100)} />
        {state === "done" && <path d="M15.5 23.5l5 5 10-11" />}
        {state === "failed" && <path d="M23 15v10M23 30.5v.5" />}
      </svg>
      <span role="status">
        <b>{title}</b>
        <small>{line}</small>
      </span>
    </div>
  );
}
