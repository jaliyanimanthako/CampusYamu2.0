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

export const ADMIN_API_BASE = "/admin/v1";

export function createAdminSupabaseClient(url: string, key: string): SupabaseClient {
  return createClient(url, key, {
    auth: {
      storageKey: "cy.admin.auth",
      persistSession: true,
      autoRefreshToken: true,
    },
  });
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
