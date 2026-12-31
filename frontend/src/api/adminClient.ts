import { createClient, type SupabaseClient } from "@supabase/supabase-js";

export interface AdminAuthConfig {
  methods: string[];
  supabase_url?: string | null;
  supabase_key?: string | null;
}

export interface AdminMe {
  id: string;
  email?: string;
  via: "supabase" | "test" | string;
}

export interface AdminYearRef {
  key: string;
  year: string;
}

export interface AdminStatus {
  year?: string | null;
  key?: string | null;
  live_year?: string | null;
  stage: string;
  book?: string | null;
  spent_usd?: number;
  limit_usd?: number;
  waiting?: string | null;
  years?: AdminYearRef[];
  change_summary?: string[];
  tests?: { summary?: string; failures?: unknown[] } | null;
  todo?: string[];
  backup?: string | null;
  error?: string;
}

export interface AdminRun {
  id: string;
  state: "running" | "done" | "failed" | string;
  kind?: string;
}

export interface AdminBookUpload {
  name: string;
  size: number;
  year?: string | null;
}

export interface AdminFinding {
  id: string;
  page: string | number;
  title: string;
  kind: string;
  item: string;
  explanation: string;
  extracted?: string | null;
  pdf?: string | null;
  ack?: { verdict: "ok" | "real"; note?: string } | null;
}

export interface AdminIssue {
  level: "blocking" | "warning" | "note" | string;
  message: string;
}

export interface AdminCard {
  id: string;
  title: string;
  status: "pending" | "approved" | "rejected" | "stale" | string;
  review_status?: string;
  blocked?: boolean;
  text: string;
  plain: string[];
  eligible: string[];
  not_eligible: string[];
  issues: AdminIssue[];
}

export interface AdminCategory {
  code: string;
  name: string;
  accepted?: boolean;
  marks: Record<string, number>;
  copied_from?: string | null;
}

export interface AdminReview {
  available: boolean;
  open?: { findings: number; cards: number; categories: number };
  findings: AdminFinding[];
  cards: AdminCard[];
  categories: AdminCategory[];
  error?: string;
}

export interface AdminEdition {
  name: string;
  academic_year: string;
  created: string;
  reason: string;
}

export interface AdminEditionsResponse {
  live_year?: string | null;
  editions: AdminEdition[];
  error?: string;
}

export interface AdminUsageResponse {
  unavailable?: string;
  days: number;
  langfuse?: string | null;
  totals: {
    cost_today: number;
    cost_7d: number;
    cost_period: number;
    students_today: number;
    students_7d: number;
    students_period: number;
    chats_7d: number;
    recommendations_7d: number;
    career_7d: number;
  };
  health: {
    errors: number;
    warnings: number;
    calls: number;
    problems: { level: string; feature: string; count: number }[];
  };
  daily: {
    date: string;
    cost: number;
    runs: number;
    students: number;
    by_feature?: Record<string, number>;
  }[];
  features: {
    feature: string;
    audience: string;
    runs: number;
    cost: number;
    avg_cost: number;
    p95_latency_s?: number | null;
  }[];
  models: {
    model: string;
    calls: number;
    input_tokens: number;
    output_tokens: number;
    cost: number;
  }[];
  students: {
    student: string;
    chat: number;
    recommendations: number;
    career: number;
    cost: number;
    last_day: string;
  }[];
  handbook_update?: {
    year: string;
    estimate_usd: number;
    actual?: { cost: number; calls: number } | null;
    steps?: {
      step: string;
      estimate_usd?: number | null;
      approximate?: string | null;
      at: string;
    }[];
  } | null;
}

export interface AdminSetupStatus {
  ready: boolean;
  problems?: string[];
  database?: string;
  supabase_secret_key?: boolean;
}

export interface AdminAuditEntry {
  at: string;
  admin: string;
  via: string;
  email?: string | null;
  action: string;
  target_user?: string | null;
  reason?: string | null;
  detail: Record<string, unknown>;
}

export interface AdminUserSummary {
  id: string;
  email?: string | null;
  name?: string | null;
  avatar_url?: string | null;
  avatar?: string | null;
  providers: string[];
  role: "admin" | "student";
  status: "active" | "suspended";
  suspended_until?: string | null;
  status_reason?: string | null;
  created_at?: string | null;
  last_sign_in_at?: string | null;
  last_active?: string | null;
  plan?: string | null;
}

export interface AdminUserList {
  users: AdminUserSummary[];
  total: number;
  page: number;
  per_page: number;
}

/** GET /users/sharing: accounts that searched with several students' results (measure only). */
export interface AdminSharedAccount {
  user: Partial<AdminUserSummary> & { id: string };
  profiles: number;
  cores: number;
  searches: number;
  first_seen: string | null;
  last_seen: string | null;
}

export interface AdminSharedAccounts {
  accounts: AdminSharedAccount[];
  min_profiles: number;
  days: number;
}

/** GET /deploy (docs/ADMIN_API.md, section 16). */
export interface AdminDeployCommit {
  commit: string;
  author: string;
  date: string;
  title: string;
}

export interface AdminDeployRun {
  at: string;
  status: "deployed" | "up_to_date" | "blocked" | "rolled_back" | "failed" | string;
  message: string | null;
  from: string | null;
  to: string | null;
  by: string | null;
}

export interface AdminDeploy {
  state: "idle" | "requested" | "running" | "unavailable";
  can_deploy: boolean;
  why_not: string | null;
  /** After a failed check only checked_at, branch and error are there. */
  pending: {
    checked_at: string;
    branch: string;
    error: string | null;
    server?: AdminDeployCommit;
    newest?: AdminDeployCommit;
    up_to_date?: boolean;
    commits?: AdminDeployCommit[];
    commit_count?: number;
    by_hand?: { migrations: string[]; settings: string[]; systemd: string[] };
    refills_neo4j?: boolean;
    longer_build?: boolean;
  } | null;
  running: { step: string; label: string; to: string | null; started_at: string; by: string | null } | null;
  last: AdminDeployRun | null;
  history: AdminDeployRun[];
  nightly: { on: boolean | null; next: string };
  warnings: string[];
}

export interface AdminUserUsageToday {
  used: number;
  limit: number;
  bonus?: number;
  month_used?: number;
  month_limit?: number;
}

export interface AdminQuotaGrant {
  id: string;
  action: string;
  extra: number;
  starts_at?: string;
  ends_at: string;
  reason?: string;
  granted_by?: string;
  revoked_at?: string | null;
}

export interface AdminSubscription {
  id: string;
  plan_id: string;
  plan_name?: string;
  status: string;
  source?: string;
  starts_at?: string;
  ends_at?: string | null;
  reason?: string;
}

export interface AdminUserDetail extends Omit<AdminUserSummary, "plan"> {
  supabase_banned_until?: string | null;
  usage: {
    today: Record<string, AdminUserUsageToday>;
    last_7_days: Record<string, number>;
    last_30_days: Record<string, number>;
    by_day: { day: string; action: string; used: number }[];
  };
  quota_grants: AdminQuotaGrant[];
  saved_search?: Record<string, unknown> | null;
  chats: { count: number; last_at?: string | null };
  audit: AdminAuditEntry[];
  plan: {
    id: string;
    name: string;
    source: "subscription" | "default";
    status: string | null;
    ends_at: string | null;
  };
  subscriptions: AdminSubscription[];
}

export interface AdminUserActionResult {
  done: boolean;
  user: AdminUserSummary;
  notes: string[];
}

export interface AdminPlanLimit {
  day: number | null;
  month: number | null;
}

export interface AdminPlan {
  id: string;
  name: string;
  description?: string | null;
  price_lkr?: number | null;
  price_usd?: number | null;
  billing_interval?: "month" | "year" | null;
  limits: Record<string, AdminPlanLimit>;
  active: boolean;
  is_default: boolean;
  sort: number;
  subscribers?: number | null;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface AdminBillingSummary {
  default_plan: { id: string; name: string };
  subscribers: {
    plan_id: string;
    plan_name: string;
    total: number;
    by_status: Record<string, number>;
  }[];
  total_subscribers: number;
  manual: number;
  ending_in_7_days: {
    user_id: string;
    email?: string | null;
    plan_id: string;
    plan_name?: string;
    ends_at: string;
    status: string;
  }[];
  ended_last_30_days: number;
  revenue: Record<string, unknown> | null;
  notes: string[];
}

export interface AdminSiteSwitch<T = Record<string, unknown>> {
  value: T;
  updated_by?: string | null;
  updated_at?: string | null;
}

export interface AdminSiteFeature {
  feature: string;
  paused: boolean;
  by?: "admin" | "budget" | null;
  message?: string | null;
  until?: string | null;
}

export interface AdminAnnouncement {
  id: string;
  text_en: string;
  text_si?: string | null;
  text_ta?: string | null;
  level: "info" | "warning";
  starts_at?: string | null;
  ends_at?: string | null;
  dismissible: boolean;
  active?: boolean;
}

export interface AdminCostsStatus {
  today_usd: number;
  month_usd: number;
  budget?: {
    daily_usd?: number | null;
    monthly_usd?: number | null;
    alert_at?: number[];
    auto_pause?: string[];
  } | null;
  day_percent?: number | null;
  month_percent?: number | null;
  level: "ok" | "warning" | "over" | "unknown";
}

export interface AdminSiteOverview {
  maintenance: AdminSiteSwitch<{ on: boolean; message?: string | null }>;
  signups: AdminSiteSwitch<{ paused: boolean; since?: string | null }>;
  languages: AdminSiteSwitch<{ si: boolean; ta: boolean }>;
  features: AdminSiteFeature[];
  announcements: AdminAnnouncement[];
  costs: AdminCostsStatus;
  notes: string[];
}

export interface AdminCostRow {
  name: string;
  cost_usd: number;
  calls: number;
  input_tokens: number;
  output_tokens: number;
}

export interface AdminCosts {
  days: number;
  status: AdminCostsStatus;
  total_usd: number;
  /** Only the days with a call, oldest first. */
  by_day: { day: string; cost_usd: number }[];
  by_feature: AdminCostRow[];
  by_model: AdminCostRow[];
  unpriced_models: { model: string; calls: number }[];
  alerts: { at: string; action: string; detail: Record<string, unknown> }[];
  notes: string[];
}

export const ADMIN_API_BASE = "/admin/v1";

let cachedAdminClient: { key: string; client: SupabaseClient } | null = null;

export function createAdminSupabaseClient(url: string, key: string): SupabaseClient {
  const cacheKey = `${url}::${key}`;
  if (cachedAdminClient && cachedAdminClient.key === cacheKey) {
    return cachedAdminClient.client;
  }
  const client = createClient(url, key, {
    auth: {
      storageKey: "cy.admin.auth",
      persistSession: true,
      autoRefreshToken: true,
    },
  });
  cachedAdminClient = { key: cacheKey, client };
  return client;
}

export function buildQuery(params: Record<string, string | number | null | undefined>): string {
  const sp = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v != null && v !== "") sp.set(k, String(v));
  }
  const s = sp.toString();
  return s ? `?${s}` : "";
}

export async function adminFetch(
  path: string,
  sb: SupabaseClient | null,
  init: RequestInit = {},
  onAuthFailure?: (msg: string) => void,
): Promise<Response> {
  const headers = new Headers(init.headers);
  if (sb) {
    const { data } = await sb.auth.getSession();
    if (data.session?.access_token && !headers.has("Authorization")) {
      headers.set("Authorization", `Bearer ${data.session.access_token}`);
    }
  }
  const res = await fetch(`${ADMIN_API_BASE}${path}`, { ...init, headers });
  if (sb && (res.status === 401 || res.status === 403)) {
    const body = (await res.clone().json().catch(() => ({}))) as { errors?: string[] };
    const msg =
      res.status === 401
        ? "Your sign-in has ended. Sign in again."
        : (body.errors ?? []).join("; ") || "Not authorized as an admin.";
    onAuthFailure?.(msg);
  }
  return res;
}

export async function adminApi<T>(
  path: string,
  sb: SupabaseClient | null,
  body?: unknown,
  onAuthFailure?: (msg: string) => void,
): Promise<T> {
  const init: RequestInit = body
    ? {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }
    : {};
  const res = await adminFetch(path, sb, init, onAuthFailure);
  const data = (await res.json().catch(() => ({}))) as T & { errors?: string[] };
  if (!res.ok) {
    throw new Error((data.errors ?? []).join("; ") || res.statusText || `HTTP ${res.status}`);
  }
  return data;
}
