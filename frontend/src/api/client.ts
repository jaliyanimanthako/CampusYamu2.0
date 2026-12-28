import { getAccessToken, getRuntimeConfig } from "../auth/supabase.ts";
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
  NotificationsResponse,
  Options,
  ProgressEvent,
  PublicPlan,
  RecentAnnouncement,
  RecommendationRequest,
  RecommendationResponse,
  SiteStatus,
  SavedResults,
  UnreadCountResponse,
} from "./types.ts";

export function getApiBaseUrl(): string {
  const configured = getRuntimeConfig().apiBaseUrl;
  if (configured) return configured.replace(/\/+$/, "");
  if (import.meta.env.DEV && typeof window !== "undefined" && window.location.port === "5173") {
    return "";
  }
  return "http://127.0.0.1:8780";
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
  return "Unable to reach PodiGuide right now. Check your internet connection and try again.";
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
  return apiRequest<Health>("/v1/health", {
    method: "GET",
    includeApiKey: false,
    timeoutMs: 5_000,
  });
}

export async function getOptions(): Promise<Options> {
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
  return postSse<RecommendationResponse>("/v1/recommendations/stream", payload, (kind, data) => {
    if (kind === "progress") onProgress(data as unknown as ProgressEvent);
  });
}

/** POST /v1/chat/stream: the answer's text as it is written (onToken per piece), then the full response. */
export async function postChatStream(
  payload: ChatRequest,
  onToken: (text: string) => void,
): Promise<ChatResponse> {
  return postSse<ChatResponse>("/v1/chat/stream", payload, (kind, data) => {
    if (kind === "token" && typeof data.text === "string") onToken(data.text);
  });
}

export async function postRecommendations(
  payload: RecommendationRequest,
): Promise<RecommendationResponse> {
  return apiRequest<RecommendationResponse>("/v1/recommendations", {
    method: "POST",
    body: JSON.stringify(payload),
    timeoutMs: HEAVY_TIMEOUT_MS,
  });
}

export async function postChat(payload: ChatRequest): Promise<ChatResponse> {
  return apiRequest<ChatResponse>("/v1/chat", {
    method: "POST",
    body: JSON.stringify(payload),
    timeoutMs: HEAVY_TIMEOUT_MS,
  });
}

export async function getCareerOutlook(course: string): Promise<CareerStatus> {
  const query = encodeURIComponent(course);
  return apiRequest<CareerStatus>(`/v1/career-outlook?course=${query}`, {
    method: "GET",
    timeoutMs: DEFAULT_TIMEOUT_MS,
  });
}

export async function postCareerResearch(
  payload: CareerResearchRequest,
): Promise<CareerResearchResponse> {
  return apiRequest<CareerResearchResponse>("/v1/career-outlook/research", {
    method: "POST",
    body: JSON.stringify(payload),
    timeoutMs: DEFAULT_TIMEOUT_MS,
  });
}

export function getMe(): Promise<Me> {
  return apiRequest<Me>("/v1/me", { method: "GET", timeoutMs: DEFAULT_TIMEOUT_MS });
}

export function deleteMyAccount(): Promise<Deleted> {
  return apiRequest<Deleted>("/v1/me", {
    method: "DELETE",
    body: JSON.stringify({ confirm: "DELETE" }),
    timeoutMs: DEFAULT_TIMEOUT_MS,
  });
}

export function getMyResults(): Promise<SavedResults> {
  return apiRequest<SavedResults>("/v1/me/results", { method: "GET", timeoutMs: DEFAULT_TIMEOUT_MS });
}

export function getMyList(): Promise<CourseList> {
  return apiRequest<CourseList>("/v1/me/list", { method: "GET", timeoutMs: DEFAULT_TIMEOUT_MS });
}

export function putMyList(payload: CourseListSave): Promise<CourseList> {
  return apiRequest<CourseList>("/v1/me/list", {
    method: "PUT",
    body: JSON.stringify(payload),
    timeoutMs: DEFAULT_TIMEOUT_MS,
  });
}

export function deleteMyList(): Promise<Deleted> {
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

export function getAnnouncements(): Promise<RecentAnnouncement[]> {
  return apiRequest<RecentAnnouncement[]>("/v1/announcements", {
    method: "GET",
    includeApiKey: false,
    timeoutMs: DEFAULT_TIMEOUT_MS,
  });
}

export function getMyNotifications(limit = 50): Promise<NotificationsResponse> {
  return apiRequest<NotificationsResponse>(
    `/v1/me/notifications?limit=${encodeURIComponent(String(limit))}`,
    {
      method: "GET",
      timeoutMs: DEFAULT_TIMEOUT_MS,
    },
  );
}

export function markNotificationsRead(
  payload: { id: string } | { all: true },
): Promise<UnreadCountResponse> {
  return apiRequest<UnreadCountResponse>("/v1/me/notifications/read", {
    method: "POST",
    body: JSON.stringify(payload),
    timeoutMs: DEFAULT_TIMEOUT_MS,
  });
}

const HIDDEN_CLOSE_MS = 60_000;

/**
 * The open line of GET /v1/site/live: `onStatus` runs when it opens and within seconds of every change. The browser
 * reconnects a dropped line itself; when the server refuses it (a restart, too many lines) we try again after a
 * random wait that grows up to 5 minutes. A tab hidden for a minute closes its line and opens it again on return.
 * Returns a function that closes it.
 */
export function openLiveSite(onStatus: (status: SiteStatus) => void): () => void {
  if (typeof EventSource === "undefined") return () => {};
  let source: EventSource | null = null;
  let retryTimer: number | undefined;
  let hiddenTimer: number | undefined;
  let wait = 10_000;

  const close = () => {
    window.clearTimeout(retryTimer);
    source?.close();
    source = null;
  };
  const open = () => {
    close();
    const line = new EventSource(`${getApiBaseUrl()}/v1/site/live`);
    source = line;
    line.addEventListener("site", (e) => {
      wait = 10_000;
      try {
        onStatus(JSON.parse((e as MessageEvent<string>).data) as SiteStatus);
      } catch {
        // not JSON: ignore this one
      }
    });
    line.onerror = () => {
      if (line.readyState !== EventSource.CLOSED || source !== line) return;
      source = null;
      retryTimer = window.setTimeout(() => {
        if (!document.hidden) open();
      }, wait * (1 + Math.random()));
      wait = Math.min(wait * 2, 300_000);
    };
  };
  const onVisibility = () => {
    window.clearTimeout(hiddenTimer);
    if (document.hidden) hiddenTimer = window.setTimeout(close, HIDDEN_CLOSE_MS);
    else if (!source) open();
  };

  open();
  document.addEventListener("visibilitychange", onVisibility);
  return () => {
    document.removeEventListener("visibilitychange", onVisibility);
    window.clearTimeout(hiddenTimer);
    close();
  };
}
