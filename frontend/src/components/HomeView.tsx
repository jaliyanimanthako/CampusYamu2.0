import { useEffect, useRef, useState } from "react";
import { isAuthEnabled } from "../auth/supabase.ts";
import { useMockupI18n } from "../i18n/mockupI18n.tsx";
import { ThemeToggleButton } from "../theme/appTheme.tsx";
import { pad2 } from "../utils/course.ts";
import { ArrowRightIcon, BrandMark, FigureImg } from "./BrandMark.tsx";
import { LangMenu } from "./LangMenu.tsx";

interface HomeViewProps {
  onStart: () => void;
}

const LANDING_STATS = [126, 261, 20, 25, 6] as const;
const AREA_IDS = [
  "engineering",
  "architecture",
  "medicine",
  "it",
  "management",
  "agriculture",
  "arts",
  "law",
  "science",
] as const;

type AreaId = (typeof AREA_IDS)[number];

const AREA_STATS: Record<AreaId, [number, number, number, number]> = {
  engineering: [7, 12, 20, 4021],
  architecture: [8, 4, 8, 812],
  medicine: [22, 14, 50, 5187],
  it: [17, 14, 36, 3876],
  management: [17, 16, 33, 8076],
  agriculture: [18, 12, 34, 4250],
  arts: [25, 17, 46, 9925],
  law: [1, 3, 3, 495],
  science: [11, 14, 31, 5695],
};

const AREA_FIGURES: Partial<Record<AreaId, string>> = {
  it: "area-it-hd",
  arts: "hero-drama",
  law: "area-law",
};

const FIELD_TILES: readonly [number | string, "offer" | "uni" | "dist" | "years", string][] = [
  [0, "offer", ""],
  [2, "uni", "navy"],
  [1, "dist", "blue"],
  ["l.places", "years", ""],
];

const STEP_FIGS = ["how-results", "how-checks", "area-engineering", "how-ask"] as const;

const HERO_FIGS: readonly [string, string][] = [
  ["area-engineering", "42%"],
  ["area-medicine", "46%"],
  ["hero-sports", "50%"],
  ["hero-drama", "52%"],
  ["area-it-hd", "50%"],
  ["area-management", "50%"],
];

const SparkIcon = () => (
  <svg width="20" height="20" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
    <path d="M12 2.5l2.1 6.4 6.4 2.1-6.4 2.1L12 19.5l-2.1-6.4L3.5 11l6.4-2.1z" />
  </svg>
);

const CheckIcon = () => (
  <svg
    width="14"
    height="14"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth="2.2"
    strokeLinecap="round"
    strokeLinejoin="round"
    aria-hidden="true"
  >
    <path d="M5 12.5l4.5 4.5L19 7.5" />
  </svg>
);

function StatArt({ kind }: { kind: "offer" | "uni" | "dist" | "years" }) {
  return (
    <svg className={`l-art art-${kind}`} viewBox="0 0 120 120" aria-hidden="true" focusable="false">
      {kind === "offer" && (
        <g transform="rotate(-6 60 62)">
          <rect className="p" x="22" y="16" width="76" height="96" rx="11" />
          <rect className="w" x="30" y="26" width="60" height="78" rx="6" />
          <rect className="n" x="44" y="9" width="32" height="15" rx="6" />
          <circle className="b" cx="41" cy="42" r="5" />
          <rect className="l" x="51" y="39" width="31" height="6" rx="3" />
          <circle className="m" cx="41" cy="62" r="5" />
          <rect className="l" x="51" y="59" width="24" height="6" rx="3" />
          <circle className="b" cx="41" cy="82" r="5" />
          <rect className="l" x="51" y="79" width="28" height="6" rx="3" />
        </g>
      )}
      {kind === "uni" && (
        <>
          <rect className="n" x="59" y="4" width="2.5" height="20" rx="1" />
          <path className="m" d="M61.5 5h15l-4 4.5 4 4.5h-15z" />
          <path className="l" d="M60 22 103 45H17z" />
          <circle className="m" cx="60" cy="36" r="4.5" />
          <rect className="l" x="19" y="46" width="82" height="7" rx="2" />
          <rect className="w" x="26" y="56" width="11" height="36" rx="2" />
          <rect className="w" x="45" y="56" width="11" height="36" rx="2" />
          <rect className="w" x="64" y="56" width="11" height="36" rx="2" />
          <rect className="w" x="83" y="56" width="11" height="36" rx="2" />
          <rect className="l" x="15" y="93" width="90" height="8" rx="2" />
          <rect className="p" x="9" y="102" width="102" height="9" rx="3" />
        </>
      )}
      {kind === "dist" && (
        <>
          <path className="l" d="M12 38 42 28v76l-30 10z" />
          <path className="p" d="M42 28l36 10v76l-36-10z" />
          <path className="l" d="M78 38l30-10v76l-30 10z" />
          <path
            className="s"
            d="M22 98c12-10 22-4 30-14s14-8 20-6"
            fill="none"
            strokeWidth="3.5"
            strokeLinecap="round"
            strokeDasharray="1 7"
          />
          <path
            className="m"
            d="M74 14c-11 0-19 8-19 18.5C55 46 74 64 74 64s19-18 19-31.5C93 22 85 14 74 14z"
          />
          <circle className="w" cx="74" cy="32" r="7" />
        </>
      )}
      {kind === "years" && (
        <>
          <rect className="w" x="14" y="22" width="92" height="86" rx="11" />
          <path className="n" d="M14 33a11 11 0 0 1 11-11h70a11 11 0 0 1 11 11v12H14z" />
          <rect className="l" x="34" y="13" width="7" height="18" rx="3.5" />
          <rect className="l" x="79" y="13" width="7" height="18" rx="3.5" />
          {[0, 1, 2].map((r) =>
            [0, 1, 2, 3].map((c) => (
              <rect
                key={`${r}-${c}`}
                className={r === 2 && c === 2 ? "m" : "l"}
                x={26 + c * 19}
                y={54 + r * 16}
                width="11"
                height="10"
                rx="3"
              />
            )),
          )}
        </>
      )}
    </svg>
  );
}

function StepPreview({
  index,
  t,
  tRaw,
}: {
  index: number;
  t: (k: string, vars?: Record<string, string | number>) => string;
  tRaw: <T = unknown>(k: string) => T;
}) {
  const agents = tRaw<{ k: string; d: string }[]>("agents");
  const bands = tRaw<Record<string, [string, string]>>("bands");

  if (index === 0) {
    return (
      <div className="l-pv">
        <div className="pv-row">
          <span className="pv-k">{t("stream")}</span>
          <span className="chip blue" lang="en">
            Physical Science
          </span>
        </div>
        {(
          [
            ["Combined Mathematics", "A"],
            ["Physics", "B"],
            ["Chemistry", "C"],
          ] as const
        ).map(([sub, grade]) => (
          <div key={sub} className="pv-row pv-sub">
            <span lang="en">{sub}</span>
            <span className="pv-grade">{grade}</span>
          </div>
        ))}
        <div className="pv-row pv-z">
          <span className="pv-k">{t("z")}</span>
          <b className="num">1.5600</b>
        </div>
      </div>
    );
  }
  if (index === 1) {
    return (
      <div className="l-pv">
        <div className="pv-row">
          <span className="pill live">
            <span className="dot" />
            {t("analysing")}
          </span>
          <b className="num pv-big">126</b>
        </div>
        {agents.slice(0, 4).map((a, j) => (
          <div key={a.k} className={`pv-check ${j < 3 ? "done" : ""}`}>
            <span className="pv-tick">{j < 3 ? <CheckIcon /> : null}</span>
            <b>{a.k}</b>
            <span className="faint">{a.d}</span>
          </div>
        ))}
      </div>
    );
  }
  if (index === 2) {
    return (
      <div className="l-pv">
        {(
          [
            ["Engineering", "University of Moratuwa", "strong", 86],
            ["Computer Science", "University of Colombo", "competitive", 58],
            ["Architecture", "University of Moratuwa", "reach", 32],
          ] as const
        ).map(([c, u, b, w]) => (
          <div key={c} className={`pv-course band-${b}`}>
            <div className="pv-row">
              <span className="pv-name">
                <b lang="en">{c}</b>
                <span className="faint" lang="en">
                  {u}
                </span>
              </span>
              <span className="chip">{bands[b]?.[0] ?? b}</span>
            </div>
            <div className="pv-bar">
              <i style={{ width: `${w}%` }} />
            </div>
          </div>
        ))}
      </div>
    );
  }
  return (
    <div className="l-pv pv-chat">
      <div className="msg user">{t("l.demoQ")}</div>
      <div className="msg bot">
        <div className="text" lang="en">
          Yes. Architecture needs a practical aptitude test before selection{" "}
          <span className="cite">S1</span>.
        </div>
      </div>
    </div>
  );
}

export function HomeView({ onStart }: HomeViewProps) {
  const { t, tRaw } = useMockupI18n();
  const authOn = isAuthEnabled();

  const [activeStep, setActiveStep] = useState(0);
  const [stepProgress, setStepProgress] = useState<number[]>([6, 0, 0, 0]);

  const [ringIndex, setRingIndex] = useState(0);
  const [ringRot, setRingRot] = useState(0);
  const [ringStopped, setRingStopped] = useState(false);
  const [ringHover, setRingHover] = useState(false);
  const [ringInView, setRingInView] = useState(false);

  const howRef = useRef<HTMLElement>(null);
  const ringWrapRef = useRef<HTMLDivElement>(null);

  const steps = tRaw<[string, string][]>("l.steps");
  const stepDetails = tRaw<[string, string[]][]>("l.stepDetails");
  const areas = tRaw<Record<string, [string, string]>>("l.areas");
  const statsLabels = tRaw<string[]>("l.stats");
  const trustItems = tRaw<string[]>("l.trust");
  const promises = tRaw<[string, string][]>("l.promises");
  const faqItems = tRaw<[string, string][]>("l.faq");

  const pairHeadline = (key: string) => {
    const [plain, accent] = tRaw<[string, string]>(key);
    return (
      <>
        {plain} <span className="accent">{accent}</span>
      </>
    );
  };

  useEffect(() => {
    const onScroll = () => {
      const el = howRef.current;
      if (!el) return;
      const r = el.getBoundingClientRect();
      const total = Math.max(1, r.height - window.innerHeight);
      const x = Math.min(1, Math.max(0, -r.top / total)) * steps.length;
      const n = Math.min(steps.length - 1, Math.floor(x));
      setActiveStep(n);
      setStepProgress(
        steps.map((_, i) =>
          i < n ? 100 : i === n ? Math.max(6, Math.min(1, x - n) * 100) : 0,
        ),
      );
    };
    window.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("resize", onScroll);
    onScroll();
    return () => {
      window.removeEventListener("scroll", onScroll);
      window.removeEventListener("resize", onScroll);
    };
  }, [steps.length]);

  const selectRingIndex = (nextIdx: number) => {
    const n = AREA_IDS.length;
    let d = (((nextIdx - ringIndex) % n) + n) % n;
    if (d > n / 2) d -= n;
    setRingRot((r) => r - d * (360 / n));
    setRingIndex(nextIdx);
  };

  useEffect(() => {
    const el = ringWrapRef.current;
    if (!el) return;
    const obs = new IntersectionObserver(([e]) => setRingInView(e.isIntersecting), {
      threshold: 0.4,
    });
    obs.observe(el);
    return () => obs.disconnect();
  }, []);

  useEffect(() => {
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (reduced || ringStopped || !ringInView || ringHover) return;
    const timer = window.setInterval(() => {
      selectRingIndex((ringIndex + 1) % AREA_IDS.length);
    }, 3800);
    return () => window.clearInterval(timer);
  });

  const scrollToSection = (id: string) => {
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    document
      .getElementById(id)
      ?.scrollIntoView({ behavior: reduced ? "auto" : "smooth", block: "start" });
  };

  const activeAreaId = AREA_IDS[ringIndex];
  const activeStats = AREA_STATS[activeAreaId];

  return (
    <div className="landing view-enter">
      <div className="wrap">
        <header className="topbar">
          <div className="nav-inner">
            <BrandMark href="#/home" onClick={() => window.scrollTo({ top: 0, behavior: "smooth" })} />
            <nav className="nav">
              <button type="button" onClick={() => scrollToSection("l-how")}>
                {t("l.nav.how")}
              </button>
              <button type="button" onClick={() => scrollToSection("l-areas")}>
                {t("l.nav.areas")}
              </button>
              <button type="button" onClick={() => scrollToSection("l-faq")}>
                {t("l.nav.faq")}
              </button>
            </nav>
            <div className="nav-right">
              <ThemeToggleButton />
              <LangMenu />
              <button type="button" className="btn sm" onClick={onStart}>
                {authOn ? t("signin.btn") : t("l.start")}
              </button>
            </div>
          </div>
        </header>

        <section className="l-hero">
          <div className="l-hero-text">
            <span className="l-kicker reveal">
              <SparkIcon />
              {t("l.kicker")}
            </span>
            <h1 className="reveal" style={{ ["--i" as string]: 1 }}>
              {t("l.h1a")}
              <br />
              <span className="accent">{t("l.h1b")}</span>
            </h1>
            <p className="l-sub reveal" style={{ ["--i" as string]: 2 }}>
              {t("l.sub")}
            </p>
            <div className="l-cta reveal" style={{ ["--i" as string]: 3 }}>
              <button type="button" className="btn" onClick={onStart}>
                {t("l.start")} <ArrowRightIcon />
              </button>
              <button
                type="button"
                className="btn outline"
                onClick={() => scrollToSection("l-how")}
              >
                {t("l.how")}
                <svg
                  width="14"
                  height="14"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.8"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  aria-hidden="true"
                >
                  <path d="M12 5v14M6 13l6 6 6-6" />
                </svg>
              </button>
            </div>
            <ul className="l-trust reveal" style={{ ["--i" as string]: 4 }}>
              {trustItems.map((item) => (
                <li key={item}>
                  <CheckIcon />
                  {item}
                </li>
              ))}
            </ul>
          </div>
          <div className="l-hero-art reveal" style={{ ["--i" as string]: 2 }}>
            <div className="l-mosaic">
              {HERO_FIGS.map(([figName, xPos]) => (
                <div
                  key={figName}
                  className="l-mosaic-cell"
                  style={{ ["--x" as string]: xPos }}
                >
                  <FigureImg name={figName} />
                </div>
              ))}
            </div>
          </div>
        </section>
      </div>

      <section
        className="l-how"
        id="l-how"
        ref={howRef}
        style={{ ["--n" as string]: steps.length }}
      >
        {steps.map((_, k) => (
          <i
            key={k}
            className="l-how-snap"
            style={{ ["--k" as string]: k }}
            aria-hidden="true"
          />
        ))}
        <div className="l-how-pin">
          <div className="wrap">
            <span className="label">{t("l.nav.how")}</span>
            <h2>{pairHeadline("l.howH")}</h2>
            <div className="l-how-grid">
              <div className="l-how-visual">
                <div className="card l-stage">
                  <div className="l-stage-figs">
                    {STEP_FIGS.map((figName, i) => (
                      <div
                        key={figName}
                        className={`l-stage-fig l-stage-separated ${i === 0 ? "l-stage-results" : ""} ${i === activeStep ? "on" : ""}`}
                        data-step={i}
                      >
                        <FigureImg name={figName} darkVariant={false} />
                        <StepPreview index={i} t={t} tRaw={tRaw} />
                      </div>
                    ))}
                  </div>
                  <div className="l-progress">
                    {steps.map((_, i) => (
                      <i key={i} className={i < activeStep ? "done" : i === activeStep ? "on" : ""}>
                        <b style={{ width: `${stepProgress[i] ?? 0}%` }} />
                      </i>
                    ))}
                  </div>
                </div>
              </div>
              <div className="l-how-copy">
                <div className="l-steps">
                  {steps.map(([title, desc], i) => (
                    <article
                      key={title}
                      className={`l-step ${i === activeStep ? "on" : i < activeStep ? "past" : ""}`}
                      aria-hidden={i !== activeStep}
                    >
                      <span className="l-step-n">
                        <span className="rule" />
                        {t("step", { n: pad2(i + 1) })}
                      </span>
                      <h3>{title}</h3>
                      <p>{desc}</p>
                      {stepDetails[i] && (
                        <div className="l-step-detail">
                          <b>{stepDetails[i][0]}</b>
                          <ul>
                            {stepDetails[i][1].map((item) => (
                              <li key={item}>
                                <CheckIcon />
                                <span>{item}</span>
                              </li>
                            ))}
                          </ul>
                        </div>
                      )}
                    </article>
                  ))}
                </div>
                <div className="l-how-action">
                  <button type="button" className="btn" onClick={onStart}>
                    {t("l.start")}
                  </button>
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>

      <section className="l-areas" id="l-areas" aria-labelledby="course-areas-heading">
        <div className="wrap">
          <div className="l-explore reveal">
            <div className="l-explore-head">
              <span className="label">{t("l.nav.areas")}</span>
              <h2 id="course-areas-heading">{pairHeadline("l.exploreH")}</h2>
            </div>

            <div className="l-explore-ring">
              <div
                className="l-ring-wrap"
                ref={ringWrapRef}
                onPointerEnter={() => setRingHover(true)}
                onPointerLeave={() => setRingHover(false)}
              >
                <div
                  className="l-ring"
                  role="group"
                  aria-label={t("l.nav.areas")}
                  style={{ ["--rot" as string]: `${ringRot}deg` }}
                >
                  {AREA_IDS.map((id, i) => {
                    const figName = AREA_FIGURES[id] ?? `area-${id}`;
                    return (
                      <button
                        key={id}
                        type="button"
                        className={`l-ring-tile${i === ringIndex ? " on" : ""}`}
                        style={{ ["--a" as string]: `${i * (360 / AREA_IDS.length)}deg` }}
                        aria-pressed={i === ringIndex}
                        aria-label={areas[id]?.[0] ?? id}
                        title={areas[id]?.[0] ?? id}
                        onClick={() => {
                          setRingStopped(true);
                          selectRingIndex(i);
                        }}
                      >
                        <FigureImg name={figName} lazy />
                      </button>
                    );
                  })}
                </div>

                <article className="l-ring-card" aria-live="polite">
                  <div className="l-ring-fig">
                    {AREA_IDS.map((id, i) => {
                      const figName = AREA_FIGURES[id] ?? `area-${id}`;
                      return (
                        <div key={id} className={`l-ring-slide${i === ringIndex ? " on" : ""}`}>
                          <FigureImg name={figName} lazy />
                        </div>
                      );
                    })}
                  </div>
                  <div className="l-ring-text">
                    <h3>{areas[activeAreaId]?.[0]}</h3>
                    <p>{areas[activeAreaId]?.[1]}</p>
                  </div>
                </article>
              </div>
            </div>

            <div className="l-explore-stats">
              <span className="label">{t("l.inHandbook")}</span>
              <h3 className="l-field-name">{areas[activeAreaId]?.[0]}</h3>
              <ul className="l-field-grid">
                {FIELD_TILES.map(([lab, art, tone], k) => (
                  <li key={art} className={`l-field${tone ? ` t-${tone}` : ""}`}>
                    <b className="num">{activeStats[k].toLocaleString("en")}</b>
                    <span>{typeof lab === "number" ? statsLabels[lab] : t(lab)}</span>
                    <StatArt kind={art} />
                  </li>
                ))}
              </ul>
            </div>

            <p className="l-explore-totals">
              <span className="label">{t("l.statsLabel")}</span>
              {LANDING_STATS.map((n, i) => (
                <span key={i}>
                  <b>{n}</b> {statsLabels[i]}
                </span>
              ))}
            </p>
          </div>
        </div>
      </section>

      <section className="l-chat">
        <div className="wrap l-chat-grid">
          <div>
            <span className="label reveal">{t("l.chatLabel")}</span>
            <h2 className="reveal" style={{ ["--i" as string]: 1 }}>
              {pairHeadline("l.chatH")}
            </h2>
            <p className="l-sub reveal" style={{ ["--i" as string]: 2 }}>
              {t("l.chatP")}
            </p>
            <ul className="l-promises">
              {promises.map(([title, desc], i) => (
                <li key={title} className="reveal" style={{ ["--i" as string]: i + 3 }}>
                  <span className={`glyph g-${["si", "ta", "en"][i]}`}>
                    {i === 0 ? (
                      <CheckIcon />
                    ) : i === 1 ? (
                      <SparkIcon />
                    ) : (
                      <svg
                        width="18"
                        height="18"
                        viewBox="0 0 24 24"
                        fill="none"
                        stroke="currentColor"
                        strokeWidth="1.7"
                        strokeLinecap="round"
                        strokeLinejoin="round"
                      >
                        <path d="M21 12a8 8 0 0 1-11.6 7.1L4 20l1-4.4A8 8 0 1 1 21 12z" />
                      </svg>
                    )}
                  </span>
                  <div>
                    <b>{title}</b>
                    <span>{desc}</span>
                  </div>
                </li>
              ))}
            </ul>
          </div>
          <div className="l-chat-scene reveal" style={{ ["--i" as string]: 2 }}>
            <div className="card l-chat-demo">
              <img
                className="l-chat-companion"
                src="/figures/chat-companion.png"
                width={1155}
                height={1362}
                alt=""
                aria-hidden="true"
                loading="lazy"
                decoding="async"
              />
              <div className="chat-head">
                <span className="bot-av">
                  <SparkIcon />
                </span>
                <div>
                  <b style={{ fontWeight: 600 }}>{t("chat.title")}</b>
                  <div className="faint">{t("chat.sub")}</div>
                </div>
              </div>
              <div className="l-chat-body">
                <div className="msg user">{t("l.demoQ")}</div>
                <div className="msg bot">
                  <span className="who mono" lang="en">
                    PodiGuide
                  </span>
                  <div className="text" lang="en">
                    Yes. Architecture needs a practical aptitude test before selection{" "}
                    <span className="cite">S1</span>. Your Z-score is 0.08 above this year&apos;s
                    estimated cut-off for your district <span className="cite">S2</span>.
                  </div>
                  <div className="sources" lang="en">
                    <span className="chip plain">
                      <b className="mono">S1</b> Handbook · Architecture
                    </span>
                    <span className="chip">
                      <b className="mono">S2</b> Your saved search
                    </span>
                  </div>
                </div>
              </div>
              <div className="composer">
                <textarea
                  rows={1}
                  disabled
                  placeholder={t("ask.ph")}
                  aria-label={t("ask.aria")}
                />
                <span className="btn" aria-hidden="true">
                  <ArrowRightIcon />
                </span>
              </div>
            </div>
          </div>
        </div>
      </section>

      <section className="l-faq" id="l-faq">
        <div className="wrap l-faq-grid">
          <div className="l-faq-main">
            <h2 className="reveal">{pairHeadline("l.faqH")}</h2>
            <div className="l-faq-list">
              {faqItems.map(([q, a], i) => (
                <details
                  key={q}
                  className="reveal"
                  style={{ ["--i" as string]: i }}
                  open={i === 0}
                >
                  <summary>
                    {q}
                    <span className="pm" aria-hidden="true" />
                  </summary>
                  <p>{a}</p>
                </details>
              ))}
            </div>
          </div>
          <aside className="l-final reveal" style={{ ["--i" as string]: 2 }}>
            <img
              className="l-final-art"
              src="/figures/faq-astronaut-v2.png"
              width={1254}
              height={1254}
              alt=""
              loading="lazy"
              decoding="async"
            />
            <div>
              <h2>{t("l.ctaH")}</h2>
              <p>{t("l.ctaP")}</p>
            </div>
            <button type="button" className="btn mustard" onClick={onStart}>
              {t("l.start")} <ArrowRightIcon />
            </button>
          </aside>
        </div>
      </section>

      <div className="wrap">
        <footer className="l-foot">
          <BrandMark href="#/home" onClick={() => window.scrollTo({ top: 0, behavior: "smooth" })} />
          <span className="faint">{t("l.foot")}</span>
          <div style={{ display: "flex", gap: 16, flexWrap: "wrap", fontSize: 13.5 }}>
            <a href="#/privacy" className="faint" style={{ textDecoration: "underline" }}>
              Privacy Policy
            </a>
            <a href="#/terms" className="faint" style={{ textDecoration: "underline" }}>
              Terms of Service
            </a>
            <a href="mailto:info@podiguide.lk" className="faint" style={{ textDecoration: "underline" }}>
              info@podiguide.lk
            </a>
          </div>
        </footer>
      </div>
    </div>
  );
}
