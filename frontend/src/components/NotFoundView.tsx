import { ArrowRightIcon, BackIcon, BrandMark, FigureImg } from "./BrandMark.tsx";

interface NotFoundViewProps {
  primaryLabel: string;
  onPrimary: () => void;
  onBack: () => void;
}

export function NotFoundView({ primaryLabel, onPrimary, onBack }: NotFoundViewProps) {
  return (
    <main
      className="wrap"
      style={{ minHeight: "100dvh", display: "grid", placeItems: "center", padding: "32px 0" }}
    >
      <section className="card split reveal" style={{ width: "100%", maxWidth: 820 }}>
        <div className="side" style={{ display: "flex", flexDirection: "column", justifyContent: "center" }}>
          <BrandMark href="#/home" onClick={onPrimary} />
          <div style={{ marginTop: 28 }}>
            <span className="label">Error 404</span>
            <h1 style={{ marginTop: 10, fontSize: "clamp(32px, 5vw, 48px)" }}>
              Page not <span className="accent">found.</span>
            </h1>
            <p className="muted" style={{ marginTop: 12, maxWidth: 380 }}>
              The page you&apos;re looking for doesn&apos;t exist or may have been moved.
            </p>
          </div>
          <div style={{ display: "flex", gap: 10, flexWrap: "wrap", marginTop: 26 }}>
            <button type="button" className="btn" onClick={onPrimary}>
              {primaryLabel} <ArrowRightIcon />
            </button>
            <button type="button" className="btn outline" onClick={onBack}>
              <BackIcon /> Go back
            </button>
          </div>
        </div>
        <div className="side fig-side">
          <FigureImg name="empty-chats" />
        </div>
      </section>
    </main>
  );
}
