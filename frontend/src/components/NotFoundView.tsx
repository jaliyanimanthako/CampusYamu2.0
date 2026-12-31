import { cx } from "../styles/tiles/cx.ts";
import page from "../styles/tiles/notFound.module.css";
import { linkTo, TopBar } from "./tiles/parts.tsx";

const c = cx(page);

interface NotFoundViewProps {
  /** The page links lead nowhere for someone who is not signed in. */
  signedIn: boolean;
  primaryLabel: string;
  onPrimary: () => void;
  onBack: () => void;
  onNavigate: (hash: string) => void;
}

const PAGES = [
  ["#/form", "My results", "Your subjects and Z\u2011score", "#C9B8F5"],
  ["#/results", "Courses", "What you can apply for", "#A4B5FF"],
  ["#/rankings", "Which should I put first?", "Your courses in order", "#F2B84B"],
  ["#/list", "My list", "Courses you saved", "#DCD0FA"],
];

/** The wrong address, shown as plain text. */
function wrongAddress(): string {
  let a = window.location.pathname === "/" ? window.location.hash : window.location.pathname;
  try {
    a = decodeURIComponent(a);
  } catch {
    // keep it as it is
  }
  return a.length > 60 ? `${a.slice(0, 60)}…` : a;
}

export function NotFoundView({ signedIn, primaryLabel, onPrimary, onBack, onNavigate }: NotFoundViewProps) {
  return (
    <div className={c("pg page")}>
      <TopBar home="#/home" homeLabel="PodiGuide home" onNavigate={onNavigate} />
      <main className={c("wrap")}>
        <div className={c("four")} aria-hidden="true">
          <span>4</span>
          <svg className={c("lens")} viewBox="0 0 100 100">
            <path d="M78 78L99 99" stroke="#F2B84B" strokeWidth="13" strokeLinecap="round" />
            <circle cx="48" cy="48" r="42" fill="var(--hub)" stroke="#4F6FE8" strokeWidth="10" />
            <image href="/brand/logo-whales.svg" x="21" y="21" width="54" height="54" />
          </svg>
          <span>4</span>
        </div>
        <h1>
          Page not <em>found</em>
        </h1>
        <p className={c("muted say")}>
          We couldn’t find <span className={c("addr")}>{wrongAddress()}</span>. It may have moved, or the address may
          have a typing mistake.
        </p>
        <div className={c("row acts")}>
          <button type="button" className={c("btn")} onClick={onPrimary}>
            {primaryLabel} <i aria-hidden="true">→</i>
          </button>
          <button type="button" className={c("btn line")} onClick={onBack}>
            Go back
          </button>
        </div>
        {signedIn && (
          <nav className={c("go")} aria-label="Other pages">
            {PAGES.map(([hash, title, text, colour]) => (
              <a key={hash} style={{ ["--gc" as string]: colour }} {...linkTo(hash, onNavigate)}>
                <b>
                  {title} <i aria-hidden="true">→</i>
                </b>
                <span>{text}</span>
              </a>
            ))}
          </nav>
        )}
      </main>
    </div>
  );
}
