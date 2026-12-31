import { useEffect, useState } from "react";
import { cx } from "../../styles/tiles/cx.ts";
import page from "../../styles/tiles/courses.module.css";

const c = cx(page);

/** True when the first course card does not fit on the screen, above the phone menu. */
const cardCutOff = () => {
  const card = document.querySelector("main article");
  if (!card) return false;
  const menu = [...document.querySelectorAll("nav")].find(
    (n) => getComputedStyle(n).position === "fixed" && n.getClientRects().length > 0,
  );
  return card.getBoundingClientRect().bottom > (menu?.getBoundingClientRect().top ?? window.innerHeight);
};
const popupOpen = () => document.querySelector('[role="dialog"], dialog[open]') !== null;

/** A small floating button that says the courses are further down. The first scroll removes it for good. */
export function MoreBelow({ count, onGo }: { count: number; onGo: () => void }) {
  const [show, setShow] = useState(false);
  const [gone, setGone] = useState(false);

  useEffect(() => {
    if (gone) return;
    // the first-visit tips scroll the page themselves, so a scroll behind a popup is not the student's
    const scrolled = () => {
      if (window.scrollY > 40 && !popupOpen()) setGone(true);
    };
    const look = () => setShow(!popupOpen() && cardCutOff());
    // the first look comes late enough for the tips and announcements to open before it
    const id = window.setInterval(look, 1200);
    window.addEventListener("scroll", scrolled, { passive: true });
    return () => {
      window.clearInterval(id);
      window.removeEventListener("scroll", scrolled);
    };
  }, [gone]);

  if (gone || !show || count === 0) return null;
  return (
    <button
      type="button"
      className={c("btn below")}
      onClick={() => {
        setGone(true);
        onGo();
      }}
    >
      <i aria-hidden="true">↓</i> {count} {count === 1 ? "course" : "courses"} below
    </button>
  );
}
