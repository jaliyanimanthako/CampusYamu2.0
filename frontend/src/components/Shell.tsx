import type { ReactNode } from "react";
import type { Me } from "../api/types.ts";
import { useMockupI18n } from "../i18n/mockupI18n.tsx";
import { ThemeToggleButton } from "../theme/appTheme.tsx";
import { AnimalAvatar, type AvatarId } from "./AnimalAvatar.tsx";
import { BrandMark } from "./BrandMark.tsx";
import { LangMenu } from "./LangMenu.tsx";
import { NotificationsBell } from "./NotificationsBell.tsx";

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

function MobileIcon({ id }: { id: AppRoute }) {
  switch (id) {
    case "form":
      return (
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
          <path d="M4 20h4L19 9l-4-4L4 16z" />
        </svg>
      );
    case "results":
      return (
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7">
          <rect x="4" y="4" width="7" height="7" rx="2" />
          <rect x="13" y="4" width="7" height="7" rx="2" />
          <rect x="4" y="13" width="7" height="7" rx="2" />
          <rect x="13" y="13" width="7" height="7" rx="2" />
        </svg>
      );
    case "rankings":
      return (
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round">
          <path d="M9 6h11M9 12h11M9 18h11M4 6h1M4 12h1M4 18h1" />
        </svg>
      );
    case "list":
      return (
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
          <path d="M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z" />
        </svg>
      );
    default:
      return (
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
          <path d="M21 12a8 8 0 0 1-11.6 7.1L4 20l1-4.4A8 8 0 1 1 21 12z" />
        </svg>
      );
  }
}

export function Shell({ active, me, avatarId, listCount = 0, onNavigate, children }: ShellProps) {
  const { t } = useMockupI18n();
  const chatUsage = me?.usage?.chat;
  const pct = chatUsage && chatUsage.limit > 0 ? Math.min(100, (chatUsage.used / chatUsage.limit) * 100) : 0;

  return (
    <>
      <div className="wrap">
        <header className="topbar">
          <div className="nav-inner">
            <BrandMark href="#/results" onClick={() => onNavigate("#/results")} />
            <nav className="nav" aria-label="Main navigation">
              {NAV_ITEMS.map((item) => {
                const isActive = active === item.id || (active === "course" && item.id === "results");
                return (
                  <a
                    key={item.id}
                    href={item.hash}
                    className={isActive ? "active" : ""}
                    onClick={(e) => {
                      e.preventDefault();
                      onNavigate(item.hash);
                    }}
                  >
                    {t(item.navKey)}
                    {item.id === "list" && listCount > 0 && (
                      <span
                        className="num"
                        style={{
                          marginLeft: 6,
                          padding: "1px 7px",
                          borderRadius: 999,
                          fontSize: 11,
                          fontWeight: 700,
                          background: isActive ? "var(--blue)" : "var(--lilac)",
                          color: isActive ? "#fff" : "var(--ink)",
                        }}
                      >
                        {listCount}
                      </span>
                    )}
                  </a>
                );
              })}
            </nav>
            <div className="nav-right">
              <ThemeToggleButton />
              <LangMenu />
              <NotificationsBell signedIn={Boolean(me)} />
              {chatUsage && chatUsage.limit > 0 && (
                <span className="usage" title={t("usage.title")}>
                  <span className="bar">
                    <i style={{ width: `${pct}%` }} />
                  </span>
                  <span className="num">
                    {t("usage.today", { used: chatUsage.used, limit: chatUsage.limit })}
                  </span>
                </span>
              )}
              <a
                className="avatar"
                href="#/me"
                aria-label={t("account")}
                onClick={(e) => {
                  e.preventDefault();
                  onNavigate("#/me");
                }}
              >
                <AnimalAvatar id={avatarId} size={40} />
              </a>
            </div>
          </div>
        </header>
        <main className="page view-enter">{children}</main>
      </div>

      <nav className="tabbar" aria-label="Sections">
        {NAV_ITEMS.map((item) => {
          const isActive = active === item.id || (active === "course" && item.id === "results");
          return (
            <a
              key={item.id}
              href={item.hash}
              className={isActive ? "active" : ""}
              onClick={(e) => {
                e.preventDefault();
                onNavigate(item.hash);
              }}
            >
              <span className="ic">
                <MobileIcon id={item.id} />
              </span>
              <span>{t(item.tabKey)}</span>
            </a>
          );
        })}
      </nav>
    </>
  );
}
