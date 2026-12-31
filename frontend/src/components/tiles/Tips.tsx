import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { markTipsSeen, skipAllTips, tipsSeen, type TipPage } from "../../state/tips.ts";
import { cx } from "../../styles/tiles/cx.ts";

const c = cx();

interface Tip {
  /** The `data-tip` of the element the tip points to. */
  at: string;
  title: string;
  text: string;
  /** Press the element while its tip shows, so the page behind is what the tip explains. */
  press?: boolean;
  /** Left out when the page doesn't have the element, instead of waiting for it. */
  optional?: boolean;
}

const TIPS: Record<TipPage, Tip[]> = {
  form: [
    {
      at: "form-steps",
      title: "Four short steps",
      text: "Fill these in to see your courses. You can leave the Z-score empty until results are out.",
    },
  ],
  results: [
    {
      at: "chances",
      title: "Your chances",
      text: "Strong, Competitive, Reach and Unlikely compare your Z-score with past cut-offs. Tap one to see its courses.",
    },
    {
      at: "open-course",
      title: "Open a course",
      text: "Open a course to see its details and ask questions about it.",
    },
    { at: "save", title: "Save what you like", text: "This adds a course to My list, so you can put your choices in order later." },
    {
      at: "nav-rankings",
      title: "Your ranked lists are here",
      text: "Not sure which course to put first? Ranked order gives you ready-made orders of your courses to start from. We’ll explain each one there.",
    },
  ],
  course: [
    {
      at: "chat",
      title: "Ask about this course",
      text: "Entry rules, your chances, travel or careers. Answers show where they came from.",
    },
  ],
  rankings: [
    {
      at: "order-zscore",
      press: true,
      title: "By chance",
      text: "Looks at all the courses you can apply for. The hardest to get into come first: Unlikely, Reach, Competitive, then Strong. Use it to aim high and keep safer courses below.",
    },
    {
      at: "order-stream",
      press: true,
      optional: true,
      title: "My stream",
      text: "Only the courses the handbook lists under your own stream, with last year’s highest cut-off first. Common courses, open to several streams, are not in this one.",
    },
    {
      at: "order-preference",
      press: true,
      title: "By interest",
      text: "The courses closest to what you wrote under Interests come first. If it is empty, go to My results and tell us what you’d like to study.",
    },
    {
      at: "order-distance",
      press: true,
      title: "Balanced",
      text: "Weighs three things together: your interests, the cut-off and the travel time from home. The coloured bar on each course shows how much each one counted.",
    },
    { at: "use-order", title: "Start from the order you like", text: "This copies the order you have open into My list. You can move, add and remove courses there." },
  ],
  list: [
    { at: "move", title: "Put your first choice on top", text: "Use the arrows to move a course up or down. Changes save by themselves." },
    { at: "print", title: "Keep a copy", text: "Print your list and have it next to you when you fill in the UGC application." },
  ],
};

const GAP = 14;
const EDGE = 12;
/** The one on screen: the menu is in the page twice, for wide and for narrow screens. */
const target = (at: string) =>
  [...document.querySelectorAll<HTMLElement>(`[data-tip="${at}"]`)].find((el) => el.getClientRects().length > 0);

/** Tips for the first visit to a page. Give it `key={page}`. Waits until the page is ready and no popup is open. */
export function Tips({ page }: { page: TipPage }) {
  const [tips, setTips] = useState(TIPS[page]);
  const [finished, setFinished] = useState(() => tipsSeen(page));
  const [open, setOpen] = useState(false);
  const [step, setStep] = useState(0);
  const dialogRef = useRef<HTMLDialogElement>(null);
  const spotRef = useRef<HTMLDivElement>(null);
  const cardRef = useRef<HTMLDivElement>(null);
  const firstPressed = useRef<HTMLElement | null>(null);
  const nextRef = useRef<HTMLButtonElement>(null);
  const tip = tips[step];
  const ready = useRef(false);

  // looks again while the tips are unread: the page may still be loading, or another popup may be in front
  useEffect(() => {
    if (finished) return;
    const look = () => {
      const other = [...document.querySelectorAll('[role="dialog"], dialog[open]')].some((d) => d !== dialogRef.current);
      if (!ready.current && TIPS[page].every((t) => t.optional || target(t.at))) {
        ready.current = true;
        setTips(TIPS[page].filter((t) => target(t.at)));
      }
      setOpen(!other && ready.current);
    };
    const id = window.setInterval(look, 500);
    return () => window.clearInterval(id);
  }, [finished, page]);

  const place = useCallback(() => {
    const el = target(tip.at);
    const spot = spotRef.current;
    const card = cardRef.current;
    if (!el || !spot || !card) return;
    const r = el.getBoundingClientRect();
    const pad = 6;
    Object.assign(spot.style, {
      left: `${r.left - pad}px`,
      top: `${r.top - pad}px`,
      width: `${r.width + pad * 2}px`,
      height: `${r.height + pad * 2}px`,
    });
    const { offsetWidth: w, offsetHeight: h } = card;
    const below = r.bottom + pad + GAP;
    const above = r.top - pad - GAP - h;
    const top = below + h <= innerHeight - EDGE ? below : above >= EDGE ? above : innerHeight - EDGE - h;
    const left = Math.min(Math.max(r.left + r.width / 2 - w / 2, EDGE), document.documentElement.clientWidth - EDGE - w);
    card.style.transform = `translate(${left}px, ${top}px)`;
  }, [tip]);

  const showing = open && !finished;
  // the tips scroll the page to what they explain; afterwards the student is back where they were
  useLayoutEffect(() => {
    if (!showing) return;
    const dialog = dialogRef.current;
    const before = window.scrollY;
    const { hash } = window.location;
    const pressed = document.querySelector<HTMLElement>('[data-tip^="order-"][aria-pressed="true"]');
    firstPressed.current = pressed;
    dialog?.showModal();
    return () => {
      dialog?.close();
      if (pressed?.isConnected) pressed.click();
      if (window.location.hash === hash) window.scrollTo({ top: before, behavior: "instant" });
    };
  }, [showing]);

  useLayoutEffect(() => {
    if (!showing) return;
    (tip.press ? target(tip.at) : firstPressed.current)?.click();
    const show = () => {
      const el = target(tip.at);
      if (!el?.closest("nav")) el?.scrollIntoView({ block: "center", behavior: "instant" }); // the menu is always in view
      place();
    };
    show();
    const frame = requestAnimationFrame(show); // once more when a pressed tab has changed the page
    nextRef.current?.focus({ preventScroll: true });
    window.addEventListener("scroll", place, { passive: true, capture: true }); // also when the tabs scroll sideways
    window.addEventListener("resize", place);
    const size = new ResizeObserver(place); // the page can still grow, or the font arrive
    size.observe(document.body);
    if (cardRef.current) size.observe(cardRef.current);
    return () => {
      cancelAnimationFrame(frame);
      window.removeEventListener("scroll", place, { capture: true });
      window.removeEventListener("resize", place);
      size.disconnect();
    };
  }, [showing, tip, place]);

  if (!showing) return null;

  const finish = () => {
    markTipsSeen(page);
    setFinished(true);
  };
  const last = step === tips.length - 1;
  return (
    <div className={c("tk")}>
      <dialog
        ref={dialogRef}
        className={c("tips")}
        aria-labelledby="tip-title"
        aria-describedby="tip-text"
        onCancel={(e) => {
          e.preventDefault();
          finish();
        }}
      >
        <div ref={spotRef} className={c("spot")} aria-hidden="true" />
        <div ref={cardRef} className={c("tip")}>
          <button type="button" className={c("ib")} aria-label="Close tips" onClick={finish}>
            ✕
          </button>
          <h2 id="tip-title">{tip.title}</h2>
          <p id="tip-text">{tip.text}</p>
          <div className={c("tip-ft")}>
            <button
              type="button"
              className={c("link")}
              onClick={() => {
                skipAllTips();
                setFinished(true);
              }}
            >
              Skip all tips
            </button>
            {tips.length > 1 && (
              <span className={c("muted sm num")}>
                {step + 1} of {tips.length}
              </span>
            )}
            <button ref={nextRef} type="button" className={c("btn small")} onClick={last ? finish : () => setStep(step + 1)}>
              {last ? "Got it" : "Next"}
            </button>
          </div>
        </div>
      </dialog>
    </div>
  );
}
