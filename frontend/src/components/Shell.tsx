import type { ReactNode } from "react";
import type { Me } from "../api/types.ts";
import { useMockupI18n } from "../i18n/mockupI18n.tsx";
import { cx } from "../styles/tiles/cx.ts";
import { AnimalAvatar, type AvatarId } from "./AnimalAvatar.tsx";
import { LangMenu } from "./LangMenu.tsx";
import { NotificationsBell } from "./NotificationsBell.tsx";
import { linkTo, TopBar } from "./tiles/parts.tsx";

const c = cx();

export type AppRoute =
  | "lang"
  | "home"
  | "signin"
  | "form"
  | "analysing"
  | "results"
  | "rankings"
  | "list"
  | "course"
  | "me"
  | "ctrl"
  | "privacy"
  | "terms"
  | "notfound";

interface ShellProps {
  active: AppRoute;
  me: Me | null;
  avatarId: AvatarId;
  listCount?: number;
  onNavigate: (hash: string) => void;
  children: ReactNode;
}

const NAV_ITEMS: { id: AppRoute; hash: string; navKey: string; tabKey: string }[] = [
  { id: "form", hash: "#/form", navKey: "nav.results", tabKey: "tab.results" },
  { id: "results", hash: "#/results", navKey: "nav.courses", tabKey: "tab.courses" },
  { id: "rankings", hash: "#/rankings", navKey: "nav.order", tabKey: "tab.order" },
  { id: "list", hash: "#/list", navKey: "nav.list", tabKey: "tab.list" },
];

const ICONS: Partial<Record<AppRoute, ReactNode>> = {
  form: <path d="M4 20h4L19 9l-4-4L4 16z" />,
  results: (
    <>
      <rect x="4" y="4" width="7" height="7" rx="2" />
      <rect x="13" y="4" width="7" height="7" rx="2" />
      <rect x="4" y="13" width="7" height="7" rx="2" />
      <rect x="13" y="13" width="7" height="7" rx="2" />
    </>
  ),
  rankings: <path d="M9 6h11M9 12h11M9 18h11M4 6h1M4 12h1M4 18h1" />,
  list: <path d="M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z" />,
};

export function Shell({ active, me, avatarId, listCount = 0, onNavigate, children }: ShellProps) {
  const { t } = useMockupI18n();
  const current = (id: AppRoute) =>
    active === id || (active === "course" && id === "results") || (active === "analysing" && id === "form")
      ? ("page" as const)
      : undefined;

  return (
    <div className={c("pg")}>
      <TopBar
        home="#/results"
        homeLabel="PodiGuide courses"
        onNavigate={onNavigate}
        nav={
          <nav className={c("nav")} aria-label="Main">
            {NAV_ITEMS.map((item) => (
              <a key={item.id} data-tip={`nav-${item.id}`} aria-current={current(item.id)} {...linkTo(item.hash, onNavigate)}>
                {t(item.navKey)}
                {item.id === "list" && listCount > 0 && <span className={c("pill-n")}>{listCount}</span>}
              </a>
            ))}
          </nav>
        }
      >
        <LangMenu />
        <NotificationsBell signedIn={Boolean(me)} />
        <a className={c("ib me")} aria-label={t("account")} {...linkTo("#/me", onNavigate)}>
          <AnimalAvatar id={avatarId} size={40} />
        </a>
      </TopBar>
      <main className={c("wrap")}>{children}</main>
      <nav className={c("tabbar")} aria-label="Sections">
        {NAV_ITEMS.map((item) => (
          <a key={item.id} data-tip={`nav-${item.id}`} aria-current={current(item.id)} {...linkTo(item.hash, onNavigate)}>
            <svg viewBox="0 0 24 24" aria-hidden="true">
              {ICONS[item.id]}
            </svg>
            {t(item.tabKey)}
          </a>
        ))}
      </nav>
    </div>
  );
}
