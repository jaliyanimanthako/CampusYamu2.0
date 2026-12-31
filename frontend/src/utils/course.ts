import {
  BAND_ORDER,
  type BandKey,
  type CourseRow,
  type RankingSuggestion,
  type RecommendationReport,
} from "../api/types.ts";

export interface BandMeta {
  id: BandKey;
  label: string;
  desc: string;
  color: string;
}

export const BANDS: readonly BandMeta[] = [
  {
    id: "strong",
    label: "Strong",
    desc: "Your Z-score has cleared the cut-off in past years",
    color: "var(--blue)",
  },
  {
    id: "competitive",
    label: "Competitive",
    desc: "Close to the cut-off: could go either way",
    color: "var(--lav)",
  },
  {
    id: "reach",
    label: "Reach",
    desc: "Somewhat below recent cut-offs",
    color: "var(--mustard)",
  },
  {
    id: "unlikely",
    label: "Unlikely",
    desc: "Well below recent cut-offs",
    color: "color-mix(in srgb, var(--ink) 22%, var(--bg))",
  },
  {
    id: "rarely_selected",
    label: "Rarely selected",
    desc: "No one from your district was selected in the last 5 published years",
    color: "var(--rare)",
  },
  {
    id: "no_history",
    label: "No history",
    desc: "No past cut-offs to compare",
    color: "var(--line)",
  },
] as const;

/** The bands to show: "Rarely selected" only for a student who has such courses. */
export const bandsIn = (report: RecommendationReport): BandMeta[] =>
  BANDS.filter((b) => b.id !== "rarely_selected" || (report.bands[b.id]?.length ?? 0) > 0);

type Chance = { band: BandKey; new_course?: unknown };

/** What the card's tag says and its colour: the band, or "New course" for one without any published year. */
export const chanceLabel = (r: Chance): string => (r.new_course ? "New course" : bandLabel(r.band));
export const chanceClass = (r: Chance): string => (r.new_course ? "b-new" : `b-${r.band}`);

/** The card's tint: rarely selected, new, or from outside the student's stream. */
export const cardTint = (r: Chance, outside: string | null): string | null =>
  r.band === "rarely_selected" ? "rare" : r.new_course ? "fresh" : outside && "other";

export const NEW_COURSE_NOTE = "New course: no past cut-offs yet, so we can’t estimate your chance.";

/** "no one from Mannar was selected in the last 5 published years" for a rarely selected course, else null. */
export function rareNote(report: RecommendationReport, course: { band: BandKey }): string | null {
  if (course.band !== "rarely_selected") return null;
  return `no one from ${report.profile.admission_district || "your district"} was selected in the last 5 published years`;
}

export const FORM_STEPS = ["Subjects", "Scores", "Home", "Interests"] as const;

export const bandLabel = (id: BandKey): string => BANDS.find((b) => b.id === id)?.label ?? "";

/** The analysing screen's steps, in the order the pipeline runs them (POST /v1/recommendations/stream). */
export const ANALYSING_AGENTS = [
  { id: "eligibility", k: "Eligibility", d: "subject rules", msg: "Checking your subjects against every course's rules" },
  { id: "travel", k: "Travel", d: "from home", msg: "Measuring the road from your home to each campus" },
  { id: "zscore", k: "Z-score", d: "past cut-offs", msg: "Comparing your Z-score with six years of cut-offs" },
  { id: "interests", k: "Interests", d: "what you like", msg: "Matching courses to what you want to study" },
  { id: "ranking", k: "Ranking", d: "best order", msg: "Balancing chances, interests and distance" },
] as const;

export const RANKING_MODES = [
  { id: "zscore", label: "By chance" },
  { id: "stream", label: "My stream" },
  { id: "preference", label: "By interest" },
  { id: "distance", label: "Balanced" },
] as const;

export type RankingMode = (typeof RANKING_MODES)[number]["id"];

export type CourseArea =
  | "medicine"
  | "it"
  | "engineering"
  | "management"
  | "arts"
  | "science";

/** Map a course name to its illustration area (`public/figures/area-<area>.webp`). */
export function courseArea(name: string): CourseArea {
  const n = name.toLowerCase();
  if (/tourism|hospitality/.test(n)) return "management";
  if (/medicine|dental|nursing|pharm|health|veterinary|medical|physiotherapy|radiograph|laboratory/.test(n)) {
    return "medicine";
  }
  if (/computer|information|software|data science|ict|artificial/.test(n)) return "it";
  if (/engineer|technology|quantity|architect|design|surveying|town/.test(n)) return "engineering";
  if (/management|commerce|account|business|financ|marketing|tourism|estate|hospitality|logistic/.test(n)) {
    return "management";
  }
  if (/arts|law|language|social|music|dance|drama|media|translation|islamic|buddhist/.test(n)) return "arts";
  return "science";
}

export function fmtMinutes(m?: number | null): string {
  if (m == null || Number.isNaN(m)) return "—";
  if (Math.round(m) < 60) return `${Math.round(m)} min`;
  const all = Math.round(m);
  return `${Math.floor(all / 60)} h ${pad2(all % 60)}`;
}

/** How far above (+) or below (−) the cut-off a Z-score is. */
export function fmtMargin(m: number): string {
  return `${m >= 0 ? "+" : "\u2212"}${Math.abs(m).toFixed(3)}`;
}

export function abbrevSubject(s: string): string {
  return s
    .split(/\s+/)
    .map((w) => w[0] ?? "")
    .join("")
    .slice(0, 4);
}

export function pad2(n: number): string {
  return String(n).padStart(2, "0");
}

/**
 * Clean up PDF-extracted Unicode artifacts, Private Use Area glyphs (e.g. Wingdings bullets),
 * replacement characters (U+FFFD), ligatures, and control chars for clean UI rendering.
 */
export function sanitizeDisplayText(text?: string | null): string {
  if (!text) return "";
  return text
    .replace(/\u00A0/g, " ")
    .replace(/[\u200B-\u200D\uFEFF]/g, "")
    .replace(/[\x00-\x08\x0B\x0C\x0E-\x1F\x7F]/g, "")
    .replace(/ﬁ/g, "fi")
    .replace(/ﬂ/g, "fl")
    .replace(/ﬀ/g, "ff")
    .replace(/ﬃ/g, "ffi")
    .replace(/ﬄ/g, "ffl")
    .replace(/<br\s*\/?>/gi, "\n")
    .replace(/<\/?(?:sup|sub)>/gi, "")
    .replace(/^([\t ]*[-*][\t ]+)#{1,6}[\t ]+/gm, "$1")
    .replace(/[\t ]+#(?=[\t ]*$)/gm, "")
    .replace(/^[\t ]*[\uE000-\uF8FF][\t ]*/gm, "- ")
    .replace(/[\uE000-\uF8FF]/g, "•")
    .replace(/\s+—\s+/g, ", ")
    .replace(/—/g, ", ")
    .replace(/\uFFFD+/g, "")
    .replace(/[ \t]{2,}/g, " ")
    .trim();
}

/** The handbook lists each course under a stream: 2.2.1 Arts, 2.2.2 Commerce, … and 2.2.8 for several streams. */
const SECTION_STREAMS = [
  "Arts",
  "Commerce",
  "Biological Science",
  "Physical Science",
  "Engineering Technology",
  "Biosystems Technology",
  "Information Communication Technology",
];

/** The stream the handbook lists a course under, "common" for several streams, null when we don't know. */
function listedUnder(
  report: RecommendationReport,
  course: { course_code: string; details_block?: unknown },
): string | null {
  const blocks = report.course_details?.[course.course_code]?.blocks;
  const block = blocks?.[typeof course.details_block === "number" ? course.details_block : 0];
  const part = Number(/^2\.2\.(\d+)/.exec(block?.section ?? "")?.[1]);
  return part === 8 ? "common" : (SECTION_STREAMS[part - 1] ?? null);
}

/**
 * The student's courses that the handbook lists under their own stream, highest last cut-off first. Those without a
 * cut-off come later, the rarely selected ones last; new courses have their own box above the orders. Empty when none has one (a search without a Z-score), as there is nothing to order by.
 */
export function ownStreamOrder(report: RecommendationReport): RankingSuggestion[] {
  const cutoff = (r: CourseRow) => r.latest_cutoff ?? -1e9;
  const rare = (r: CourseRow) => Number(r.band === "rarely_selected");
  const rows = BAND_ORDER.flatMap((b) => report.bands[b] ?? []).filter(
    (r) => !r.new_course && listedUnder(report, r) === report.profile.stream,
  );
  if (!rows.some((r) => r.latest_cutoff != null)) return [];
  return rows
    .sort((a, b) => rare(a) - rare(b) || cutoff(b) - cutoff(a) || (a.car_min ?? 1e9) - (b.car_min ?? 1e9))
    .map((r, i) => ({ ...r, position: i + 1 }));
}

/** An interest mark from here up counts as a close match when the report does not say (its `min_mark`). */
const CLOSE_MATCH = 5;
export const closeMatch = (report: RecommendationReport): number => Number(report.preferences?.min_mark ?? CLOSE_MATCH);

/** New courses can't be ranked (no cut-off yet): the ones close to the student's interests, best first, and the others. */
export function newCourses(report: RecommendationReport): { close: CourseRow[]; others: CourseRow[] } {
  const rows = (report.bands.no_history ?? []).filter((r) => r.new_course);
  const mark = (r: CourseRow) => r.preference_score ?? -1e9;
  const isClose = (r: CourseRow) => mark(r) >= closeMatch(report);
  return {
    close: rows.filter(isClose).sort((a, b) => mark(b) - mark(a) || (a.car_min ?? 1e9) - (b.car_min ?? 1e9)),
    others: rows.filter((r) => !isClose(r)),
  };
}

/** "Common course" or "Arts course" when the handbook lists the course outside the student's own stream, else null. */
export function outsideStream(
  report: RecommendationReport,
  course: { course_code: string; details_block?: unknown },
): string | null {
  const stream = listedUnder(report, course);
  if (stream === "common") return "Common course";
  return stream && stream !== report.profile.stream ? `${stream} course` : null;
}
