import { Fragment, useEffect, useRef, useState, type CSSProperties, type MouseEvent } from "react";
import { cx, only } from "../styles/tiles/cx.ts";
import page from "../styles/tiles/home.module.css";
import { LangMenu } from "./LangMenu.tsx";
import { startHomeMotion } from "./tiles/homeMotion.ts";
import { linkTo, ModeButton, Word } from "./tiles/parts.tsx";

const c = only(page);
const root = `${cx()("pg")} ${c("page")}`;

interface HomeViewProps {
  onNavigate: (hash: string) => void;
}

const calm = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

const ABOUT =
  "PodiGuide helps A/L students in Sri Lanka find every university course they can apply for, in one place. There’s less to work out from the handbook, and more time to choose well.";

// one person per tile: [picture, course, shape, colour, picture height in %]
type PersonTile = [pic: string, course: string, shape: keyof typeof SHAPES, colour: string, height: number];
const SHAPES = {
  sq: ["0", "0"],
  circ: ["50%", "50% 50%"],
  arch: ["50% 50% 0 0", "0"],
  dee: ["0 50% 50% 0", "50% 0"],
  leaf: ["50% 0 50% 0", "50% 0"],
} as const;
const PEOPLE: PersonTile[] = [
  ["doctor", "Medicine", "arch", "var(--blue-ink)", 88],
  ["engineer", "Engineering", "circ", "var(--lav)", 92],
  ["", "", "circ", "#FFFDF9", 0],
  ["lawyer", "Law", "dee", "var(--blue)", 92],
  ["agriculture", "Agriculture", "circ", "var(--lav)", 88],
  ["computing", "Computer Science", "arch", "var(--blue-ink)", 89],
  ["sports", "Sports Science", "sq", "var(--lav-2)", 90],
  ["scientist", "Science", "arch", "var(--blue)", 86],
  ["artist", "Visual Arts", "circ", "var(--lav)", 88],
  ["architect", "Architecture", "leaf", "var(--blue-ink)", 86],
  ["astronaut", "Physical Science", "circ", "var(--blue)", 79],
  ["music", "Music", "dee", "var(--lav-2)", 90],
];

const QUESTIONS = [
  ["Is my Z-score enough?", "Your Z-score sits next to six years of cut-offs for your district, so you can see where you stand."],
  ["Which courses fit my subjects?", "Every course’s subject rules are checked against your stream and grades."],
  ["What was last year’s cut-off?", "Past cut-offs for your district are on every course page."],
  ["Is there an aptitude test?", "Courses with an aptitude or practical test are marked, and the course chat explains it."],
  ["How far is that campus?", "Each course shows travel time from your home town."],
  ["What order should I put them in?", "Start from one of our suggested orders, then make it your own."],
  ["Where’s that handbook page?", "Answers point to the handbook section they came from."],
  ["Medicine or Dental?", "Ask in the course chat. It knows the entry rules and careers, with sources."],
  ["Did the cut-off go up?", "Six years of cut-offs show which way a course is moving."],
];

// [picture, title, text, its name in the circle]
const HUNT = [
  ["handbook", "Handbook PDF", "Subject rules for 126 courses", "Subjects"],
  ["tables", "Cut-off tables", "One per district, 25 of them", "Cut-offs"],
  ["years", "Past years", "Six years of cut-offs", "Past years"],
  ["campuses", "Campus list", "20 universities and institutes", "Campuses"],
  ["maps", "Maps", "How far each campus is", "Travel time"],
  ["calculator", "Calculator", "Your Z-score, course by course", "Z-score"],
];
const SOFT = ["var(--lav)", "var(--blue-ink)", "var(--lav-2)"];

// example cut-offs, as heights in %
const CUTS = [62, 70, 66, 74, 69, 80];
const YOU = 72;

type StageCard = [name: string, text: string, pic: string, colour: string];
const STAGES: [when: string, title: string, cards: StageCard[]][] = [
  ["Before results", "Know your options", [
    ["Course explorer", "Every course open to you, out of 126", "explore", "var(--lav-2)"],
    ["Subject rules", "What each course needs from your A/Ls", "rules", "var(--lav)"],
    ["Career research", "Where each degree can take you", "career", "var(--blue-ink)"],
  ]],
  ["Results day", "See where you stand", [
    ["Chance checker", "Your Z-score against six years", "chance", "var(--blue-ink)"],
    ["District cut-offs", "For all 25 districts", "cutoffs", "var(--lav-2)"],
    ["Travel time", "How far each campus is from home", "travel", "var(--lav)"],
  ]],
  ["Application", "Send it with confidence", [
    ["Saved list", "Keep the courses you like", "saved", "#ECEAFF"],
    ["Ranked order", "Suggested orders to start from", "order", "var(--lav)"],
    ["Course chat", "Ask anything, with sources", "chat", "var(--blue-ink)"],
  ]],
];

const STEPS: [when: string, title: string, points: string[], colour: string, pic: string][] = [
  ["Start here", "Enter your A/L results", ["Pick your stream and subjects", "Add your Z-score, if you have it", "Choose your home town"], "var(--blue-ink)", "enter"],
  ["Automatic", "We check every course", ["Subject rules for 126 courses", "Cut-offs for your district", "Six years of history"], "var(--blue)", "check"],
  ["Your list", "See your chances", ["Sorted by chance of admission", "Travel time from home", "A suggested order"], "var(--blue-ink)", "chances"],
  ["Any time", "Ask about any course", ["Entry rules and aptitude tests", "Career options", "Every answer shows its source"], "var(--blue)", "ask"],
];

const FAQS = [
  ["Is PodiGuide free?", "Yes. Searching courses and a set number of chat questions every day cost nothing."],
  ["Is this the official UGC website?", "No. PodiGuide is an independent guide built on the UGC Handbook 2024/25. Always apply through the official UGC process."],
  ["My Z-score isn’t out yet. Can I still use it?", "Yes. Leave the Z-score empty to see every course you are eligible for, then add it later to see your chances."],
  ["How accurate are the chances?", "They compare your Z-score with six years of past cut-offs for your district. Cut-offs change every year, so treat them as a guide, not a guarantee."],
  ["Which languages can I use?", "The app is in English for now. Course names and handbook text are as in the official handbook."],
];

function Start({ go }: { go: (hash: string) => void }) {
  return (
    <a className={c("cta big-cta")} {...linkTo("#/signin/create", go)}>
      <span className={c("arr")} aria-hidden="true">↗</span>
      <span className={c("lbl")}>Get started</span>
    </a>
  );
}

const Wave = ({ side }: { side: "back" | "front" }) => (
  <svg className={c("wave", side)} viewBox="0 0 2880 120" preserveAspectRatio="none" aria-hidden="true">
    <path fill="currentColor" d="M0 60C240 0 480 0 720 60S1200 120 1440 60S1920 0 2160 60S2640 120 2880 60V400H0Z" />
  </svg>
);

function Person({ p: [pic, course, shape, colour, height], order }: { p: PersonTile; order: number }) {
  const style = { "--c": colour, "--r": SHAPES[shape][0], "--rb": SHAPES[shape][1], "--h": `${height}%`, order } as CSSProperties;
  const inside = (
    <>
      <span className={c("sh")} />
      <span className={c("who")}>
        <img src={pic ? `/art/people/${pic}.webp` : "/brand/logo-whales.svg"} alt="" draggable={false} />
      </span>
      {course && <span className={c("name")}>{course}</span>}
    </>
  );
  return course ? (
    <button type="button" className={c("cell")} data-m="cell" style={style}>{inside}</button>
  ) : (
    <div className={c("cell whale")} data-m="cell" style={style}>{inside}</div>
  );
}

/** The example answer, written out letter by letter once its card is on screen. [S1] marks a source. */
const ANSWER = "Yes. Architecture needs a practical aptitude test before selection [S1]. Your Z-score is above this year’s estimated cut-off for your district [S2].";
function TypedAnswer({ go }: { go: boolean }) {
  const [n, setN] = useState(0);
  useEffect(() => {
    if (!go) return;
    let timer = 0;
    const wait = window.setTimeout(() => {
      if (calm()) return setN(ANSWER.length);
      timer = window.setInterval(() => setN((x) => (x < ANSWER.length ? x + 1 : x)), 18);
    }, 1100);
    return () => {
      window.clearTimeout(wait);
      window.clearInterval(timer);
    };
  }, [go]);
  if (!n) return <div className={c("typing")}><i /><i /><i /></div>;
  const text = ANSWER.slice(0, n).replace(/\[S?\d?$/, "");
  return (
    <div className={c("bub-ai")}>
      {text.split(/\[(S\d)\]/).map((x, i) => (i % 2 ? <span key={i} className={c("cite")}>{x}</span> : x))}
    </div>
  );
}

export function HomeView({ onNavigate }: HomeViewProps) {
  const rootRef = useRef<HTMLDivElement>(null);
  const [asked, setAsked] = useState<number | null>(null);
  const [hint, setHint] = useState(false);
  const [chatSeen, setChatSeen] = useState(false);
  const [open, setOpen] = useState<number[]>([0]);

  useEffect(() => {
    if (!rootRef.current) return;
    return startHomeMotion(rootRef.current, {
      onQuestionsShown: () => setHint(true),
      onChatShown: () => setChatSeen(true),
    });
  }, []);

  const toTop = (e: MouseEvent) => {
    e.preventDefault();
    window.scrollTo({ top: 0, behavior: calm() ? "auto" : "smooth" });
  };
  // the address after # is the app's page, so the links to a part of this page scroll by hand
  const section = (id: string) => ({
    href: "/#/home",
    onClick: (e: MouseEvent) => {
      e.preventDefault();
      rootRef.current?.querySelector(`[data-s="${id}"]`)?.scrollIntoView({ behavior: calm() ? "auto" : "smooth" });
    },
  });

  return (
    <div ref={rootRef} className={root}>
      <header>
        <div className={c("bar")}>
          <a className={c("brand")} aria-label="PodiGuide home" href="/#/home" onClick={toTop}>
            <img src="/brand/logo-whales.svg" alt="" />
            <Word />
          </a>
          <nav aria-label="Main">
            <a {...section("how")}>How it works</a>
            <a {...section("features")}>Features</a>
            <a {...section("stages")}>What’s included</a>
            <a {...section("faq")}>Questions</a>
          </nav>
          <div className={c("tools")}>
            <LangMenu />
            <ModeButton className={c("mode")} />
            <a className={c("signin")} {...linkTo("#/signin", onNavigate)}>Sign in</a>
          </div>
        </div>
      </header>
      <main>
        <section className={c("hero")}>
          <div className={c("wrap hero-top")}>
            <h1>Courses that fit<br />your <span className={c("rot")} aria-live="polite"><span data-m="rot">Z-score</span></span></h1>
            <div className={c("hero-sub")}>
              <p>The A/L course guide built on the UGC Handbook 2024/25. Enter your results once and see every course you can apply for.</p>
              <Start go={onNavigate} />
            </div>
          </div>
          <div className={c("stage")}>
            <div className={c("col")}>
              <div className={c("air")} />
              <div className={c("mosaic")} data-m="mosaic">
                <span className={c("corner")} style={{ left: "-4px", top: "-4px" }} />
                <span className={c("corner")} style={{ right: "-4px", top: "-4px" }} />
                <span className={c("corner")} style={{ left: "-4px", bottom: "-4px" }} />
                <span className={c("corner")} style={{ right: "-4px", bottom: "-4px" }} />
                <span className={c("lab l t")}>SUBJECTS</span>
                <span className={c("lab r t")}>Z-SCORE</span>
                <span className={c("lab l b")}>DISTRICT</span>
                <span className={c("lab r b")}>COURSES</span>
                {PEOPLE.map((p, i) => <Person key={i} p={p} order={i} />)}
              </div>
              <div className={c("below")}><span className={c("hint")}>Which one could be you?</span></div>
            </div>
          </div>
        </section>
        <section className={c("wrap what")}>
          <p className={c("script")}>What is PodiGuide</p>
          <p className={c("reveal")} data-m="reveal">{ABOUT.split(" ").map((w, i) => <Fragment key={i}><span className={c("w")}>{w}</span>{" "}</Fragment>)}</p>
        </section>
        <section className={c("wrap loop")}>
          <ol className={c("pie")} data-m="pie">
            <li>
              <figure className={c("fig")} aria-hidden="true"><img src="/art/people/step-results.webp" alt="" /></figure>
              <div><i>1</i><b>Results</b><span>Enter your subjects and Z-score</span></div>
            </li>
            <li>
              <figure className={c("fig")} aria-hidden="true">
                <img src="/art/people/step-eligibility.webp" alt="" />
              </figure>
              <div><i>2</i><b>Eligibility</b><span>See every course you can apply for</span></div>
            </li>
            <li style={{ order: 2 }}>
              <figure className={c("fig")} aria-hidden="true"><img src="/art/people/step-chances.webp" alt="" /></figure>
              <div><i>3</i><b>Chances</b><span>Compare six years of cut-offs</span></div>
            </li>
            <li style={{ order: 1 }}>
              <figure className={c("fig")} aria-hidden="true"><img src="/art/people/step-order.webp" alt="" /></figure>
              <div><i>4</i><b>Order</b><span>Put your courses in the right order</span></div>
            </li>
            <li className={c("mid")} aria-hidden="true"><img src="/brand/logo-whales.svg" alt="" /></li>
          </ol>
          <div>
            <p>Every application follows the same loop: results, eligibility, chances, order. PodiGuide keeps it moving, so you always know what comes next.</p>
            <Start go={onNavigate} />
          </div>
        </section>
        <section className={c("pin qpin")} data-m="qpin">
          <div className={c("sticky")}>
            <div className={c("qcard")} data-m="qcard">
              <span className={c("vl")} style={{ left: "7%" }} />
              <span className={c("vl")} style={{ right: "7%" }} />
              <span className={c("hl")} style={{ top: "12%" }} />
              <span className={c("hl")} style={{ bottom: "12%" }} />
              <h2 className={c("q1")}>So many questions <br />before results day</h2>
              <div className={c("qmid")}>
                <span className={c("paren")} data-m="pl" aria-hidden="true">(</span>
                <span className={c("paren")} data-m="pr" aria-hidden="true">)</span>
                <div className={c("chips")}>
                  {QUESTIONS.map(([q], i) => (
                    <button key={q} type="button" className={c("chip")} data-m="chip" aria-pressed={asked === i} onClick={() => setAsked(i)}>
                      {q}
                    </button>
                  ))}
                </div>
                <p className={c("answer")} aria-live="polite">
                  {asked != null ? QUESTIONS[asked][1] : hint ? "Tap a question to see how PodiGuide answers it." : ""}
                </p>
              </div>
              <h2 className={c("q2")}>and only one <br />application form.</h2>
            </div>
          </div>
        </section>
        <section className={c("pin whypin")} data-m="whypin">
          <div className={c("sticky why")}>
            <div className={c("lake")} aria-hidden="true">
              <Wave side="back" />
              <Wave side="front" />
            </div>
            <h2 className={c("whyh")} data-m="whyh">That’s why<br />PodiGuide exists</h2>
            <div className={c("dashw")} data-m="dashw">
              <div className={c("dash")} aria-hidden="true">
                <div className={c("abar")}>
                  <span className={c("abrand")}>
                    <img src="/brand/logo-whales.svg" alt="" />
                    <span className={c("word")}>podi<b>guide</b></span>
                  </span>
                  <span className={c("anav")}>
                    <i className={c("k")} style={{ width: "58px", height: "10px" }} />
                    <i className={c("k d")} style={{ width: "74px", height: "28px" }} />
                    <i className={c("k")} style={{ width: "70px", height: "10px" }} />
                    <i className={c("k")} style={{ width: "46px", height: "10px" }} />
                  </span>
                  <span className={c("aright")}>
                    <i className={c("k")} style={{ width: "30px", height: "30px" }} />
                    <i className={c("k")} style={{ width: "30px", height: "30px" }} />
                  </span>
                </div>
                <div className={c("ahead")}>
                  <div>
                    <i className={c("k")} style={{ width: "110px", height: "9px" }} />
                    <i className={c("k d")} style={{ width: "330px", height: "26px" }} />
                    <p className={c("atags")}>
                      <i className={c("k")} style={{ width: "96px", height: "18px" }} />
                      <i className={c("k")} style={{ width: "150px", height: "18px" }} />
                      <i className={c("k")} style={{ width: "64px", height: "18px" }} />
                      <i className={c("k")} style={{ width: "120px", height: "18px" }} />
                    </p>
                  </div>
                  <i className={c("k d")} style={{ width: "124px", height: "38px" }} />
                </div>
                <div className={c("asts")}>
                  <div className={c("ast")} style={{ ["--c" as string]: "var(--lav)" }}>
                    <i className={c("k")} style={{ width: "84px", height: "10px" }} />
                    <i className={c("k d")} style={{ width: "52px", height: "30px" }} />
                  </div>
                  <div className={c("ast")} style={{ ["--c" as string]: "var(--blue-ink)" }}>
                    <i className={c("k")} style={{ width: "84px", height: "10px" }} />
                    <i className={c("k d")} style={{ width: "52px", height: "30px" }} />
                  </div>
                  <div className={c("ast")} style={{ ["--c" as string]: "var(--lav-2)" }}>
                    <i className={c("k")} style={{ width: "84px", height: "10px" }} />
                    <i className={c("k d")} style={{ width: "52px", height: "30px" }} />
                  </div>
                  <div className={c("ast")} style={{ ["--c" as string]: "var(--mustard)" }}>
                    <i className={c("k")} style={{ width: "84px", height: "10px" }} />
                    <i className={c("k d")} style={{ width: "52px", height: "30px" }} />
                  </div>
                </div>
                <div className={c("abox")}>
                  <i className={c("k")} style={{ width: "130px", height: "10px" }} />
                  <div className={c("adist")}>
                    <i style={{ flex: "66", ["--c" as string]: "var(--lav)" }} />
                    <i style={{ flex: "5", ["--c" as string]: "var(--blue-ink)" }} />
                    <i style={{ flex: "7", ["--c" as string]: "var(--mustard)" }} />
                    <i style={{ flex: "11", ["--c" as string]: "var(--k2)" }} />
                  </div>
                  <div className={c("alg")}>
                    <i className={c("k")} style={{ width: "62px", height: "8px" }} />
                    <i className={c("k")} style={{ width: "78px", height: "8px" }} />
                    <i className={c("k")} style={{ width: "56px", height: "8px" }} />
                    <i className={c("k")} style={{ width: "68px", height: "8px" }} />
                  </div>
                </div>
              </div>
              <div className={c("topedge")}>
                <div className={c("peek")} data-m="peek" aria-hidden="true">
                  <img className={c("duo")} src="/art/people/peek-duo.webp" alt="" />
                  <img className={c("wh")} src="/art/whales/student.webp" alt="" />
                </div>
              </div>
              <div className={c("helps")} data-m="helps">
                <div className={c("help")} style={{ background: "var(--blue-ink)" }}>
                  <b>Cut-offs</b>
                  <small>Quantity Surveying, six years next to your Z-score</small>
                  <svg viewBox="0 0 150 72" aria-hidden="true">
                    <g fill="#4F6FE8">
                      <rect x="0" y="13.7" width="18" height="56.3" rx="4" />
                      <rect x="25" y="4.0" width="18" height="66.0" rx="4" />
                      <rect x="50" y="9.6" width="18" height="60.4" rx="4" />
                      <rect x="75" y="22.7" width="18" height="47.3" rx="4" />
                      <rect x="100" y="18.9" width="18" height="51.1" rx="4" />
                      <rect x="125" y="17.9" width="18" height="52.1" rx="4" />
                    </g>
                    <path d="M0 13.4H146" stroke="#14185C" strokeWidth="2.5" strokeDasharray="7 5" />
                  </svg>
                  <img src="/art/people/help-cutoffs.webp" alt="" />
                </div>
                <div className={c("help")} style={{ background: "var(--lav)" }}>
                  <b>Ranked order</b>
                  <small>Suggested orders to start from</small>
                  <svg viewBox="0 0 150 72" aria-hidden="true">
                    <g fontSize="17" fontWeight="800" textAnchor="middle">
                      <rect y="18" width="42" height="50" rx="11" fill="#14185C" />
                      <text x="21" y="49" fill="#ECEAFF">1</text>
                      <rect x="50" y="18" width="42" height="50" rx="11" fill="#F2B84B" />
                      <text x="71" y="49" fill="#14185C">2</text>
                      <rect x="100" y="18" width="42" height="50" rx="11" fill="#14185C" />
                      <text x="121" y="49" fill="#ECEAFF">3</text>
                      <circle cx="90" cy="18" r="11" fill="#ECEAFF" />
                      <text x="90" y="24" fill="#14185C">↑</text>
                    </g>
                  </svg>
                  <img src="/art/people/help-order.webp" alt="" />
                </div>
                <div className={c("help")} style={{ background: "#ECEAFF" }}>
                  <b>Course chat</b>
                  <small>Podi answers and shows the source</small>
                  <svg viewBox="0 0 150 72" aria-hidden="true">
                    <rect x="28" y="4" width="118" height="28" rx="14" fill="#14185C" />
                    <rect y="40" width="146" height="28" rx="14" fill="#C9B8F5" />
                    <g fontSize="11.5" fontWeight="700" textAnchor="middle">
                      <text x="87" y="22" fill="#ECEAFF">Any aptitude test?</text>
                      <text x="73" y="58" fill="#14185C">From the handbook</text>
                    </g>
                  </svg>
                  <img src="/art/whales/computing.webp" alt="" />
                </div>
              </div>
            </div>
          </div>
        </section>
        <div className={c("dcta")}>
          <Start go={onNavigate} />
        </div>
        <section className={c("pin huntpin")} data-m="huntpin">
          <div className={c("sticky hunt")}>
            <div className={c("wrap")}>
              <p className={c("script")}>The handbook hunt</p>
              <h2 className={c("h2")} style={{ marginTop: "10px" }}>Choosing a course shouldn’t take six tabs</h2>
            </div>
            <div className={c("hgrid")} data-m="hgrid">
              {Array.from({ length: 20 }, (_, i) => <div key={i} className={c("gcell")} data-m="gcell" />)}
              {HUNT.map(([pic, title, text], i) => (
                <div key={pic} className={c("hc")} data-m="hc" style={{ ["--c" as string]: SOFT[i % 3] }}>
                  <div className={c("pic")}><img src={`/art/whales/hunt-${pic}.webp`} alt="" /></div>
                  <div className={c("tx")}>
                    {pic === "campuses" && <div className={c("crests")}>{["uom", "cmb", "pdn", "jfn"].map((u) => <i key={u}><img src={`/crests/${u}.webp`} alt="" /></i>)}</div>}
                    <b>{title}</b>
                    <small>{text}</small>
                  </div>
                </div>
              ))}
              <div className={c("ht")} data-m="ht"><div className={c("big")}>6</div><b>places to look</b></div>
              <div className={c("ht")} data-m="ht"><b>and you keep<br />them in sync</b></div>
              <div className={c("side l")} data-m="sideL">The whole <br />handbook, <br />in one app</div>
              <div className={c("side r")} data-m="sideR">Everything <br />on it, <br />connected.</div>
              <div className={c("orb2")} data-m="orb2">
                <div className={c("hub")}><img src="/brand/logo-whales.svg" alt="" /><span>podi<b>guide</b></span></div>
                {HUNT.map(([pic, , , label], i) => {
                  const a = (i / HUNT.length) * Math.PI * 2 - Math.PI / 2;
                  return (
                    <Fragment key={pic}>
                      <i className={c("arm")} style={{ transform: `rotate(${i * 60 - 90}deg)` }} />
                      <div className={c("sat")} style={{ ["--c" as string]: SOFT[i % 3], left: `${50 + 37.5 * Math.cos(a)}%`, top: `${50 + 37.5 * Math.sin(a)}%` }}>
                        <img src={`/art/whales/hunt-${pic}.webp`} alt="" />
                        <span>{label}</span>
                      </div>
                    </Fragment>
                  );
                })}
              </div>
            </div>
          </div>
        </section>
        <section className={c("wrap feats")} data-s="features">
          <h2 className={c("h2 fh")}>Everything around your choice, handled</h2>
          <div>
            <article className={c("fcard")} data-m="fcard">
              <div className={c("sl")}>
                <p className={c("script")} style={{ color: "var(--accent)" }}>1/4</p>
                <h3>See every course you can apply for</h3>
                <p className={c("muted")} style={{ margin: "0" }}>We check each course’s subject rules against your stream and grades, so you only see courses that are open to you.</p>
                <ul>
                  <li>Subject rules checked</li>
                  <li>Works before your Z-score is out</li>
                  <li>Search by course or university</li>
                </ul>
              </div>
              <div className={c("sr-ui")} style={{ background: "var(--lav-2)" }}>
                <div className={c("ui")}>
                  <div className={c("ui-h")}><b>Your courses</b><span className={c("ex")}>Example</span></div>
                  <div className={c("crow")}>
                    <div>Engineering<small>University of Moratuwa</small></div>
                    <span className={c("band b-strong")}>Strong</span>
                  </div>
                  <div className={c("crow")}>
                    <div>Computer Science<small>University of Colombo</small></div>
                    <span className={c("band b-comp")}>Competitive</span>
                  </div>
                  <div className={c("crow")}>
                    <div>Quantity Surveying<small>University of Moratuwa</small></div>
                    <span className={c("band b-reach")}>Reach</span>
                  </div>
                  <div className={c("crow")}>
                    <div>Architecture<small>University of Moratuwa</small></div>
                    <span className={c("band b-un")}>Unlikely</span>
                  </div>
                </div>
              </div>
            </article>
            <article className={c("fcard")} data-m="fcard">
              <div className={c("sl")}>
                <p className={c("script")} style={{ color: "var(--accent)" }}>2/4</p>
                <h3>Know where you stand</h3>
                <p className={c("muted")} style={{ margin: "0" }}>Your Z-score next to six years of cut-offs for your district, in plain words, not percentages.</p>
                <ul>
                  <li>Cut-offs for all 25 districts</li>
                  <li>Six years to read the trend</li>
                  <li>Strong, competitive, reach or unlikely</li>
                </ul>
              </div>
              <div className={c("sr-ui")} style={{ background: "var(--blue-ink)" }}>
                <div className={c("ui")}>
                  <div className={c("ui-h")}>
                    <div>
                      <b>Engineering</b>
                      <div className={c("muted")} style={{ fontSize: "12px" }}>Cut-offs for your district</div>
                    </div>
                    <span className={c("ex")}>Example</span>
                  </div>
                  <div className={c("bars")}>
                    {CUTS.map((h, i) => (
                      <div key={i} className={c("b")} style={{ height: `${h}%`, background: h > YOU ? "var(--barhi)" : "var(--blue)", transitionDelay: `${i * 90}ms` }}>
                        <span>Y{i + 1}</span>
                      </div>
                    ))}
                    <div className={c("you")} style={{ bottom: `calc(22px + (100% - 22px) * ${YOU / 100})` }}><em>Your Z-score</em></div>
                  </div>
                  <p style={{ margin: "8px 0 0", fontSize: "14px" }}>Your Z-score is above the cut-off in <b>5 of the last 6 years</b>. <span className={c("band b-comp")} style={{ marginLeft: "4px" }}>Competitive</span></p>
                </div>
              </div>
            </article>
            <article className={c("fcard")} data-m="fcard">
              <div className={c("sl")}>
                <p className={c("script")} style={{ color: "var(--accent)" }}>3/4</p>
                <h3>Put your courses in the right order</h3>
                <p className={c("muted")} style={{ margin: "0" }}>Start from a suggested order, then move your saved courses until the list is really yours.</p>
                <ul><li>By chance, by stream or by interest</li><li>Advice for your own results</li><li>Copy or print your list</li></ul>
              </div>
              <div className={c("sr-ui")} style={{ background: "var(--mustard)" }}>
                <div className={c("ui")}>
                  <div className={c("ui-h")}><b>My order</b><span className={c("ex")}>Example</span></div>
                  <ol className={c("order")}>
                    <li><span className={c("n")}>1</span>Medicine · Colombo<span className={c("band b-reach")} style={{ marginLeft: "auto" }}>Reach</span><span className={c("grip")} aria-hidden="true">⋮⋮</span></li>
                    <li><span className={c("n")}>2</span>Dental Surgery · Peradeniya<span className={c("band b-reach")} style={{ marginLeft: "auto" }}>Reach</span><span className={c("grip")} aria-hidden="true">⋮⋮</span></li>
                    <li><span className={c("n")}>3</span>Pharmacy · Jaffna<span className={c("band b-strong")} style={{ marginLeft: "auto" }}>Strong</span><span className={c("grip")} aria-hidden="true">⋮⋮</span></li>
                  </ol>
                  <div className={c("note")}>Dream choices first never hurt your chances. Keep safer courses further down.</div>
                </div>
              </div>
            </article>
            <article className={c("fcard")} data-m="fcard">
              <div className={c("sl")}>
                <p className={c("script")} style={{ color: "var(--accent)" }}>4/4</p>
                <h3>Ask about any course</h3>
                <p className={c("muted")} style={{ margin: "0" }}>Every course has its own chat that knows your results and the handbook. Every answer shows where it came from.</p>
                <ul><li>Entry rules and aptitude tests</li><li>Career research</li><li>Free questions every day</li></ul>
              </div>
              <div className={c("sr-ui")} style={{ background: "var(--lav)" }}>
                <div className={c("ui")}>
                  <div className={c("ui-h")}>
                    <b>Ask about this course</b>
                    <span className={c("band b-reach")}>Architecture</span>
                  </div>
                  <div className={c("bub-me")}>Is there an aptitude test for Architecture?</div>
                  <TypedAnswer go={chatSeen} />
                </div>
              </div>
            </article>
          </div>
        </section>
        <section className={c("stages")} data-s="stages">
          <div className={c("wrap")}>
            <p className={c("script")}>What’s included</p>
            <h2 className={c("h2")} style={{ marginTop: "10px", maxWidth: "700px" }}>Everything you need, at every stage</h2>
            <div style={{ marginTop: "30px" }}>
              {STAGES.map(([when, title, cards]) => (
                <div key={when} className={c("srow")}>
                  <div>
                    <span className={c("tag")}>{when}</span>
                    <h3>{title}</h3>
                  </div>
                  <div className={c("cards")}>
                    {cards.map(([name, text, pic, colour], i) => (
                      <div key={name} className={c("card")} data-m="card" style={{ background: colour, transitionDelay: `${i * 120}ms` }}>
                        <div>
                          <b>{name}</b>
                          <small>{text}</small>
                        </div>
                        <img className={c("pose", ["rules", "career", "chat"].includes(pic) && `p-${pic}`)} src={`/art/stages/${pic}.webp`} alt="" loading="lazy" />
                      </div>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          </div>
        </section>
        <section className={c("pin wheelpin")} data-m="wheelpin" data-s="how">
          <div className={c("sticky wheelsec")} data-m="how">
            <div className={c("head wrap")}>
              <p className={c("script")}>How it works</p>
              <h2 className={c("h2")} style={{ marginTop: "10px" }}>Four steps. About two minutes.</h2>
            </div>
            <svg className={c("trailsvg")} data-m="trailsvg" aria-hidden="true">
              <defs><mask id="tmask" maskUnits="userSpaceOnUse"><path stroke="#fff" strokeWidth="12" /></mask></defs>
              <path stroke="var(--blue)" strokeWidth="4" strokeDasharray="0 11" mask="url(#tmask)" />
            </svg>
            <div className={c("wrap trail")}>
              {STEPS.map(([when, title, points, colour, pic], i) => (
                <div key={when} className={c("ts")} data-m="ts" style={{ ["--c" as string]: colour }}>
                  <div className={c("spot")} data-m="spot">
                    <div className={c("disc")} />
                    <div className={c("fg")}><img src={`/art/steps/${pic}.webp`} alt="" /></div>
                    <span className={c("pill")}><i>{i + 1}</i>{when}</span>
                  </div>
                  <div className={c("say")}>
                    <b>{title}</b>
                    <ul>{points.map((x) => <li key={x}>{x}</li>)}</ul>
                  </div>
                </div>
              ))}
            </div>
          </div>
        </section>
        <section className={c("wrap faq")} data-s="faq">
          <div>
            <p className={c("script")}>Questions</p>
            <h2 className={c("h2")} style={{ marginTop: "10px" }}>What students ask us</h2>
          </div>
          <div>
            {FAQS.map(([q, text], i) => (
              <div key={q} className={c("qa", open.includes(i) && "on")}>
                <button type="button" aria-expanded={open.includes(i)} onClick={() => setOpen((all) => (all.includes(i) ? all.filter((x) => x !== i) : [...all, i]))}>
                  <span>{q}</span>
                  <span className={c("pm")} aria-hidden="true">+</span>
                </button>
                <div className={c("ans")}><p>{text}</p></div>
              </div>
            ))}
          </div>
        </section>
      </main>
      <section className={c("sea")} data-m="sea">
        <div className={c("wrap")}><h2>Made for A/L students in Sri&nbsp;Lanka</h2></div>
        <div className={c("water")}>
          <Wave side="back" />
          <div className={c("pod")} aria-hidden="true">
            <svg viewBox="31 90 952 845">
              <path className={c("baby")} fill="#F2B84B" d="M109.0 208.0C149.7 190.3 189.3 203.7 219.0 245.0C215.0 190.0 238.3 154.7 289.0 139.0C298.2 193.7 291.0 228.0 263.0 257.0C341.0 301.0 289.0 126.0 404.8 103.3C520.0 80.0 583.0 169.0 547.4 259.4C475.0 416.0 271.5 425.0 209.0 289.0C151.8 292.5 122.5 266.0 109.0 208.0Z" />
              <path fill="#4F6FE8" d="M41.0 560.0C129.0 541.0 191.0 568.3 242.0 639.0C238.0 547.0 280.3 494.3 369.0 469.0C380.3 548.3 358.2 626.0 301.0 678.0C520.0 764.0 470.0 389.0 719.9 343.3C851.5 320.0 1000.0 390.5 968.3 559.7C927.5 799.0 688.5 970.0 440.2 912.3C335.0 889.5 254.0 821.0 210.0 728.0C120.3 726.7 64.0 668.7 41.0 560.0Z" />
            </svg>
          </div>
          <Wave side="front" />
        </div>
      </section>
      <footer>
        <div className={c("wrap cols")}>
          <div>
            <a className={c("brand")} aria-label="PodiGuide home" href="/#/home" onClick={toTop}>
              <img src="/brand/logo-whales.svg" alt="" />
              <span className={c("word")}>podi<b>guide</b></span>
            </a>
            <p className={c("legal")}>An independent guide built on the UGC Handbook 2024/25. Not the official UGC website. University logos belong to their universities, which are not linked to PodiGuide.</p>
          </div>
          <div>
            <h3>Explore</h3>
            <div className={c("links")}>
              <a {...section("how")}>How it works</a>
              <a {...section("features")}>Features</a>
              <a {...section("stages")}>What’s included</a>
              <a {...section("faq")}>Questions</a>
            </div>
          </div>
          <div>
            <h3>Your account</h3>
            <a {...linkTo("#/signin/create", onNavigate)}>Create account</a>
            <a {...linkTo("#/signin", onNavigate)}>Sign in</a>
            <a {...linkTo("#/privacy", onNavigate)}>Privacy Policy</a>
            <a {...linkTo("#/terms", onNavigate)}>Terms of Service</a>
          </div>
        </div>
      </footer>
    </div>
  );
}
