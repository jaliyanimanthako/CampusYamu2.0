import type { MouseEvent, ReactNode } from "react";
import { useAppTheme } from "../../theme/appTheme.tsx";
import { cx } from "../../styles/tiles/cx.ts";

const c = cx();

/** A link inside the app: works as a real link (open in a new tab) and as a quick in-page move. */
export function linkTo(hash: string, go: (hash: string) => void) {
  return {
    href: `/${hash}`,
    onClick: (e: MouseEvent) => {
      if (e.metaKey || e.ctrlKey || e.shiftKey || e.button !== 0) return;
      e.preventDefault();
      go(hash);
    },
  };
}

export const Word = () => (
  <span className={c("word")}>
    podi<b>guide</b>
  </span>
);

/** Sun / moon: the button shows what the page is now and switches to the other one. */
export function ModeButton({ className = c("ib") }: { className?: string }) {
  const { effectiveTheme, toggleTheme } = useAppTheme();
  return (
    <button
      type="button"
      className={className}
      onClick={toggleTheme}
      aria-label={effectiveTheme === "dark" ? "Switch to light mode" : "Switch to dark mode"}
    >
      {effectiveTheme === "dark" ? (
        <svg viewBox="0 0 24 24" aria-hidden="true">
          <circle cx="12" cy="12" r="4" />
          <path d="M12 2v2M12 20v2M2 12h2M20 12h2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" />
        </svg>
      ) : (
        <svg viewBox="0 0 24 24" aria-hidden="true">
          <path d="M20 14.5A8.5 8.5 0 0 1 9.5 4 8.5 8.5 0 1 0 20 14.5z" />
        </svg>
      )}
    </button>
  );
}

/** The floating menu bar: brand on the left, whatever the page needs on the right. */
export function TopBar({
  home,
  homeLabel,
  onNavigate,
  nav,
  children,
}: {
  home: string;
  homeLabel: string;
  onNavigate: (hash: string) => void;
  nav?: ReactNode;
  children?: ReactNode;
}) {
  return (
    <header className={c("top wrap")}>
      <div className={c("bar")}>
        <a className={c("brand")} aria-label={homeLabel} {...linkTo(home, onNavigate)}>
          <img src="/brand/logo-whales.svg" alt="" />
          <Word />
        </a>
        {nav}
        <div className={c("right")}>
          <ModeButton />
          {children}
        </div>
      </div>
    </header>
  );
}

const CRESTS: Record<string, string> = {
  "University of Colombo": "cmb",
  "Eastern University": "esn",
  "University of Jaffna": "jfn",
  "University of Peradeniya": "pdn",
  "Rajarata University": "rjt",
  "Sabaragamuwa University": "sab",
  "South Eastern University": "seu",
  "University of Sri Jayewardenepura": "sjp",
  "University of Moratuwa": "uom",
  "University of Vavuniya": "vau",
  "Wayamba University": "wyb",
  "University of Kelaniya": "kln",
  "University of Ruhuna": "ruh",
  "Uva Wellassa University": "uwu",
  "Gampaha Wickramarachchi Univ. of Indigenous Medicine": "gwu",
};

/** The university's logo, or its two letters when we have none. */
export function Crest({ university }: { university: string | null }) {
  const file = university ? CRESTS[university] : undefined;
  return (
    <span className={c("crest")} aria-hidden="true">
      {file ? (
        <img src={`/crests/${file}.webp`} alt="" />
      ) : (
        (university ?? "").replace(/University|Univ\.|of/g, "").trim().slice(0, 2).toUpperCase()
      )}
    </span>
  );
}

export function Toast({ msg }: { msg: string | null }) {
  return (
    <div className={c("tk")}>
      <div className={c("toast", msg && "on")} role="status">
        {msg ?? ""}
      </div>
    </div>
  );
}

/** The speech bubble on "Ask AI". */
export const AskIcon = () => (
  <svg viewBox="0 0 24 24" aria-hidden="true">
    <path d="M20 11.5a7.5 7.5 0 0 1-11 6.6L4 19.5l1.4-4.6A7.5 7.5 0 1 1 20 11.5Z" />
  </svg>
);

/** What the tinted course cards mean: `outside` the student's stream, rarely selected (`rare` is why), or new (`fresh`). */
export const TintNote = ({ outside, rare, fresh }: { outside: boolean; rare?: string | null; fresh: boolean }) => (
  <>
    {outside && (
      <p className={c("tint-note")}>
        <i aria-hidden="true" />
        {rare || fresh ? "Blue" : "Tinted"} cards are courses outside your stream that you can still apply for.
      </p>
    )}
    {fresh && (
      <p className={c("tint-note")}>
        <i className={c("fresh")} aria-hidden="true" />
        Green marks new courses with no past cut-offs yet.
      </p>
    )}
    {rare && (
      <p className={c("tint-note")}>
        <i className={c("rare")} aria-hidden="true" />
        <span>
          Orange marks rarely selected courses: {rare}. You can still apply, but don’t rely on them.
        </span>
      </p>
    )}
  </>
);
