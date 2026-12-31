/** First-visit tips: which pages' tips this browser has already shown. */
export type TipPage = "form" | "results" | "course" | "rankings" | "list";

const KEY = "cy_tips_seen";
const ALL = "all";

function read(): string[] {
  try {
    const value: unknown = JSON.parse(window.localStorage.getItem(KEY) ?? "[]");
    return Array.isArray(value) ? value.map(String) : [];
  } catch {
    return [];
  }
}

function write(pages: string[]) {
  try {
    window.localStorage.setItem(KEY, JSON.stringify(pages));
  } catch {
    // ignore storage errors
  }
}

export const tipsSeen = (page: TipPage) => read().some((p) => p === page || p === ALL);
export const markTipsSeen = (page: TipPage) => write([...new Set([...read(), page])]);
export const skipAllTips = () => write([ALL]);
export const showTipsAgain = () => write([]);
