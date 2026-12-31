import { only } from "../styles/tiles/cx.ts";
import page from "../styles/tiles/maintenance.module.css";

const c = only(page);

/** A cog: a disc with teeth around it. */
function Cog({ at, turn, r, tooth, n, fill }: { at: [number, number]; turn: number; r: number; tooth: [w: number, h: number, y: number]; n: number; fill: string }) {
  const [w, h, y] = tooth;
  return (
    <g transform={`translate(${at[0]} ${at[1]}) rotate(${turn})`} fill={fill}>
      <circle r={r} />
      {Array.from({ length: n }, (_, i) => (
        <rect key={i} x={-w / 2} y={-y} width={w} height={h} rx="5" transform={`rotate(${(360 / n) * i})`} />
      ))}
    </g>
  );
}

export function MaintenanceView({ message }: { message?: string | null }) {
  return (
    <div className={c("page")}>
      <div className={c("brand")}>
        <img src="/brand/logo-whales.svg" alt="" width={36} height={36} />
        <span>
          podi<em>guide</em>
        </span>
      </div>
      <main>
        <svg className={c("art")} viewBox="0 0 332 212" aria-hidden="true">
          <Cog at={[74, 64]} turn={10} r={24} tooth={[13, 18, 34]} n={8} fill="#C9B8F5" />
          <circle cx="74" cy="64" r="9" fill="var(--bg)" />
          <Cog at={[262, 152]} turn={4} r={28} tooth={[15, 19, 39]} n={8} fill="#F2B84B" />
          <circle cx="262" cy="152" r="11" fill="var(--bg)" />
          <Cog at={[166, 106]} turn={0} r={72} tooth={[27, 25, 89]} n={10} fill="#4F6FE8" />
          <circle cx="166" cy="106" r="56" fill="var(--hub)" />
          <image href="/brand/logo-whales.svg" x="129" y="69" width="74" height="74" />
        </svg>
        <h1>
          We’ll be <em>right back</em>
        </h1>
        {message && <p className={c("msg")}>{message}</p>}
        <p>We’re updating PodiGuide. Your results and saved list are safe.</p>
        <a className={c("btn")} href="/" onClick={(e) => (e.preventDefault(), window.location.reload())}>
          Try again
        </a>
      </main>
    </div>
  );
}
