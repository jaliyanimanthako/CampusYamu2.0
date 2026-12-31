import type { CourseRow, RankingSuggestion, RecommendationReport } from "../api/types.ts";
import { BANDS, closeMatch, fmtMinutes, type RankingMode } from "./course.ts";

const INTRO: Record<RankingMode, string> = {
  zscore:
    "The hardest courses to get into come first and the safer ones follow. Aiming high at the top never hurts your chances for the courses below.",
  stream: "Only the courses the handbook lists under your stream, highest cut-off last year first.",
  preference: "The courses closest to your interests come first.",
  distance: "Your interests, the cut-offs and the travel time, weighed together.",
};

export interface OrderAdvice {
  summary: string;
  points: [title: string, text: string][];
}

/**
 * Advice on one suggested order: the AI's when this search used AI, else worked out from the student's own results.
 * An order without any Strong course always says so, whatever the AI wrote.
 */
export function orderAdvice(
  report: RecommendationReport,
  mode: RankingMode,
  list: RankingSuggestion[],
  courseByCode: Map<string, CourseRow>,
): OrderAdvice {
  if (list.length === 0) return { summary: INTRO[mode], points: [] };
  const named = (r: { course_name: string; university: string | null }) => `${r.course_name} (${r.university ?? "university not available"})`;
  const at = (r: RankingSuggestion) => `no. ${list.indexOf(r) + 1}`;
  const highest = <T extends { latest_cutoff?: number | null }>(rows: T[]) =>
    [...rows].sort((a, b) => (b.latest_cutoff ?? -1e9) - (a.latest_cutoff ?? -1e9));
  const points: OrderAdvice["points"] = [];
  // never point to a course nobody from the district has been selected for lately
  const hopeful = list.filter((s) => s.band !== "rarely_selected");

  const mix = BANDS.map((b) => [list.filter((s) => s.band === b.id).length, b.label] as const)
    .filter(([n]) => n > 0)
    .map(([n, label]) => `${n} ${label}`);
  const summary = `${INTRO[mode]} Chances in this list: ${mix.join(", ")}.`;

  let saferNames: string[] = [];
  const strong = highest(list.filter((s) => s.band === "strong"));
  if (strong.length > 0) {
    points.push(["If you want a safer choice", `${named(strong[0])}, ${at(strong[0])}, is a Strong chance with a high cut-off.`]);
  } else {
    const others = highest([...courseByCode.values()].filter((r) => r.band === "strong")).slice(0, 2);
    saferNames = others.map((r) => r.course_name);
    points.push([
      "If you want a safer choice",
      others.length > 0
        ? `None of these is a Strong chance. Add one below them, such as ${others.map(named).join(" or ")}.`
        : "None of these is a Strong chance, so list as many courses as you would accept.",
    ]);
  }

  const near = hopeful.filter((s) => s.car_min != null).sort((a, b) => (a.car_min ?? 0) - (b.car_min ?? 0))[0];
  if (near) {
    points.push([
      "If being close to home matters more",
      `${named(near)}, ${at(near)}, is the nearest here: ${fmtMinutes(near.car_min)} by car.`,
    ]);
  }

  if (mode === "preference") {
    const top = highest(list)[0];
    if (top.latest_cutoff != null) {
      points.push([
        "If a high-demand course matters more",
        `${named(top)}, ${at(top)}, had the highest cut-off here: ${top.latest_cutoff.toFixed(4)}.`,
      ]);
    }
  } else if (hopeful.some((s) => s.preference_score != null)) {
    const best = [...hopeful].sort((a, b) => (b.preference_score ?? -1e9) - (a.preference_score ?? -1e9))[0];
    const close = closeMatch(report);
    points.push([
      "If studying what you like matters more",
      (best.preference_score ?? 0) >= close
        ? `${named(best)}, ${at(best)}, is the closest to your interests.`
        : "None of these is a close match to what you wrote. See By interest.",
    ]);
  }

  const tests = [...new Set(list.filter((s) => courseByCode.get(s.uni_code)?.aptitude_test).map((s) => s.course_name))];
  if (tests.length > 0) {
    const names = tests.length > 3 ? `${tests.slice(0, 2).join(", ")} and ${tests.length - 2} more` : tests.join(", ").replace(/, ([^,]*)$/, " and $1");
    points.push(["Aptitude tests", `${names} ${tests.length === 1 ? "has" : "have"} an aptitude or practical test. Check the date early.`]);
  }

  const ai = report.rankings.distance?.feedback?.orders?.[mode];
  if (!ai) return { summary, points };
  const aiPoints = ai.points.map((p): [string, string] => [p.title, p.text]);
  const saysIt = saferNames.some((name) => aiPoints.some(([, text]) => text.includes(name)));
  return { summary: ai.summary, points: strong.length > 0 || saysIt ? aiPoints : [points[0], ...aiPoints] };
}
