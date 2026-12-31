export function BrandMark({
  href,
  onClick,
}: {
  href?: string;
  onClick?: () => void;
}) {
  const inner = (
    <>
      <img className="mark" src="/brand/logo-whales.svg" alt="" />
      <span>
        podi<b>guide</b>
      </span>
    </>
  );

  if (href) {
    return (
      <a
        className="brand"
        href={href}
        aria-label="PodiGuide"
        onClick={(e) => {
          if (onClick) {
            e.preventDefault();
            onClick();
          }
        }}
      >
        {inner}
      </a>
    );
  }

  return (
    <span className="brand" aria-label="PodiGuide">
      {inner}
    </span>
  );
}

export const ArrowRightIcon = () => (
  <svg
    className="arr"
    width="18"
    height="18"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth="2"
    strokeLinecap="round"
    strokeLinejoin="round"
    aria-hidden="true"
  >
    <path d="M5 12h14M13 6l6 6-6 6" />
  </svg>
);

export const BackIcon = () => (
  <svg
    width="16"
    height="16"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth="1.7"
    strokeLinecap="round"
    strokeLinejoin="round"
    aria-hidden="true"
  >
    <path d="M15 18l-6-6 6-6" />
  </svg>
);

const PNG_FIGS = new Set([
  "area-agriculture",
  "area-architecture",
  "area-it-hd",
  "area-law",
  "how-results",
  "how-checks",
  "how-ask",
]);

const FIGS_WITH_DARK = new Set([
  "analysing",
  "area-agriculture",
  "area-architecture",
  "area-engineering",
  "area-it",
  "area-it-hd",
  "area-law",
  "area-management",
  "area-medicine",
  "empty-chats",
  "hero-drama",
  "hero-sports",
  "signin",
  "stats-graduate",
]);

export function FigureImg({
  name,
  lazy = false,
  darkVariant = true,
}: {
  name: string;
  lazy?: boolean;
  darkVariant?: boolean;
}) {
  const loading = lazy ? "lazy" : undefined;
  const ext = PNG_FIGS.has(name) ? "png" : "webp";
  const hasDark = darkVariant && FIGS_WITH_DARK.has(name);

  if (hasDark) {
    return (
      <div className="fig has-dark">
        <img className="fig-l" src={`/figures/${name}.${ext}`} alt="" loading={loading} />
        <img className="fig-d" src={`/figures/${name}.dark.${ext}`} alt="" loading={loading} />
      </div>
    );
  }
  return (
    <div className="fig">
      <img src={`/figures/${name}.${ext}`} alt="" loading={loading} />
    </div>
  );
}
