import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import ReactMarkdown from "react-markdown";
import {
  deleteMyChat,
  getCareerOutlook,
  getMyChatHistory,
  postChat,
  postChatStream,
  StreamUnsupportedError,
} from "../api/client.ts";
import type {
  CareerStatus,
  ChatSource,
  ChatTurn,
  CourseRow,
  RecommendationReport,
  Usage,
} from "../api/types.ts";
import { hasLocalAccountToken, isAuthEnabled } from "../auth/supabase.ts";
import { cx } from "../styles/tiles/cx.ts";
import page from "../styles/tiles/course.module.css";
import { chanceClass, chanceLabel, fmtMargin, fmtMinutes, NEW_COURSE_NOTE, rareNote, sanitizeDisplayText } from "../utils/course.ts";
import { Crest } from "./tiles/parts.tsx";
import { ResearchRing } from "./tiles/ResearchRing.tsx";

const c = cx(page);

interface CourseDetailViewProps {
  report: RecommendationReport;
  course: CourseRow;
  /** Opened with "Ask AI": the page starts at the chat. */
  startAtChat?: boolean;
  inListIndex: number;
  onToggleCourse: (uniCode: string) => void;
  chatUsage: Usage | null;
  onUpdateChatUsage: (usage: Usage) => void;
  onBack: () => void;
  onOpenRankings: () => void;
  onToast: (msg: string) => void;
  /** Signed-in student's first name from GET /v1/me; null for guests or before it loads. */
  firstName?: string | null;
}

interface UiMessage {
  role: "user" | "assistant";
  content: string;
  sources?: ChatSource[];
  refused?: boolean;
}

const SUGGESTED_QUESTIONS = [
  "What are my chances?",
  "Is there an aptitude test?",
  "How far is it from home?",
  "Research careers for this course",
];

const isNumber = (v: unknown): v is number => typeof v === "number" && !Number.isNaN(v);

/** Past cut-offs year by year, the estimate for this intake with its margin, and the student's own line across. */
function CutoffChart({ course, z, district }: { course: CourseRow; z?: number | null; district: string }) {
  const cut = course.predicted_cutoff;
  if (!isNumber(cut)) {
    return <p className={c("muted gone")}>{course.zscore_note || "No past cut-offs to compare."}</p>;
  }
  const unc = course.uncertainty ?? 0;
  const points = [
    ...(course.cutoff_history ?? []).flatMap((h) =>
      isNumber(h.cutoff) ? [{ year: h.academic_year.replace(/^20(\d\d)[_/]20/, "$1/"), v: h.cutoff }] : [],
    ),
    { year: "Estimate", v: cut },
  ];
  const last = points.length - 1;
  const W = 640;
  const H = 290;
  const all = [...points.map((p) => p.v), cut + unc, cut - unc, ...(isNumber(z) ? [z] : [])];
  const lo = Math.min(...all) - 0.12;
  const hi = Math.max(...all) + 0.14;
  const X = (i: number) => 46 + i * ((W - 200) / Math.max(1, last));
  const Y = (v: number) => 24 + ((hi - v) / (hi - lo)) * (H - 76);
  // a number goes above its dot when the dot is higher than its neighbours, otherwise below
  const above = (i: number) => {
    const near = [points[i - 1], i + 1 < last ? points[i + 1] : undefined].flatMap((p) => (p ? [p.v] : []));
    return near.length > 0 && points[i].v > near.reduce((sum, v) => sum + v, 0) / near.length;
  };
  return (
    <>
      <svg
        className={c("ch num")}
        viewBox={`0 0 ${W} ${H}`}
        role="img"
        aria-label={`Cut-offs by year: ${points.map((p) => `${p.year} ${p.v.toFixed(4)}`).join(", ")}.${isNumber(z) ? ` Your Z-score is ${z.toFixed(4)}.` : ""}`}
      >
        {isNumber(z) && (
          <>
            <path d={`M0 ${Y(z)}H${W - 98}`} stroke="var(--accent)" strokeWidth="3" strokeDasharray="10 8" />
            <rect x={W - 96} y={Y(z) - 16} width="96" height="32" rx="16" fill="var(--primary)" />
            <text x={W - 48} y={Y(z) + 5} textAnchor="middle" fontSize="14" fontWeight="700" fill="var(--on-primary)">
              You {z.toFixed(2)}
            </text>
          </>
        )}
        <path
          d={`M${X(last)} ${Y(cut + unc)}V${Y(cut - unc)}`}
          stroke="var(--mustard)"
          strokeWidth="14"
          strokeLinecap="round"
          opacity=".35"
        />
        <polyline
          points={points
            .slice(0, -1)
            .map((p, i) => `${X(i)},${Y(p.v)}`)
            .join(" ")}
          fill="none"
          stroke="var(--blue)"
          strokeWidth="3"
          strokeLinejoin="round"
        />
        {points.map((p, i) => (
          <g key={p.year}>
            <circle
              cx={X(i)}
              cy={Y(p.v)}
              r="8"
              fill={i === last ? "var(--mustard)" : "var(--blue)"}
              stroke="var(--surface)"
              strokeWidth="3"
            />
            <text
              x={i === last ? X(i) + 15 : X(i)}
              y={Y(p.v) + (i === last ? 5 : above(i) ? -16 : 28)}
              textAnchor={i === last ? "start" : "middle"}
              fontSize="13"
              fill="var(--ink)"
              stroke="var(--surface)"
              strokeWidth="5"
              paintOrder="stroke"
            >
              {p.v.toFixed(2)}
            </text>
            <text x={X(i)} y={H - 6} textAnchor="middle" fontSize="12.5" fill="var(--muted)">
              {p.year}
            </text>
          </g>
        ))}
      </svg>
      <p className={c("muted sm under")}>
        The estimate for {district} is {cut.toFixed(4)}, give or take {unc.toFixed(2)}.
        {course.years_compared ? ` You met the cut-off in ${course.years_met ?? 0} of ${course.years_compared} past ${course.years_compared === 1 ? "year" : "years"}.` : ""}{" "}
        This is guidance, not a guarantee.
      </p>
    </>
  );
}

/** Two bars measured from zero; the dashed line carries the cut-off's height across to the student's bar. */
function Bars({ z, cut, district }: { z?: number | null; cut?: number | null; district: string }) {
  if (!isNumber(z)) return null;
  if (!isNumber(cut)) {
    return (
      <div className={c("bars")}>
        <div className={c("you")} style={{ height: "100%" }}>
          <span>Your Z-score</span>
          <b>{z.toFixed(4)}</b>
        </div>
      </div>
    );
  }
  const floor = Math.min(0, z, cut);
  const height = (v: number) => ((v - floor) / (Math.max(z, cut) - floor || 1)) * 100;
  return (
    <div className={c("bars")}>
      <div className={c("you")} style={{ height: `${height(z)}%` }}>
        <span>You</span>
        <b>{z.toFixed(4)}</b>
      </div>
      <div className={c("cut")} style={{ height: `${height(cut)}%` }}>
        <span>Cut-off, {district}</span>
        <b>{cut.toFixed(4)}</b>
      </div>
      {height(cut) > 40 && height(z) > height(cut) && <i style={{ bottom: `calc(${height(cut)}% - 3px)` }} />}
    </div>
  );
}

const Typing = () => (
  <span className={c("dots")}>
    <i />
    <i />
    <i />
  </span>
);

function AnswerWithCitations({ text }: { text: string }) {
  // "[S1]" and "[W, D]"; X1S is the handbook section of a course this one is compared with
  const withCiteLinks = text.replace(/\[((?:X\d[A-Z]|[A-Z])\d*(?:\s*[,;]\s*(?:X\d[A-Z]|[A-Z])\d*)*)\]/g, (_, ids: string) =>
    ids.split(/\s*[,;]\s*/).map((id) => `[${id}](#cite-${id})`).join(" "),
  );
  return (
    <div className={c("md")}>
      <ReactMarkdown
        components={{
          a: ({ href, children }) =>
            href?.startsWith("#cite-") ? (
              <span className={c("cite")}>{children}</span>
            ) : (
              <a href={href} target="_blank" rel="noreferrer">
                {children}
              </a>
            ),
        }}
      >
        {withCiteLinks}
      </ReactMarkdown>
    </div>
  );
}

export function CourseDetailView({
  report,
  course,
  startAtChat = false,
  inListIndex,
  onToggleCourse,
  chatUsage,
  onUpdateChatUsage,
  onBack,
  onOpenRankings,
  onToast,
  firstName = null,
}: CourseDetailViewProps) {
  const authOn = isAuthEnabled() || hasLocalAccountToken();
  const queryClient = useQueryClient();
  const [localMessages, setLocalMessages] = useState<UiMessage[]>([]);
  /** The answer while it is still being written (POST /v1/chat/stream); null when not streaming. */
  const [streamingText, setStreamingText] = useState<string | null>(null);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [career, setCareer] = useState<CareerStatus | null>(null);
  const [sawRunning, setSawRunning] = useState("");
  /** The research just finished: its answer, written by the server, still has to be read into the chat. */
  const [fetchAnswer, setFetchAnswer] = useState(false);
  /** It finished, but no answer was added to the chat: only then does the circle say that it is ready. */
  const [unanswered, setUnanswered] = useState(false);
  const bodyRef = useRef<HTMLDivElement>(null);
  const chatRef = useRef<HTMLElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const movedRef = useRef(false);
  const prevJobStateRef = useRef<string | undefined>(undefined);

  const block = report.course_details?.[course.course_code]?.blocks?.[course.details_block ?? 0];
  const z = report.profile.z_score;
  const district = report.profile.admission_district;
  const margin = course.expected_margin;
  // the text starts with the same title and numbers the page already shows
  const rules = block?.text ? sanitizeDisplayText(block.text).replace(/^#+ .*\n+/, "") : "";

  const { data: savedHistory, isLoading: isLoadingHistory } = useQuery({
    queryKey: ["chatHistory", course.uni_code],
    queryFn: async () => {
      try {
        const hist = await getMyChatHistory(course.uni_code);
        return hist.messages.map<UiMessage>((m) => ({
          role: m.role,
          content: m.content,
          sources: m.sources,
        }));
      } catch {
        return [] as UiMessage[];
      }
    },
    enabled: authOn,
    staleTime: 30_000,
  });

  const messages = authOn ? (savedHistory ?? []) : localMessages;
  const showHistoryLoading = authOn && isLoadingHistory;

  useEffect(() => {
    let active = true;
    prevJobStateRef.current = undefined;
    setLocalMessages([]);
    setCareer(null);
    setFetchAnswer(false);
    setUnanswered(false);
    getCareerOutlook(course.course_name)
      .then((res) => {
        if (active) setCareer(res);
      })
      .catch(() => {});

    return () => {
      active = false;
    };
  }, [course.uni_code, course.course_name]);

  useEffect(() => {
    if (career?.job?.state !== "running") return;
    let active = true;
    const interval = window.setInterval(() => {
      getCareerOutlook(course.course_name)
        .then((next) => {
          if (active) setCareer(next);
        })
        .catch(() => {});
    }, 2200);
    return () => {
      active = false;
      window.clearInterval(interval);
    };
  }, [career?.job?.state, course.course_name]);

  useEffect(() => {
    const nextState = career?.job?.state;
    if (nextState === "running") {
      setSawRunning(course.uni_code);
      setUnanswered(false);
    }
    if (prevJobStateRef.current === "running" && nextState === "done") {
      if (authOn) setFetchAnswer(true);
      else setUnanswered(true);
    }
    prevJobStateRef.current = nextState;
  }, [career?.job?.state, course.uni_code, authOn]);

  // the server adds the answer to the saved chat by itself; not while another answer is being written
  useEffect(() => {
    if (!fetchAnswer || busy || !authOn) return;
    let active = true;
    getMyChatHistory(course.uni_code)
      .then(({ messages: saved }) => {
        if (!active) return;
        setFetchAnswer(false);
        // it is the only kind of answer that follows an answer, with no question between them
        const found = saved.filter((m, i) => m.role === "assistant" && saved[i - 1]?.role === "assistant").at(-1);
        if (!found) {
          setUnanswered(true);
          return;
        }
        queryClient.setQueryData<UiMessage[]>(["chatHistory", course.uni_code], (prev = []) =>
          prev.some((m) => m.role === "assistant" && m.content === found.content)
            ? prev
            : [...prev, { role: "assistant", content: found.content, sources: found.sources }],
        );
      })
      .catch(() => {
        if (!active) return;
        setFetchAnswer(false);
        setUnanswered(true);
      });
    return () => {
      active = false;
    };
  }, [fetchAnswer, busy, authOn, course.uni_code, queryClient]);

  useEffect(() => {
    const el = bodyRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [messages, busy, streamingText]);

  useEffect(() => {
    if (!startAtChat) return;
    movedRef.current = false;
    // on a phone the keyboard would cover the ready-made questions, so there the student taps the box
    if (window.matchMedia("(pointer: fine)").matches) inputRef.current?.focus({ preventScroll: true });
    const moved = () => {
      movedRef.current = true;
    };
    const signs = ["wheel", "touchstart", "pointerdown", "keydown"] as const;
    signs.forEach((name) => window.addEventListener(name, moved, { passive: true }));
    return () => signs.forEach((name) => window.removeEventListener(name, moved));
  }, [startAtChat, course.uni_code]);

  // again when the career part arrives: on a phone it sits above the chat and pushes it down
  const careerLoaded = career !== null;
  useEffect(() => {
    if (startAtChat && !movedRef.current) chatRef.current?.scrollIntoView({ block: "start", behavior: "instant" });
  }, [startAtChat, course.uni_code, careerLoaded]);

  const askQuestion = async (questionText: string) => {
    const q = questionText.trim();
    if (!q || busy) return;
    if (career?.job?.state !== "running") {
      setSawRunning("");                      // how the last research ended has been read
      setUnanswered(false);
    }
    setBusy(true);
    setInput("");

    const priorHistory: ChatTurn[] = messages.map((m) => ({
      role: m.role,
      content: m.content,
    }));

    const appendMessage = (msg: UiMessage) => {
      if (authOn) {
        queryClient.setQueryData<UiMessage[]>(
          ["chatHistory", course.uni_code],
          (prev = []) => [...prev, msg],
        );
      } else {
        setLocalMessages((prev) => [...prev, msg]);
      }
    };

    appendMessage({ role: "user", content: q });

    const request = authOn
      ? { uni_code: course.uni_code, question: q, student: {}, history: [] }
      : {
          question: q,
          course: course as unknown as { course_code: string; course_name: string },
          student: {
            stream: report.profile.stream,
            al_results: report.profile.al_results,
            z_score: report.profile.z_score,
            admission_district: report.profile.admission_district,
            home: report.origin?.town ?? report.origin?.ds_division ?? report.profile.home,
          },
          history: priorHistory,
        };

    try {
      let res;
      try {
        // the answer appears as it is written; the final response replaces it (with its sources)
        res = await postChatStream(request, (piece) => setStreamingText((prev) => (prev ?? "") + piece));
      } catch (err) {
        if (!(err instanceof StreamUnsupportedError)) throw err;
        res = await postChat(request);                                  // older backend: no streaming
      }
      appendMessage({
        role: "assistant",
        content: res.answer,
        sources: res.sources,
        refused: res.status === "out_of_scope",
      });
      if (res.usage) onUpdateChatUsage(res.usage);
      if (res.career) setCareer(res.career);
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Something went wrong. Try again.";
      appendMessage({ role: "assistant", content: msg, refused: true });
    } finally {
      setStreamingText(null);
      setBusy(false);
    }
  };

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    void askQuestion(input);
  };

  const handleKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      void askQuestion(input);
    }
  };

  const handleClear = async () => {
    if (authOn) {
      await deleteMyChat(course.uni_code).catch(() => {});
      queryClient.setQueryData<UiMessage[]>(["chatHistory", course.uni_code], []);
    } else {
      setLocalMessages([]);
    }
    onToast("Chat cleared");
  };

  const job = career?.job;
  const rare = rareNote(report, course);
  // the same course at another university can be the one being researched. When it ends the circle goes, as the answer
  // is in the chat; it stays, until the next question, only when there is no answer or the research failed
  const mine = !job?.uni_code || job.uni_code === course.uni_code;
  const ring = job && mine && (job.state === "running" || (sawRunning === course.uni_code && (job.state === "failed" || unanswered)))
      ? job.state
      : null;

  return (
    <div className={c("page")}>
      <a
        className={c("back")}
        href="/#/results"
        onClick={(e) => {
          if (e.metaKey || e.ctrlKey || e.shiftKey) return;
          e.preventDefault();
          onBack();
        }}
      >
        ← Back
      </a>
      <section className={c("hero", chanceClass(course))}>
        <div className={c("l")}>
          <div className={c("row")}>
            <Crest university={course.university} />
            <span className={c("tag")}>
              {chanceLabel(course)}
              {course.band === "no_history" || course.band === "rarely_selected" ? "" : " chance"}
            </span>
            <span className={c("tag o")}>{course.uni_code}</span>
            {course.group === "with_conditions" && <span className={c("tag o")}>Conditions</span>}
            {course.aptitude_test && <span className={c("tag o")}>Aptitude test</span>}
            {course.same_district && <span className={c("tag o")}>Your district</span>}
          </div>
          <h1>{course.course_name}</h1>
          <p className={c("where")}>
            {course.university ?? "University not available"}
            {course.site ? `, ${course.site}` : ""}
          </p>
          <div className={c("f num")}>
            <div>
              <small>By car</small>
              <b>{fmtMinutes(course.car_min)}</b>
            </div>
            <div>
              <small>By bus</small>
              <b>{fmtMinutes(course.bus_min_est)}</b>
            </div>
            <div>
              <small>Places</small>
              <b>{course.proposed_intake ?? "—"}</b>
            </div>
            <div>
              <small>Years met</small>
              <b>
                {course.years_met ?? "—"} / {course.years_compared ?? "—"}
              </b>
            </div>
          </div>
          <div className={c("row")}>
            <button
              type="button"
              className={c("btn")}
              aria-pressed={inListIndex >= 0}
              onClick={() => onToggleCourse(course.uni_code)}
            >
              {inListIndex >= 0 ? `✓ In my list, no. ${inListIndex + 1}` : "+ Add to my list"}
            </button>
            <button type="button" className={c("btn line")} onClick={onOpenRankings}>
              Which should I put first? <i aria-hidden="true">→</i>
            </button>
          </div>
        </div>
        <div className={c("r num")}>
          {isNumber(margin) ? (
            <div>
              <b className={c("gap")}>{fmtMargin(margin)}</b>
              <p>{margin >= 0 ? "above" : "below"} the estimated cut-off</p>
            </div>
          ) : (
            <p>
              {rare
                ? `${rare[0].toUpperCase()}${rare.slice(1)}. You can still apply, but don’t rely on it.`
                : course.new_course
                ? NEW_COURSE_NOTE
                : isNumber(z)
                ? "No past cut-offs to compare for this course."
                : "Add your Z-score to see how close you are to the cut-off."}
            </p>
          )}
          <Bars z={z} cut={course.predicted_cutoff} district={district} />
        </div>
      </section>

      <div className={c("g")}>
        <div>
          <section className={c("box")}>
            <h2>Your Z-score and the cut-off</h2>
            <CutoffChart course={course} z={z} district={district} />
          </section>

          {block && (
            <section className={c("box")}>
              <div className={c("row")}>
                <h2>From the handbook</h2>
                {block.citation && <span className={c("tag push")}>{sanitizeDisplayText(block.citation)}</span>}
              </div>
              <div className={c("deg")}>
                {[...(block.degree_programmes ?? []), ...(block.duration ?? []), ...(block.medium ?? [])].map((d) => (
                  <span key={d} className={c("tag out")}>
                    {sanitizeDisplayText(d)}
                  </span>
                ))}
              </div>
              {rules && (
                <details>
                  <summary>Read the entry rules</summary>
                  <div className={c("bk")}>
                    <ReactMarkdown>{rules}</ReactMarkdown>
                  </div>
                </details>
              )}
            </section>
          )}
        </div>

        <aside ref={chatRef} className={c("box chat")} aria-label="Ask about this course">
          <div className={c("h")}>
            <img src="/brand/logo-whales.svg" alt="" />
            <div>
              <b>Ask about this course</b>
              <p className={c("sm muted")}>Answers from the handbook and your results</p>
            </div>
          </div>

          <div className={c("log")} ref={bodyRef} aria-live="polite">
            <div className={c("m")}>
              {firstName ? `Hi ${firstName}! ` : "Hi! "}Ask me anything about {course.course_name}: entry rules, your
              chances, the journey, or careers.
            </div>
            {showHistoryLoading && (
              <div className={c("m")}>
                <Typing /> <span className={c("muted sm")}>Loading previous messages…</span>
              </div>
            )}
            {messages.map((m, idx) =>
              m.role === "user" ? (
                <div key={idx} className={c("m u")}>
                  {m.content}
                </div>
              ) : (
                <div key={idx} className={c("m", m.refused && "no")}>
                  <AnswerWithCitations text={sanitizeDisplayText(m.content)} />
                  {m.sources?.map((src, i) => (
                    <span key={i} className={c("src")}>
                      {src.id} {sanitizeDisplayText(src.citation || src.title || src.kind)}
                    </span>
                  ))}
                </div>
              ),
            )}
            {busy && (
              <div className={c("m")}>
                {streamingText ? <AnswerWithCitations text={sanitizeDisplayText(streamingText)} /> : <Typing />}
              </div>
            )}
          </div>

          {ring && <ResearchRing state={ring} progress={job?.progress ?? 0} />}

          {messages.length === 0 && !busy && !showHistoryLoading && (
            <div className={c("ask chips")}>
              {SUGGESTED_QUESTIONS.map((q) => (
                <button key={q} type="button" onClick={() => void askQuestion(q)}>
                  {q}
                </button>
              ))}
            </div>
          )}

          <form className={c("w")} data-tip="chat" onSubmit={handleSubmit}>
            <textarea
              ref={inputRef}
              className={c("input")}
              rows={1}
              maxLength={1000}
              placeholder="Ask a question…"
              aria-label="Your question"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={handleKeyDown}
            />
            <button type="submit" className={c("btn")} aria-label="Send" disabled={busy || !input.trim()}>
              <i aria-hidden="true">→</i>
            </button>
          </form>
          <div className={c("ft")}>
            <span className={c("num")}>
              {chatUsage && chatUsage.limit > 0
                ? `${chatUsage.used} of ${chatUsage.limit} questions used today`
                : "Answers show their sources"}
            </span>
            {messages.length > 0 && (
              <button type="button" className={c("plain")} disabled={busy} onClick={() => void handleClear()}>
                Clear chat
              </button>
            )}
          </div>
        </aside>
      </div>
    </div>
  );
}
