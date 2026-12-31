import shared from "./shared.module.css";

type Sheet = Readonly<Record<string, string>>;

function pick(sheets: Sheet[]) {
  return (...names: (string | false | null | undefined)[]): string => {
    const out: string[] = [];
    for (const name of names.filter(Boolean).join(" ").split(/\s+/)) {
      if (!name) continue;
      const found = sheets.map((s) => s[name]).filter(Boolean);
      if (!found.length && import.meta.env.DEV) console.warn(`cx: no style called "${name}"`);
      out.push(...found);
    }
    return out.join(" ");
  };
}

/**
 * Class names for the student pages. `const c = cx(page)` then `c("btn small", on && "mine")`: every name is looked up
 * in the shared styles and in the page's own, so a page can add to a shared part. Import this file before the page's
 * module, so that the page's rules come after the shared ones.
 */
export const cx = (...sheets: Sheet[]) => pick([shared, ...sheets]);

/** The same for a page that brings its own menu bar and buttons (home, sign-in): only its own styles. */
export const only = (...sheets: Sheet[]) => pick(sheets);
