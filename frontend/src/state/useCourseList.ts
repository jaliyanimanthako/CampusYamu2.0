import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, deleteMyList, getMyList, isDemoMode, putMyList } from "../api/client.ts";
import type { CourseList } from "../api/types.ts";
import { loadShortlist, saveShortlist } from "./sessionStore.ts";

export const MAX_COURSE_LIST = 125;

export type CourseListSaveState = "idle" | "saving" | "saved" | "local" | "error";

export interface CourseListSyncChoice {
  localCodes: string[];
  serverList: CourseList;
}

interface UseCourseListOptions {
  hasAccount: boolean;
  hasResults: boolean;
  onToast: (msg: string) => void;
}

function sameList(a: string[], b: string[]): boolean {
  return a.length === b.length && a.every((code, idx) => code === b[idx]);
}

export function useCourseList({ hasAccount, hasResults, onToast }: UseCourseListOptions) {
  const [uniCodes, setUniCodes] = useState<string[]>(() => loadShortlist());
  const [version, setVersion] = useState<number>(0);
  const [updatedAt, setUpdatedAt] = useState<string | null>(null);
  const [notInResults, setNotInResults] = useState<string[]>([]);
  const [saveState, setSaveState] = useState<CourseListSaveState>(() =>
    hasAccount ? "idle" : "local",
  );
  const [syncChoice, setSyncChoice] = useState<CourseListSyncChoice | null>(null);

  const versionRef = useRef<number>(version);
  versionRef.current = version;

  const latestCodesRef = useRef<string[]>(uniCodes);
  latestCodesRef.current = uniCodes;

  const dirtyRef = useRef<boolean>(false);
  const inFlightRef = useRef<boolean>(false);
  const debounceTimerRef = useRef<number | null>(null);

  const canSyncRemote = hasAccount && hasResults;

  const applyServerList = useCallback((list: CourseList) => {
    setUniCodes(list.uni_codes);
    latestCodesRef.current = list.uni_codes;
    saveShortlist(list.uni_codes);
    setVersion(list.version);
    versionRef.current = list.version;
    setUpdatedAt(list.updated_at);
    setNotInResults(list.not_in_results ?? []);
    dirtyRef.current = false;
    setSaveState("saved");
  }, []);

  const flushSave = useCallback(async () => {
    if (!canSyncRemote || inFlightRef.current || !dirtyRef.current) return;
    inFlightRef.current = true;
    setSaveState("saving");
    const codesToSave = latestCodesRef.current;

    try {
      const saved = await putMyList({
        uni_codes: codesToSave,
        base_version: versionRef.current,
      });
      if (sameList(latestCodesRef.current, codesToSave)) {
        applyServerList(saved);
      } else {
        // Another edit happened while in flight; update version and save again.
        setVersion(saved.version);
        versionRef.current = saved.version;
        setUpdatedAt(saved.updated_at);
        setNotInResults(saved.not_in_results ?? []);
      }
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        const body = err.data as { current?: CourseList } | undefined;
        if (body?.current) {
          applyServerList(body.current);
          onToast(err.errors[0] || "Your list was saved from another tab or device: showing that one.");
        } else {
          setSaveState("error");
          onToast(err.message);
        }
      } else {
        setSaveState("error");
        onToast(err instanceof Error ? err.message : "Could not save your course list.");
      }
    } finally {
      inFlightRef.current = false;
      if (dirtyRef.current && sameList(latestCodesRef.current, codesToSave) === false) {
        void flushSave();
      }
    }
  }, [applyServerList, canSyncRemote, onToast]);

  const scheduleSave = useCallback(
    (nextCodes: string[]) => {
      setUniCodes(nextCodes);
      latestCodesRef.current = nextCodes;
      saveShortlist(nextCodes);

      if (!canSyncRemote) {
        setSaveState("local");
        return;
      }

      dirtyRef.current = true;
      setSaveState("saving");
      if (debounceTimerRef.current) {
        window.clearTimeout(debounceTimerRef.current);
      }
      debounceTimerRef.current = window.setTimeout(() => {
        debounceTimerRef.current = null;
        void flushSave();
      }, 900);
    },
    [canSyncRemote, flushSave],
  );

  const refreshFromServer = useCallback(async () => {
    if (!hasAccount && !isDemoMode()) {
      setSaveState("local");
      return;
    }
    try {
      const server = await getMyList();
      const local = loadShortlist();
      if (
        local.length > 0 &&
        server.uni_codes.length > 0 &&
        !sameList(local, server.uni_codes) &&
        versionRef.current === 0
      ) {
        setSyncChoice({ localCodes: local, serverList: server });
        return;
      }
      if (local.length > 0 && server.uni_codes.length === 0 && hasResults) {
        // First time syncing a guest/local list to an empty account list
        setVersion(server.version);
        versionRef.current = server.version;
        dirtyRef.current = true;
        void flushSave();
        return;
      }
      applyServerList(server);
    } catch {
      // Keep local list if server is unavailable
    }
  }, [applyServerList, flushSave, hasAccount, hasResults]);

  useEffect(() => {
    if (hasAccount) {
      void refreshFromServer();
    } else {
      setSaveState("local");
      setSyncChoice(null);
    }
  }, [hasAccount, refreshFromServer]);

  useEffect(() => {
    return () => {
      if (debounceTimerRef.current) {
        window.clearTimeout(debounceTimerRef.current);
      }
    };
  }, []);

  const resolveSyncChoice = useCallback(
    async (choice: "local" | "server") => {
      if (!syncChoice) return;
      if (choice === "server") {
        applyServerList(syncChoice.serverList);
        setSyncChoice(null);
      } else {
        const local = syncChoice.localCodes.slice(0, MAX_COURSE_LIST);
        setVersion(syncChoice.serverList.version);
        versionRef.current = syncChoice.serverList.version;
        setSyncChoice(null);
        scheduleSave(local);
      }
    },
    [applyServerList, scheduleSave, syncChoice],
  );

  const addCourse = useCallback(
    (uniCode: string) => {
      if (latestCodesRef.current.includes(uniCode)) return;
      if (latestCodesRef.current.length >= MAX_COURSE_LIST) {
        onToast(`You can list up to ${MAX_COURSE_LIST} courses (UGC limit).`);
        return;
      }
      scheduleSave([...latestCodesRef.current, uniCode]);
      onToast("Added to your course list.");
    },
    [onToast, scheduleSave],
  );

  const removeCourse = useCallback(
    (uniCode: string) => {
      if (!latestCodesRef.current.includes(uniCode)) return;
      scheduleSave(latestCodesRef.current.filter((c) => c !== uniCode));
      setNotInResults((prev) => prev.filter((c) => c !== uniCode));
    },
    [scheduleSave],
  );

  const toggleCourse = useCallback(
    (uniCode: string) => {
      if (latestCodesRef.current.includes(uniCode)) {
        removeCourse(uniCode);
        onToast("Removed from your course list.");
      } else {
        addCourse(uniCode);
      }
    },
    [addCourse, onToast, removeCourse],
  );

  const moveCourse = useCallback(
    (index: number, direction: -1 | 1) => {
      const target = index + direction;
      const list = latestCodesRef.current;
      if (target < 0 || target >= list.length) return;
      const next = [...list];
      const [item] = next.splice(index, 1);
      next.splice(target, 0, item);
      scheduleSave(next);
    },
    [scheduleSave],
  );

  const moveToTop = useCallback(
    (index: number) => {
      if (index <= 0 || index >= latestCodesRef.current.length) return;
      const next = [...latestCodesRef.current];
      const [item] = next.splice(index, 1);
      next.unshift(item);
      scheduleSave(next);
    },
    [scheduleSave],
  );

  const replaceList = useCallback(
    (codes: string[]) => {
      const unique = Array.from(new Set(codes)).slice(0, MAX_COURSE_LIST);
      scheduleSave(unique);
    },
    [scheduleSave],
  );

  const clearList = useCallback(async () => {
    if (debounceTimerRef.current) {
      window.clearTimeout(debounceTimerRef.current);
      debounceTimerRef.current = null;
    }
    dirtyRef.current = false;
    setUniCodes([]);
    latestCodesRef.current = [];
    saveShortlist([]);
    setNotInResults([]);

    if (canSyncRemote) {
      setSaveState("saving");
      try {
        await deleteMyList();
        setVersion(0);
        versionRef.current = 0;
        setUpdatedAt(null);
        setSaveState("saved");
      } catch (err) {
        setSaveState("error");
        onToast(err instanceof Error ? err.message : "Could not clear your saved list.");
      }
    } else {
      setSaveState("local");
    }
  }, [canSyncRemote, onToast]);

  const resetLocalState = useCallback(() => {
    if (debounceTimerRef.current) {
      window.clearTimeout(debounceTimerRef.current);
      debounceTimerRef.current = null;
    }
    dirtyRef.current = false;
    setUniCodes([]);
    latestCodesRef.current = [];
    setVersion(0);
    versionRef.current = 0;
    setUpdatedAt(null);
    setNotInResults([]);
    setSyncChoice(null);
    setSaveState("local");
  }, []);

  return {
    uniCodes,
    version,
    updatedAt,
    notInResults,
    saveState,
    syncChoice,
    addCourse,
    removeCourse,
    toggleCourse,
    moveCourse,
    moveToTop,
    replaceList,
    clearList,
    refreshFromServer,
    resolveSyncChoice,
    resetLocalState,
  };
}
