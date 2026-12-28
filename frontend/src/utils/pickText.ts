/** The text in the student's language, or English when there is none for it. */
export function pickText(lang: string, en: string, si?: string | null, ta?: string | null): string {
  if (lang === "si" && si) return si;
  if (lang === "ta" && ta) return ta;
  return en;
}
