import type {
  ChatTurn,
  RecommendationReport,
  SubjectGrade,
} from "../api/types.ts";

export interface ProfileFormState {
  stream: string;
  al: SubjectGrade[];
  ol: Record<string, string>;
  cgt: string;
  zScore: string;
  admissionDistrict: string;
  homeDistrict: string;
  homeTown: string;
  preferences: string;
  useLlm: boolean;
}

const KEYS = {
  form: "campusyamu_form_state_v1",
  report: "campusyamu_report_v1",
  usedLlm: "campusyamu_used_llm_v1",
  shortlist: "campusyamu_shortlist_v1",
  chatPrefix: "campusyamu_chat_v1_",
  owner: "campusyamu_owner_v1",
} as const;

function safeReadJson<T>(key: string): T | null {
  try {
    const raw = window.localStorage.getItem(key);
    if (!raw) return null;
    return JSON.parse(raw) as T;
  } catch {
    return null;
  }
}

function safeWriteJson(key: string, value: unknown): void {
  try {
    window.localStorage.setItem(key, JSON.stringify(value));
  } catch {
    // Ignore storage quota or availability errors
  }
}

export function loadFormState(): ProfileFormState | null {
  // state saved before home towns has dsDivision; many DS divisions are also town names
  const saved = safeReadJson<ProfileFormState & { dsDivision?: string }>(KEYS.form);
  if (!saved) return null;
  const { dsDivision, ...rest } = saved;
  return { ...rest, homeTown: saved.homeTown ?? dsDivision ?? "" };
}

export function saveFormState(state: ProfileFormState): void {
  safeWriteJson(KEYS.form, state);
}

export function loadReport(): RecommendationReport | null {
  return safeReadJson<RecommendationReport>(KEYS.report);
}

export function saveReport(report: RecommendationReport, usedLlm: boolean): void {
  safeWriteJson(KEYS.report, report);
  safeWriteJson(KEYS.usedLlm, usedLlm);
}

export function loadUsedLlm(): boolean {
  return Boolean(safeReadJson<boolean>(KEYS.usedLlm));
}

export function clearReport(): void {
  try {
    window.localStorage.removeItem(KEYS.report);
    window.localStorage.removeItem(KEYS.usedLlm);
  } catch {
    // Ignore storage errors
  }
}

/** Forget everything this browser keeps about a student: their form, results, list, course chats and whose they
 * were. Run on sign-out, and by claimSessionData when a different account signs in. */
export function resetAllSessionData(): void {
  try {
    const store = window.localStorage;
    for (const key of [KEYS.form, KEYS.report, KEYS.usedLlm, KEYS.shortlist, KEYS.owner]) store.removeItem(key);
    for (let i = store.length - 1; i >= 0; i--) {
      const key = store.key(i);
      if (key?.startsWith(KEYS.chatPrefix)) store.removeItem(key);
    }
  } catch {
    // Ignore storage errors
  }
}

/** The browser keeps one student's copy (results, list, chats) so pages open fast. Call this with the signed-in
 * account (its id) as soon as it is known, before using that copy: when the copy belongs to someone else, or to
 * nobody known (written before copies had an owner), it is wiped first, so a shared computer never shows, or
 * uploads, the previous student's data. Returns true when something was wiped. */
export function claimSessionData(owner: string): boolean {
  const current = safeReadJson<string>(KEYS.owner);
  let wiped = false;
  if (current !== owner) {
    wiped = hasSessionData();
    resetAllSessionData();
  }
  safeWriteJson(KEYS.owner, owner);
  return wiped;
}

function hasSessionData(): boolean {
  try {
    const store = window.localStorage;
    if ([KEYS.form, KEYS.report, KEYS.shortlist].some((key) => store.getItem(key) !== null)) return true;
    for (let i = 0; i < store.length; i++) {
      if (store.key(i)?.startsWith(KEYS.chatPrefix)) return true;
    }
  } catch {
    // Ignore storage errors
  }
  return false;
}

export function loadShortlist(): string[] {
  return safeReadJson<string[]>(KEYS.shortlist) ?? [];
}

export function saveShortlist(uniCodes: string[]): void {
  safeWriteJson(KEYS.shortlist, uniCodes);
}

export function loadChatHistory(uniCode: string): ChatTurn[] {
  return safeReadJson<ChatTurn[]>(`${KEYS.chatPrefix}${uniCode}`) ?? [];
}

export function saveChatHistory(uniCode: string, turns: ChatTurn[]): void {
  safeWriteJson(`${KEYS.chatPrefix}${uniCode}`, turns);
}
