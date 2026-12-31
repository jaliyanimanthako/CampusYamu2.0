import type { components } from "./schema.d.ts";

export type SubjectGrade = components["schemas"]["SubjectGrade"];
export type RecommendationRequest = components["schemas"]["RecommendationRequest"];
export type ChatTurn = components["schemas"]["ChatTurn"];
export type ChatCourse = components["schemas"]["ChatCourse"];
export type ChatRequest = Omit<components["schemas"]["ChatRequest"], "course"> & {
  course?: ChatCourse | null;
  uni_code?: string | null;
};
export type CareerOutlookSummary = components["schemas"]["CareerOutlookSummary"];
export type CareerJob = components["schemas"]["CareerJob"];
export type CareerStatus = components["schemas"]["CareerStatus"];
export type CareerResearchRequest = components["schemas"]["CareerResearchRequest"];
export type CareerResearchResponse = components["schemas"]["CareerResearchResponse"];
export type ChatSource = components["schemas"]["ChatSource"];
export type ChatResponse = Omit<components["schemas"]["ChatResponse"], "status"> & {
  status: "answered" | "partly_answered" | "not_in_sources" | "out_of_scope";
  usage?: Usage | null;
};
export type StreamHint = components["schemas"]["StreamHint"];
export type Options = components["schemas"]["Options"] & {
  /** The handbook in use now; a report from another one is out of date. */
  handbook_year?: string | null;
  llm_provider?: string;
  preference_engine?: string;
  preference_ai_available?: boolean;
};
export type Health = components["schemas"]["Health"];
export type ErrorResponse = components["schemas"]["ErrorResponse"];

export type BandKey = "strong" | "competitive" | "reach" | "unlikely" | "rarely_selected" | "no_history";

export const BAND_ORDER: readonly BandKey[] = [
  "strong",
  "competitive",
  "reach",
  "unlikely",
  "rarely_selected",
  "no_history",
] as const;

export interface CutoffYear {
  academic_year: string;
  cutoff?: number | null;
  status?: string | null;
}

export interface CourseRow {
  uni_code: string;
  course_code: string;
  course_name: string;
  university: string | null;
  band: BandKey;
  site?: string | null;
  site_district?: string | null;
  group?: "can_apply" | "with_conditions" | string;
  aptitude_test?: boolean;
  ol_met?: string[];
  ol_failed?: string[];
  ol_unknown?: string[];
  proposed_intake?: number | null;
  latest_cutoff?: number | null;
  latest_year?: string | null;
  predicted_cutoff?: number | null;
  uncertainty?: number | null;
  expected_margin?: number | null;
  years_met?: number | null;
  years_compared?: number | null;
  reason?: string | null;
  zscore_note?: string | null;
  /** The years nobody from the district was selected (band `rarely_selected` only). */
  nqc_years?: string[] | null;
  /** Nothing was ever published for it, not even NQC (band `no_history` only). */
  new_course?: boolean;
  car_min?: number | null;
  bus_min_est?: number | null;
  road_km?: number | null;
  same_district?: boolean;
  preference_score?: number | null;
  details_block?: number | null;
  forecast_year?: string | null;
  /** Past cut-offs in the student's district, oldest first; `cutoff` is null for a year with no number. */
  cutoff_history?: CutoffYear[] | null;
  [key: string]: unknown;
}

export interface RankingParts {
  interest: number;
  cutoff: number;
  distance: number;
}

export interface RankingSuggestion {
  position: number;
  uni_code: string;
  course_code: string;
  course_name: string;
  university: string | null;
  band: BandKey;
  latest_cutoff?: number | null;
  car_min?: number | null;
  bus_min_est?: number | null;
  preference_score?: number | null;
  flags?: string[];
  combined_score?: number | null;
  parts?: RankingParts | null;
  [key: string]: unknown;
}

export interface RankingCloseCall {
  ranks: string | number[];
  note: string;
}

export interface RankingPriority {
  label: string;
  advice: string;
}

export interface DistanceFeedback {
  summary?: string;
  course_notes?: Record<string, { note?: string }>;
  close_calls?: RankingCloseCall[];
  priorities?: RankingPriority[];
  /** The AI's advice on the other orders, by order id (zscore, stream, preference); none without AI. */
  orders?: Record<string, { summary: string; points: { title: string; text: string }[] }>;
}

export interface RankingList {
  title: string;
  total: number;
  suggestions: RankingSuggestion[];
  notes?: string[];
  feedback?: DistanceFeedback;
  analysis?: unknown;
}

export interface CourseDetailsBlock {
  title?: string;
  section?: string;
  pages?: number[];
  citation?: string;
  degree_programmes?: string[];
  duration?: string[];
  medium?: string[];
  notes?: string[];
  specializations?: Record<string, unknown>;
  text?: string;
}

export interface CourseDetailsEntry {
  course_name?: string;
  blocks?: CourseDetailsBlock[];
}

export interface ReportProfile {
  stream: string;
  al_results: [string, string][];
  common_general_test?: number;
  admission_district: string;
  home?: string;
  ol_results?: [string, string][];
  z_score?: number | null;
}

export interface ReportOrigin {
  town?: string;
  /** Reports saved before home towns replaced DS divisions. */
  ds_division?: string;
  district: string;
  province?: string;
  origin_id?: string;
}

export interface ReportCounts {
  can_apply?: number;
  with_conditions?: number;
  not_eligible?: number;
  band_strong?: number;
  band_competitive?: number;
  band_reach?: number;
  band_unlikely?: number;
  band_rarely_selected?: number;
  band_no_history?: number;
  [key: string]: number | undefined;
}

export interface ReportPreferences {
  text?: string;
  best_overall?: unknown[];
  [key: string]: unknown;
}

export interface RecommendationReport {
  /** The handbook these results come from, e.g. "2025/2026"; missing in results saved before it was kept. */
  handbook_year?: string;
  profile: ReportProfile;
  origin: ReportOrigin;
  counts: ReportCounts;
  /** A report saved before a band existed has no list for it. */
  bands: Partial<Record<BandKey, CourseRow[]>>;
  rankings: {
    zscore?: RankingList;
    preference?: RankingList;
    distance?: RankingList;
  };
  preferences?: ReportPreferences;
  course_details?: Record<string, CourseDetailsEntry>;
  notes?: string[];
}

export interface RecommendationResponse {
  report: RecommendationReport;
  used_llm: boolean;
}

export interface ChatSourceLink {
  id?: string;
  title?: string;
  url: string;
}

export interface CareerOverall {
  label?: string;
  summary?: string;
  confidence?: string;
  evidence_refs?: string[];
}

export interface Usage {
  used: number;
  limit: number;
  bonus?: number;
  month_used?: number;
  month_limit?: number;
}

export interface StudentPlanRef {
  id: string;
  name: string;
  source: "subscription" | "default";
  status: string | null;
  ends_at: string | null;
}

export interface PublicPlanLimit {
  day: number | null;
  month: number | null;
}

export interface PublicPlan {
  id: string;
  name: string;
  description?: string | null;
  price_lkr: number | null;
  price_usd: number | null;
  billing_interval: "month" | "year" | null;
  is_default: boolean;
  limits: Record<string, PublicPlanLimit>;
}

export interface SiteAnnouncement {
  id: string;
  text_en: string;
  text_si?: string | null;
  text_ta?: string | null;
  level: "info" | "warning";
  dismissible: boolean;
  starts_at?: string | null;
  ends_at?: string | null;
}

export interface RecentAnnouncement extends SiteAnnouncement {
  active: boolean;
}

export interface StudentNotification {
  id: string;
  kind: string;
  level: "info" | "warning";
  title_en: string;
  title_si?: string | null;
  title_ta?: string | null;
  body_en: string;
  body_si?: string | null;
  body_ta?: string | null;
  detail?: Record<string, unknown> | null;
  created_at: string;
  read_at?: string | null;
}

export interface NotificationsResponse {
  notifications: StudentNotification[];
  unread_count: number;
}

export interface UnreadCountResponse {
  unread_count: number;
}

export interface SiteStatus {
  maintenance: { on: boolean; message?: string | null };
  signups_open: boolean;
  languages: { en: boolean; si: boolean; ta: boolean };
  paused: Record<string, string>;
  announcements: SiteAnnouncement[];
}

export interface Me {
  user_id: string;
  /** Name from the sign-in (Google profile or sign-up form); null when there is none. */
  display_name?: string | null;
  /** First word of display_name ("Jaliya" from "Jaliya Nimantha"), for greetings. */
  first_name?: string | null;
  plan?: StudentPlanRef | null;
  usage: Record<string, Usage>;
}

export interface ChatSummary {
  uni_code: string;
  course_code: string;
  course_name: string;
  university: string;
  messages: number;
  created_at: string;
  updated_at: string;
}

export interface StoredMessage {
  seq: number;
  role: "user" | "assistant";
  content: string;
  sources: ChatSource[];
  created_at: string;
}

export interface ChatHistory {
  uni_code: string;
  course_code: string;
  course_name: string;
  university: string;
  messages: StoredMessage[];
  has_more: boolean;
}

export interface SavedResults {
  form: RecommendationRequest;
  report: RecommendationReport;
  used_llm: boolean;
  saved_at: string;
  handbook_year?: string | null;
  out_of_date?: boolean;
}

export interface Deleted {
  deleted: string;
}

export interface CourseList {
  uni_codes: string[];
  version: number;
  updated_at: string | null;
  not_in_results: string[];
}

export interface CourseListSave {
  uni_codes: string[];
  base_version: number;
}

export interface AuthUser {
  id: string;
  email: string;
  name?: string;
  avatar?: string;
}

export interface AuthResponse {
  access_token: string;
  token_type: string;
  user: AuthUser;
}

export interface RuntimeConfig {
  supabaseUrl?: string | null;
  supabaseKey?: string | null;
  apiBaseUrl?: string | null;
}

declare global {
  interface Window {
    CAMPUSYAMU_CONFIG?: RuntimeConfig;
  }
}

/** One finished (or started) pipeline step from POST /v1/recommendations/stream. */
export type ProgressStep = "eligibility" | "travel" | "zscore" | "interests" | "ranking";

export interface ProgressEvent {
  step: ProgressStep;
  status: "running" | "done" | "skipped";
  /** eligibility: courses whose rules were checked (126) and how many the student can apply for */
  courses_checked?: number;
  eligible?: number;
  /** travel: course offerings with a travel time */
  offerings?: number;
  /** zscore: courses analysed so far, of total */
  done?: number;
  total?: number;
}

