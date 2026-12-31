import { ENABLED_LANGS, useMockupI18n, type LangId } from "../i18n/mockupI18n.tsx";
import { cx } from "../styles/tiles/cx.ts";
import page from "../styles/tiles/language.module.css";
import { TopBar } from "./tiles/parts.tsx";

const c = cx(page);

interface LanguageViewProps {
  onSelect: (id: LangId) => void;
  onNavigate: (hash: string) => void;
}

const COLOURS: Record<LangId, string> = { si: "var(--blue-ink)", ta: "var(--lav)", en: "var(--mustard)" };

export function LanguageView({ onSelect, onNavigate }: LanguageViewProps) {
  const { setLanguage } = useMockupI18n();

  return (
    <div className={c("pg page")}>
      <TopBar home="#/home" homeLabel="PodiGuide home" onNavigate={onNavigate} />
      <main className={c("wrap")}>
        <h1>
          {ENABLED_LANGS.map((l) => (
            <span key={l.id} lang={l.id}>
              {l.choose}
            </span>
          ))}
        </h1>
        <div className={c("ls")}>
          {ENABLED_LANGS.map((l) => (
            <button
              key={l.id}
              type="button"
              lang={l.id}
              style={{ ["--c" as string]: COLOURS[l.id] }}
              onClick={() => {
                setLanguage(l.id);
                onSelect(l.id);
              }}
            >
              <span aria-hidden="true">{l.short}</span>
              <b>{l.name}</b>
              <small>
                {l.hello} {l.line}
              </small>
            </button>
          ))}
        </div>
        <p className={c("muted sm row later")}>
          {ENABLED_LANGS.map((l) => (
            <span key={l.id} lang={l.id}>
              {l.later}
            </span>
          ))}
        </p>
      </main>
    </div>
  );
}
