import { getAccessToken, getRuntimeConfig } from "../auth/supabase.ts";
import {
  buildMockCareerStatus,
  buildMockChatResponse,
  buildMockRecommendationResponse,
  deleteMockCourseList,
  getMockCourseList,
  MOCK_OPTIONS,
  saveMockCourseList,
  startMockCareerResearch,
} from "./mockData.ts";
import type {
  AuthResponse,
  AuthUser,
  CareerResearchRequest,
  CareerResearchResponse,
  CareerStatus,
  ChatHistory,
  ChatRequest,
  ChatResponse,
  ChatSummary,
  CourseList,
  CourseListSave,
  Deleted,
  Health,
  Me,
  Options,
  ProgressEvent,
  PublicPlan,
  RecommendationRequest,
  RecommendationResponse,
  SiteStatus,
  SavedResults,
} from "./types.ts";

export function getApiBaseUrl(): string {
  const configured = getRuntimeConfig().apiBaseUrl;
  if (configured) return configured.replace(/\/+$/, "");
  if (import.meta.env.DEV && typeof window !== "undefined" && window.location.port === "5173") {
    return "";
  }
  return "http://127.0.0.1:8780";
}

const DEMO_MODE_KEY = "campusyamu_demo_mode";

export function isDemoMode(): boolean {
  if ((import.meta.env.VITE_USE_MOCK as string | undefined)?.trim() === "true") {
    return true;
  }
  try {
    return window.sessionStorage.getItem(DEMO_MODE_KEY) === "true";
  } catch {
    return false;
  }
}

export function setDemoMode(enabled: boolean): void {
  try {
    if (enabled) {
      window.sessionStorage.setItem(DEMO_MODE_KEY, "true");
    } else {
      window.sessionStorage.removeItem(DEMO_MODE_KEY);
    }
  } catch {
    // Ignore storage errors
  }
}

export const DEFAULT_TIMEOUT_MS = 15_000;
export const HEAVY_TIMEOUT_MS = 95_000;

export class ApiError extends Error {
  readonly status: number;
  readonly errors: string[];
  readonly isTimeout: boolean;
  readonly isNetwork: boolean;
  readonly data?: unknown;

  constructor(
    status: number,
    errors: string[],
    options?: { isTimeout?: boolean; isNetwork?: boolean; data?: unknown },
  ) {
    super(errors[0] || `Request failed (${status})`);
    this.name = "ApiError";
    this.status = status;
    this.errors = errors;
    this.isTimeout = Boolean(options?.isTimeout);
    this.isNetwork = Boolean(options?.isNetwork);
    this.data = options?.data;
  }
}

interface RequestOptions extends RequestInit {
  timeoutMs?: number;
  includeApiKey?: boolean;
}

function buildUrl(path: string): string {
  const normalizedPath = path.startsWith("/") ? path : `/${path}`;
  return `${getApiBaseUrl()}${normalizedPath}`;
}

async function parseErrorBody(
  response: Response,
): Promise<{ errors: string[]; data?: unknown }> {
  try {
    const contentType = response.headers.get("content-type") || "";
    if (contentType.includes("application/json")) {
      const data = (await response.json()) as { errors?: unknown; detail?: unknown };
      if (Array.isArray(data.errors) && data.errors.length > 0) {
        return { errors: data.errors.map((e) => String(e)), data };
      }
      if (typeof data.detail === "string" && data.detail.trim()) {
        return { errors: [data.detail], data };
      }
      return { errors: [`Request failed with status ${response.status}.`], data };
    } else {
      const text = (await response.text()).trim();
      if (text) return { errors: [text] };
    }
  } catch {
    // Fall through to status-based message
  }

  switch (response.status) {
    case 401:
      return { errors: ["Unauthorized: missing or invalid X-API-Key."] };
    case 409:
      return { errors: ["Another career research job is currently running."] };
    case 422:
      return { errors: ["Request validation failed. Please check your inputs."] };
    case 502:
      return { errors: ["Upstream AI service failed. Please try again."] };
    default:
      return { errors: [`Request failed with status ${response.status}.`] };
  }
}

export function networkErrorMessage(): string {
  if (typeof navigator !== "undefined" && !navigator.onLine) {
    return "You appear to be offline. Check your internet connection and try again.";
  }
  return "Unable to reach CampusYamu right now. Check your internet connection and try again.";
}

async function apiRequest<T>(
  path: string,
  options: RequestOptions = {},
): Promise<T> {
  const {
    timeoutMs = DEFAULT_TIMEOUT_MS,
    includeApiKey = true,
    headers: customHeaders,
    signal: externalSignal,
    ...fetchOptions
  } = options;

  const controller = new AbortController();
  let timedOut = false;

  const onExternalAbort = () => controller.abort();
  if (externalSignal) {
    if (externalSignal.aborted) {
      controller.abort();
    } else {
      externalSignal.addEventListener("abort", onExternalAbort, { once: true });
    }
  }

  const timerId = window.setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeoutMs);

  const headers = new Headers(customHeaders);
  if (fetchOptions.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  if (includeApiKey && !headers.has("Authorization")) {
    const token = await getAccessToken();
    if (token) {
      headers.set("Authorization", `Bearer ${token}`);
    }
  }

  try {
    const response = await fetch(buildUrl(path), {
      ...fetchOptions,
      headers,
      signal: controller.signal,
    });

    if (!response.ok) {
      const { errors, data } = await parseErrorBody(response);
      throw new ApiError(response.status, errors, { data });
    }

    return (await response.json()) as T;
  } catch (err) {
    if (err instanceof ApiError) {
      throw err;
    }
    if (timedOut) {
      throw new ApiError(
        0,
        [`The request timed out after ${Math.round(timeoutMs / 1000)}s. Please check your connection and try again.`],
        { isTimeout: true },
      );
    }
    if (err instanceof DOMException && err.name === "AbortError") {
      throw new ApiError(0, ["Request was cancelled."]);
    }
    throw new ApiError(0, [networkErrorMessage()], { isNetwork: true });
  } finally {
    window.clearTimeout(timerId);
    if (externalSignal) {
      externalSignal.removeEventListener("abort", onExternalAbort);
    }
  }
}

export async function getHealth(): Promise<Health> {
  if (isDemoMode()) {
    return {
      ok: true,
      version: "demo",
      llm_available: MOCK_OPTIONS.llm_available,
    };
  }
  return apiRequest<Health>("/v1/health", {
    method: "GET",
    includeApiKey: false,
    timeoutMs: 5_000,
  });
}

export async function getOptions(): Promise<Options> {
  if (isDemoMode()) {
    return MOCK_OPTIONS;
  }
  return apiRequest<Options>("/v1/options", {
    method: "GET",
    timeoutMs: DEFAULT_TIMEOUT_MS,
  });
}

export function getCourses(): Promise<string[]> {
  return apiRequest<string[]>("/v1/courses", {
    method: "GET",
    timeoutMs: DEFAULT_TIMEOUT_MS,
  });
}

/** The server has no /v1/recommendations/stream (an older backend): use postRecommendations instead. */
export class StreamUnsupportedError extends Error {}

async function simulateProgress(onProgress: (event: ProgressEvent) => void): Promise<void> {
  const wait = (ms: number) => new Promise((resolve) => window.setTimeout(resolve, ms));
  onProgress({ step: "eligibility", status: "done", courses_checked: 126, eligible: 55 });
  onProgress({ step: "travel", status: "done", offerings: 89 });
  onProgress({ step: "interests", status: "running" });
  for (let i = 0; i <= 55; i += 11) {
    onProgress({ step: "zscore", status: "running", done: i, total: 55 });
    await wait(90);
  }
  onProgress({ step: "interests", status: "done" });
  onProgress({ step: "zscore", status: "done", done: 55, total: 55 });
  onProgress({ step: "ranking", status: "running" });
  await wait(250);
  onProgress({ step: "ranking", status: "done" });
}

/**
 * POST a JSON body to a server-sent-events endpoint (/v1/recommendations/stream, /v1/chat/stream).
 * Calls onEvent(kind, data) for each event before the final `result`; resolves with the result's data,
 * or rejects with ApiError (its http_status >= 400, network, timeout) like apiRequest. Rejects with
 * StreamUnsupportedError if the backend predates the endpoint (nothing has run on the server then).
 */
async function postSse<T>(
  path: string,
  payload: unknown,
  onEvent: (kind: string, data: Record<string, unknown>) => void,
): Promise<T> {
  const controller = new AbortController();
  let timedOut = false;
  const timerId = window.setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, HEAVY_TIMEOUT_MS);
  const timeoutError = () =>
    new ApiError(
      0,
      [`This is taking too long (timed out after ${Math.round(HEAVY_TIMEOUT_MS / 1000)}s). Please check your connection and try again.`],
      { isTimeout: true },
    );
  const headers = new Headers({ "Content-Type": "application/json", Accept: "text/event-stream" });
  const token = await getAccessToken();
  if (token) headers.set("Authorization", `Bearer ${token}`);

  let response: Response;
  try {
    response = await fetch(buildUrl(path), {
      method: "POST",
      body: JSON.stringify(payload),
      headers,
      signal: controller.signal,
    });
  } catch {
    window.clearTimeout(timerId);
    if (timedOut) throw timeoutError();
    throw new ApiError(0, [networkErrorMessage()], { isNetwork: true });
  }
  if (response.status === 404 || response.status === 405) {
    window.clearTimeout(timerId);
    throw new StreamUnsupportedError(`No ${path} on this server`);
  }
  if (!response.ok || !response.body) {
    window.clearTimeout(timerId);
    const { errors, data } = await parseErrorBody(response);
    throw new ApiError(response.status, errors, { data });
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    for (;;) {
      const { value, done } = await reader.read();
      if (value) buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n");
      let cut: number;
      while ((cut = buffer.indexOf("\n\n")) >= 0) {
        const block = buffer.slice(0, cut);
        buffer = buffer.slice(cut + 2);
        let kind = "message";
        let data = "";
        for (const line of block.split("\n")) {
          if (line.startsWith("event:")) kind = line.slice(6).trim();
          else if (line.startsWith("data:")) data += line.slice(5).trim();
        }
        if (!data) continue;
        const parsed = JSON.parse(data) as Record<string, unknown>;
        if (kind !== "result") {
          onEvent(kind, parsed);
          continue;
        }
        const status = Number(parsed.http_status ?? 500);
        if (status >= 400) {
          const errors = Array.isArray(parsed.errors) ? parsed.errors.map(String) : [];
          throw new ApiError(status, errors.length ? errors : [`Request failed (${status})`]);
        }
        return parsed as unknown as T;
      }
      if (done) break;
    }
  } catch (err) {
    if (err instanceof ApiError) throw err;
    if (timedOut) throw timeoutError();
    throw new ApiError(0, ["Your connection dropped before the results finished loading. Please try again."]);
  } finally {
    window.clearTimeout(timerId);
  }
  throw new ApiError(0, ["The connection closed before your results arrived. Please try again."]);
}

/** POST /v1/recommendations/stream: each pipeline step as it finishes, then the report. */
export async function postRecommendationsStream(
  payload: RecommendationRequest,
  onProgress: (event: ProgressEvent) => void,
): Promise<RecommendationResponse> {
  if (isDemoMode()) {
    await simulateProgress(onProgress);
    return buildMockRecommendationResponse(payload);
  }
  return postSse<RecommendationResponse>("/v1/recommendations/stream", payload, (kind, data) => {
    if (kind === "progress") onProgress(data as unknown as ProgressEvent);
  });
}

/** POST /v1/chat/stream: the answer's text as it is written (onToken per piece), then the full response. */
export async function postChatStream(
  payload: ChatRequest,
  onToken: (text: string) => void,
): Promise<ChatResponse> {
  if (isDemoMode()) {
    const res = buildMockChatResponse(payload);
    for (const word of res.answer.split(/(?<= )/)) {
      onToken(word);
      await new Promise((resolve) => window.setTimeout(resolve, 35));
    }
    return res;
  }
  return postSse<ChatResponse>("/v1/chat/stream", payload, (kind, data) => {
    if (kind === "token" && typeof data.text === "string") onToken(data.text);
  });
}

export async function postRecommendations(
  payload: RecommendationRequest,
): Promise<RecommendationResponse> {
  if (isDemoMode()) {
    await new Promise((resolve) => window.setTimeout(resolve, 650));
    return buildMockRecommendationResponse(payload);
  }
  return apiRequest<RecommendationResponse>("/v1/recommendations", {
    method: "POST",
    body: JSON.stringify(payload),
    timeoutMs: HEAVY_TIMEOUT_MS,
  });
}

export async function postChat(payload: ChatRequest): Promise<ChatResponse> {
  if (isDemoMode()) {
    await new Promise((resolve) => window.setTimeout(resolve, 500));
    return buildMockChatResponse(payload);
  }
  return apiRequest<ChatResponse>("/v1/chat", {
    method: "POST",
    body: JSON.stringify(payload),
    timeoutMs: HEAVY_TIMEOUT_MS,
  });
}

export async function getCareerOutlook(course: string): Promise<CareerStatus> {
  if (isDemoMode()) {
    return buildMockCareerStatus(course);
  }
  const query = encodeURIComponent(course);
  return apiRequest<CareerStatus>(`/v1/career-outlook?course=${query}`, {
    method: "GET",
    timeoutMs: DEFAULT_TIMEOUT_MS,
  });
}

export async function postCareerResearch(
  payload: CareerResearchRequest,
): Promise<CareerResearchResponse> {
  if (isDemoMode()) {
    return startMockCareerResearch(payload.course);
  }
  return apiRequest<CareerResearchResponse>("/v1/career-outlook/research", {
    method: "POST",
    body: JSON.stringify(payload),
    timeoutMs: DEFAULT_TIMEOUT_MS,
  });
}

export function getMe(): Promise<Me> {
  return apiRequest<Me>("/v1/me", { method: "GET", timeoutMs: DEFAULT_TIMEOUT_MS });
}

export function getMyResults(): Promise<SavedResults> {
  return apiRequest<SavedResults>("/v1/me/results", { method: "GET", timeoutMs: DEFAULT_TIMEOUT_MS });
}

export function getMyList(): Promise<CourseList> {
  if (isDemoMode()) return Promise.resolve(getMockCourseList());
  return apiRequest<CourseList>("/v1/me/list", { method: "GET", timeoutMs: DEFAULT_TIMEOUT_MS });
}

export function putMyList(payload: CourseListSave): Promise<CourseList> {
  if (isDemoMode()) return Promise.resolve(saveMockCourseList(payload));
  return apiRequest<CourseList>("/v1/me/list", {
    method: "PUT",
    body: JSON.stringify(payload),
    timeoutMs: DEFAULT_TIMEOUT_MS,
  });
}

export function deleteMyList(): Promise<Deleted> {
  if (isDemoMode()) return Promise.resolve(deleteMockCourseList());
  return apiRequest<Deleted>("/v1/me/list", { method: "DELETE", timeoutMs: DEFAULT_TIMEOUT_MS });
}

export function getMyChats(): Promise<ChatSummary[]> {
  return apiRequest<ChatSummary[]>("/v1/me/chats", { method: "GET", timeoutMs: DEFAULT_TIMEOUT_MS });
}

export function getMyChatHistory(
  uniCode: string,
  before?: number,
  limit = 100,
): Promise<ChatHistory> {
  const params = new URLSearchParams({ limit: String(limit) });
  if (before != null) params.set("before", String(before));
  return apiRequest<ChatHistory>(
    `/v1/me/chats/${encodeURIComponent(uniCode)}?${params.toString()}`,
    { method: "GET", timeoutMs: DEFAULT_TIMEOUT_MS },
  );
}

export function deleteMyChat(uniCode: string): Promise<Deleted> {
  return apiRequest<Deleted>(`/v1/me/chats/${encodeURIComponent(uniCode)}`, {
    method: "DELETE",
    timeoutMs: DEFAULT_TIMEOUT_MS,
  });
}

export function postSignUp(payload: {
  email: string;
  password: string;
  name?: string;
  avatar?: string;
}): Promise<AuthResponse> {
  return apiRequest<AuthResponse>("/v1/auth/signup", {
    method: "POST",
    includeApiKey: false,
    body: JSON.stringify(payload),
    timeoutMs: DEFAULT_TIMEOUT_MS,
  });
}

export function postSignIn(payload: {
  email: string;
  password: string;
}): Promise<AuthResponse> {
  return apiRequest<AuthResponse>("/v1/auth/signin", {
    method: "POST",
    includeApiKey: false,
    body: JSON.stringify(payload),
    timeoutMs: DEFAULT_TIMEOUT_MS,
  });
}

export function postSetAvatar(avatar: string): Promise<AuthUser> {
  return apiRequest<AuthUser>("/v1/auth/avatar", {
    method: "POST",
    body: JSON.stringify({ avatar }),
    timeoutMs: DEFAULT_TIMEOUT_MS,
  });
}

export function getPlans(): Promise<PublicPlan[]> {
  return apiRequest<PublicPlan[]>("/v1/plans", {
    method: "GET",
    includeApiKey: false,
    timeoutMs: DEFAULT_TIMEOUT_MS,
  });
}

export function getSiteStatus(): Promise<SiteStatus> {
  return apiRequest<SiteStatus>("/v1/site", {
    method: "GET",
    includeApiKey: false,
    timeoutMs: DEFAULT_TIMEOUT_MS,
  });
}
