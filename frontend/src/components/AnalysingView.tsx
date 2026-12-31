import { useEffect, useMemo, useRef, useState } from "react";
import type { ProgressEvent, ProgressStep } from "../api/types.ts";
import { cx } from "../styles/tiles/cx.ts";
import page from "../styles/tiles/checking.module.css";
import { ANALYSING_AGENTS } from "../utils/course.ts";
import { PeopleTiles } from "./tiles/PeopleTiles.tsx";

const c = cx(page);

const COLOURS = ["#C9B8F5", "#A4B5FF", "#F2B84B", "var(--lav-2)", "#4F6FE8"];

interface AnalysingViewProps {
  /** The results have arrived. */
  isDone: boolean;
  /** Error message when course generation fails (connection drop, timeout, server error, etc.). */
  error?: string | null;
  /** Live steps from POST /v1/recommendations/stream, in arrival order (empty if the server can't stream). */
  progress: ProgressEvent[];
  onCompleteAnimation: () => void;
  onRetry?: () => void;
  onBackToForm?: () => void;
}

type StepState = "pending" | "running" | "done" | "skipped";

/** Index after the next milestone: runs of Z-score "running" ticks are shown as their latest one. */
function nextMilestone(events: ProgressEvent[], from: number): number {
  let i = from + 1;
  const isTick = (e: ProgressEvent | undefined) => e?.step === "zscore" && e.status === "running";
  if (isTick(events[from])) while (i < events.length && isTick(events[i])) i++;
  return i;
}

export function AnalysingView({
  isDone,
  error = null,
  progress,
  onCompleteAnimation,
  onRetry,
  onBackToForm,
}: AnalysingViewProps) {
  const reduced = useMemo(() => window.matchMedia("(prefers-reduced-motion: reduce)").matches, []);
  // Show the server's steps one by one (at least STEP_MS apart) so a fast run is still readable.
  const [shown, setShown] = useState(0);
  const [slow, setSlow] = useState(false);
  const STEP_MS = reduced ? 40 : 220;

  useEffect(() => {
    if (error || isDone) {
      setSlow(false);
      return;
    }
    const timer = window.setTimeout(() => setSlow(true), 12_000);
    return () => window.clearTimeout(timer);
  }, [error, isDone]);

  useEffect(() => {
    if (progress.length === 0) {
      setShown(0);
      return;
    }
    if (error || shown >= progress.length) return;
    const timer = window.setTimeout(() => setShown((n) => nextMilestone(progress, n)), STEP_MS);
    return () => window.clearTimeout(timer);
  }, [error, shown, progress, STEP_MS]);

  const visible = progress.slice(0, shown);
  const caughtUp = shown >= progress.length;
  const finished = !error && isDone && caughtUp;

  const states = useMemo(() => {
    const map = new Map<ProgressStep, ProgressEvent>();
    for (const e of visible) map.set(e.step, e);
    return map;
  }, [visible]);
  const stateOf = (id: ProgressStep): StepState => {
    if (finished) return states.get(id)?.status === "skipped" ? "skipped" : "done";
    return (states.get(id)?.status as StepState | undefined) ?? "pending";
  };

  // The first step that is neither done nor skipped is "in progress" until the server says otherwise.
  const firstOpen = ANALYSING_AGENTS.find((a) => !["done", "skipped"].includes(stateOf(a.id)));

  // Counter: courses whose rules were checked (126 once eligibility is done), counting up smoothly.
  const eligibility = states.get("eligibility");
  const target = finished || eligibility ? (eligibility?.courses_checked ?? 126) : 0;
  const [count, setCount] = useState(0);
  const countRef = useRef(0);
  useEffect(() => {
    const start = countRef.current;
    if (start === target) return;
    const t0 = performance.now();
    const ms = reduced ? 1 : 600;
    let frame = 0;
    const tick = (now: number) => {
      const p = Math.min(1, (now - t0) / ms);
      const value = Math.round(start + (target - start) * (1 - Math.pow(1 - p, 3)));
      countRef.current = value;
      setCount(value);
      if (p < 1) frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [target, reduced]);

  useEffect(() => {
    if (!finished) return;
    const timer = window.setTimeout(onCompleteAnimation, 450);
    return () => window.clearTimeout(timer);
  }, [finished, onCompleteAnimation]);

  const open = firstOpen ? ANALYSING_AGENTS.indexOf(firstOpen) : ANALYSING_AGENTS.length - 1;
  // the tiles come in with the steps, one group each
  const stage = finished ? ANALYSING_AGENTS.length : open + 1;

  if (error) {
    return (
      <div className={c("page")}>
        <div className={c("lay")}>
          <section className={c("box")}>
            <p className={c("kick")}>Could not load courses</p>
            <h1 className={c("oops")}>
              Something went <em>wrong</em>
            </h1>
            <p className={c("muted msg")} role="alert">
              {error}
            </p>
            <div className={c("row")}>
              {onRetry && (
                <button type="button" className={c("btn")} onClick={onRetry}>
                  Try again
                </button>
              )}
              {onBackToForm && (
                <button type="button" className={c("btn line")} onClick={onBackToForm}>
                  Back to form
                </button>
              )}
            </div>
          </section>
          <div className={c("pic")}>
            <PeopleTiles variant="checking" stage={stage} />
          </div>
        </div>
      </div>
    );
  }

  const zscore = states.get("zscore");
  let message: string = firstOpen?.msg ?? ANALYSING_AGENTS[ANALYSING_AGENTS.length - 1].msg;
  if (finished) {
    message = "Opening your courses…";
  } else if (firstOpen?.id === "zscore" && zscore?.total) {
    message = `Comparing your Z-score with past cut-offs: ${zscore.done ?? 0} of ${zscore.total} courses`;
  }

  return (
    <div className={c("page")}>
      <div className={c("lay")}>
        <section className={c("box")}>
          <p className={c("kick")}>{finished ? "Done" : "Checking"}</p>
          <div className={c("big num")}>{count}</div>
          <p className={c("muted")}>
            courses checked
            {eligibility?.eligible != null && <>, {eligibility.eligible} you can apply for</>}
          </p>
          <ol>
            {ANALYSING_AGENTS.map((agent, i) => {
              const state = stateOf(agent.id);
              const on = state === "running" || (state === "pending" && i === open);
              return (
                <li
                  key={agent.id}
                  className={c(state === "done" ? "done" : state === "skipped" ? "skipped" : on && "on")}
                  style={{ ["--c" as string]: COLOURS[i] }}
                >
                  <i />
                  <b>{agent.k}</b>
                  <small className={c("num")}>
                    {state === "skipped"
                      ? "skipped"
                      : agent.id === "zscore" && zscore?.total && state === "running"
                        ? `${zscore.done ?? 0} of ${zscore.total}`
                        : agent.d}
                  </small>
                </li>
              );
            })}
          </ol>
          <p className={c("msg")} aria-live="polite">
            {message}
          </p>
          {slow && (
            <p className={c("late")} role="status">
              Still working. This is taking longer than usual, because of a slow connection or high demand.
            </p>
          )}
        </section>
        <div className={c("pic")}>
          <PeopleTiles variant="checking" stage={stage} />
        </div>
      </div>
    </div>
  );
}
