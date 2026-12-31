import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { QueryClient, QueryClientProvider, useMutation, useQuery } from "@tanstack/react-query";
import {
  ApiError,
  getMe,
  getMyResults,
  getOptions,
  getSiteStatus,
  openLiveSite,
  postRecommendations,
  postRecommendationsStream,
  StreamUnsupportedError,
} from "./api/client.ts";
import {
  BAND_ORDER,
  type CourseRow,
  type Me,
  type ProgressEvent,
  type RecommendationReport,
  type RecommendationRequest,
  type SiteStatus,
} from "./api/types.ts";
import {
  clearLocalAuthSession,
  getCurrentUser,
  getLocalAuthUser,
  getSupabase,
  hasLocalAccountToken,
  isAuthEnabled,
} from "./auth/supabase.ts";
import { redirectError } from "./auth/redirectError.ts";
import { AnalysingView } from "./components/AnalysingView.tsx";
import { AVATARS, loadSavedAvatar, saveAvatar, type AvatarId } from "./components/AnimalAvatar.tsx";
import { AnnouncementPopup } from "./components/AnnouncementPopup.tsx";
import { AvatarPickerModal } from "./components/AvatarPickerModal.tsx";
import { NewHandbook } from "./components/tiles/NewHandbook.tsx";
import { ErrorBoundary } from "./components/ErrorBoundary.tsx";
import { DEFAULT_FORM_STATE, FormWizard, type FormState } from "./components/FormWizard.tsx";
import { HomeView } from "./components/HomeView.tsx";
import { LanguageView } from "./components/LanguageView.tsx";
import { MaintenanceView } from "./components/MaintenanceView.tsx";
import { NotFoundView } from "./components/NotFoundView.tsx";
import { ResultsView } from "./components/ResultsView.tsx";
import { Shell, type AppRoute } from "./components/Shell.tsx";
import { SignInView } from "./components/SignInView.tsx";
import { Toast } from "./components/tiles/parts.tsx";
import { Tips } from "./components/tiles/Tips.tsx";

const AccountView = lazy(() =>
  import("./components/AccountView.tsx").then((m) => ({ default: m.AccountView })),
);
const AdminView = lazy(() =>
  import("./components/AdminView.tsx").then((m) => ({ default: m.AdminView })),
);
const CourseDetailView = lazy(() =>
  import("./components/CourseDetailView.tsx").then((m) => ({ default: m.CourseDetailView })),
);
const RankingsView = lazy(() =>
  import("./components/RankingsView.tsx").then((m) => ({ default: m.RankingsView })),
);
const LegalView = lazy(() =>
  import("./components/LegalView.tsx").then((m) => ({ default: m.LegalView })),
);
import { MockupI18nProvider, useMockupI18n } from "./i18n/mockupI18n.tsx";
import { claimSessionData, clearReport, loadReport, resetAllSessionData, saveReport } from "./state/sessionStore.ts";
import { showTipsAgain } from "./state/tips.ts";
import { useCourseList } from "./state/useCourseList.ts";
import { AppThemeProvider } from "./theme/appTheme.tsx";
import { cx } from "./styles/tiles/cx.ts";
import { pickText } from "./utils/pickText.ts";

const c = cx();

const Waiting = ({ text }: { text: string }) => (
  <p className={c("box wait")} role="status">
    {text}
  </p>
);

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      refetchOnWindowFocus: false,
      staleTime: 60_000,
    },
  },
});

// Back from Google or a link in an email: the address holds the new session (#access_token=...) until Supabase has
// checked it and cleaned the address.
const isSignInReturn = () => /^#\/?(.*&)?access_token=/.test(window.location.hash);
const cameFromSignIn = isSignInReturn();

function parseHash(): { route: AppRoute; arg?: string; part?: string } {
  if (isSignInReturn()) return { route: "home" };
  const raw = window.location.hash.replace(/^#\/?/, "");
  const [head, arg, part] = raw.split("/");
  const path = window.location.pathname.replace(/\/+$/, "");
  if (!head) {
    if (path === "/ctrl") return { route: "ctrl" };
    if (path && path !== "/") return { route: "notfound" };
    return { route: "home" };
  }
  switch (head) {
    case "lang":
    case "home":
    case "signin":
    case "form":
    case "analysing":
    case "results":
    case "rankings":
    case "list":
    case "course":
    case "me":
    case "ctrl":
    case "privacy":
    case "terms":
      return { route: head, arg: arg ? decodeURIComponent(arg) : undefined, part };
    default:
      return { route: "notfound" };
  }
}

function buildCourseMap(report: RecommendationReport | null): Map<string, CourseRow> {
  const map = new Map<string, CourseRow>();
  if (!report) return map;
  for (const band of BAND_ORDER) {
    for (const row of report.bands?.[band] ?? []) {
      map.set(row.uni_code, row);
    }
  }
  return map;
}

function formStateFromSaved(savedForm: RecommendationRequest): FormState {
  const ol: Record<string, string> = { ...DEFAULT_FORM_STATE.ol };
  for (const item of savedForm.ol ?? []) {
    if (item.subject && item.grade) ol[item.subject] = item.grade;
  }
  return {
    stream: savedForm.stream || DEFAULT_FORM_STATE.stream,
    al:
      savedForm.al?.length === 3
        ? (savedForm.al.map((x) => [x.subject, x.grade]) as [string, string][])
        : DEFAULT_FORM_STATE.al,
    ol,
    cgt: String(savedForm.cgt ?? DEFAULT_FORM_STATE.cgt),
    z_score: savedForm.z_score != null ? String(savedForm.z_score) : "",
    admission_district: savedForm.admission_district || DEFAULT_FORM_STATE.admission_district,
    home_district:
      savedForm.home_district || savedForm.admission_district || DEFAULT_FORM_STATE.home_district,
    // forms saved before home towns have a DS division instead; many are also town names
    home_town: savedForm.home_town || savedForm.ds_division || DEFAULT_FORM_STATE.home_town,
    preferences: savedForm.preferences ?? "",
    use_llm: Boolean(savedForm.use_llm),
  };
}

function AppShell() {
  const { lang, langChosen } = useMockupI18n();
  const supabaseEnabled = isAuthEnabled();
  const [hasAccount, setHasAccount] = useState<boolean>(
    () => (supabaseEnabled ? false : hasLocalAccountToken()),
  );
  const [guestMode, setGuestMode] = useState<boolean>(false);
  const signedIn = hasAccount || guestMode;
  const [userEmail, setUserEmail] = useState<string | null>(() =>
    supabaseEnabled ? null : (getLocalAuthUser()?.email ?? null),
  );
  const [userName, setUserName] = useState<string | null>(() =>
    supabaseEnabled ? null : (getLocalAuthUser()?.name ?? null),
  );
  const [avatarId, setAvatarId] = useState<AvatarId>(() => {
    const localAv = getLocalAuthUser()?.avatar as AvatarId | undefined;
    if (localAv && AVATARS.some((a) => a.id === localAv)) return localAv;
    return loadSavedAvatar(supabaseEnabled ? null : (getLocalAuthUser()?.email ?? null));
  });
  const [showAvatarPopup, setShowAvatarPopup] = useState(false);
  const [hashState, setHashState] = useState(() => parseHash());
  // With accounts, the browser copy is shown only once we know it belongs to the signed-in student (claimSessionData).
  const accountMode = supabaseEnabled || hasLocalAccountToken();
  const [report, setReport] = useState<RecommendationReport | null>(() => (accountMode ? null : loadReport()));
  const [restoringResults, setRestoringResults] = useState<boolean>(() => accountMode);
  const [authChecked, setAuthChecked] = useState<boolean>(() => !supabaseEnabled);
  const [accountId, setAccountId] = useState<string | null>(null);
  const [form, setForm] = useState<FormState>(DEFAULT_FORM_STATE);
  /** The saved search as it was sent, to run again when a new handbook makes the results out of date. */
  const [savedForm, setSavedForm] = useState<RecommendationRequest | null>(null);
  const [savedOutOfDate, setSavedOutOfDate] = useState(false);
  const [me, setMe] = useState<Me | null>(null);
  const [siteStatus, setSiteStatus] = useState<SiteStatus | null>(null);
  const [dismissedAnnouncements, setDismissedAnnouncements] = useState<string[]>(() => {
    try {
      const raw = localStorage.getItem("cy_dismissed_announcements");
      return raw ? (JSON.parse(raw) as string[]) : [];
    } catch {
      return [];
    }
  });
  const [progress, setProgress] = useState<ProgressEvent[]>([]);
  const [toastMsg, setToastMsg] = useState<string | null>(null);
  const toastTimerRef = useRef<number | null>(null);

  const showToast = useCallback((msg: string) => {
    setToastMsg(msg);
    if (toastTimerRef.current) window.clearTimeout(toastTimerRef.current);
    toastTimerRef.current = window.setTimeout(() => setToastMsg(null), 3000);
  }, []);

  const navigate = useCallback((hash: string) => {
    window.location.hash = hash;
    window.scrollTo({ top: 0 });
  }, []);

  useEffect(() => {
    let active = true;
    const loadSite = () => {
      getSiteStatus()
        .then((s) => {
          if (active) setSiteStatus(s);
        })
        .catch(() => {});
    };
    loadSite();
    const id = window.setInterval(loadSite, 120_000);      // backup for when the open line can't be used
    const closeLive = openLiveSite((s) => {
      if (active) setSiteStatus(s);
    });
    return () => {
      active = false;
      closeLive();
      window.clearInterval(id);
    };
  }, []);

  const dismissAnnouncement = (id: string) => {
    setDismissedAnnouncements((prev) => {
      const next = prev.includes(id) ? prev : [...prev, id];
      try {
        localStorage.setItem("cy_dismissed_announcements", JSON.stringify(next));
      } catch {
        // ignore storage errors
      }
      return next;
    });
  };

  useEffect(() => {
    const onHashChange = () => {
      setHashState(parseHash());
      window.scrollTo({ top: 0 });
    };
    window.addEventListener("hashchange", onHashChange);
    window.addEventListener("popstate", onHashChange);
    return () => {
      window.removeEventListener("hashchange", onHashChange);
      window.removeEventListener("popstate", onHashChange);
    };
  }, []);

  const courseListResetRef = useRef<() => void>(() => {});
  // Called as soon as we know who is signed in: a browser copy left by anyone else is dropped (claimSessionData)
  // before it can be shown or synced into this account.
  const adoptAccount = (id: string) => {
    if (claimSessionData(id)) {
      setReport(null);
      setForm(DEFAULT_FORM_STATE);
      setSavedForm(null);
      setSavedOutOfDate(false);
      courseListResetRef.current();
    }
    setAccountId(id);
  };

  useEffect(() => {
    if (!supabaseEnabled) return;
    const sb = getSupabase();
    if (!sb) return;

    getCurrentUser().then((user) => {
      if (user) adoptAccount(user.id);
      setAuthChecked(true);
      setHasAccount(Boolean(user));
      setUserEmail(user?.email ?? null);
      setUserName(
        (user?.user_metadata?.full_name as string | undefined) ||
          (user?.user_metadata?.name as string | undefined) ||
          null,
      );
      const av = user?.user_metadata?.avatar as AvatarId | undefined;
      if (av && AVATARS.some((a) => a.id === av)) {
        setAvatarId(av);
        saveAvatar(av);
      }
      if (user && !user.user_metadata?.avatar_locked) {
        setShowAvatarPopup(true);
      }
    });

    const { data: sub } = sb.auth.onAuthStateChange((_event, session) => {
      const user = session?.user ?? null;
      if (user) adoptAccount(user.id);
      else setAccountId(null);
      setHasAccount(Boolean(user));
      setUserEmail(user?.email ?? null);
      setUserName(
        (user?.user_metadata?.full_name as string | undefined) ||
          (user?.user_metadata?.name as string | undefined) ||
          null,
      );
      const av = user?.user_metadata?.avatar as AvatarId | undefined;
      if (av && AVATARS.some((a) => a.id === av)) {
        setAvatarId(av);
        saveAvatar(av);
      }
      if (user && !user.user_metadata?.avatar_locked) {
        setShowAvatarPopup(true);
      }
    });
    return () => sub.subscription.unsubscribe();
  }, [supabaseEnabled]);

  const {
    data: options,
    error: optionsError,
    isFetching: optionsLoading,
    refetch: refetchOptions,
  } = useQuery({
    queryKey: ["options"],
    queryFn: () => getOptions(),
    enabled: signedIn,
    retry: 1,
  });

  useEffect(() => {
    if (!authChecked) return;                       // Supabase has not said yet whether anyone is signed in
    if (!hasAccount) {
      setRestoringResults(false);
      return;
    }
    if (!supabaseEnabled) {                         // local accounts (development): known only from the stored login
      const localId = `local:${getLocalAuthUser()?.email ?? ""}`;
      if (localId !== accountId) {
        adoptAccount(localId);                      // sets accountId, so this effect runs again with it
        return;
      }
    }
    setRestoringResults(true);
    getMe()
      .then(setMe)
      .catch(() => {});
    getMyResults()
      .then((saved) => {
        saveReport(saved.report, saved.used_llm);
        setReport(saved.report);
        setSavedOutOfDate(Boolean(saved.out_of_date));
        if (saved.form) {
          setForm(formStateFromSaved(saved.form));
          setSavedForm(saved.form);
        }
      })
      .catch((err) => {
        if (err instanceof ApiError && err.status === 404) {
          clearReport();                            // no saved search on the server: nothing to show
          setReport(null);
        } else {
          setReport(loadReport());                  // server unreachable: this student's own copy, if any
        }
      })
      .finally(() => setRestoringResults(false));
  }, [hasAccount, authChecked, accountId]);

  const [runError, setRunError] = useState<string | null>(null);
  const lastRequestRef = useRef<RecommendationRequest | null>(null);

  const runMutation = useMutation({
    mutationFn: async (req: RecommendationRequest) => {
      lastRequestRef.current = req;
      setRunError(null);
      setProgress([]);
      const onProgress = (event: ProgressEvent) => setProgress((prev) => [...prev, event]);
      try {
        return await postRecommendationsStream(req, onProgress);   // live steps for the analysing screen
      } catch (err) {
        if (err instanceof StreamUnsupportedError) return await postRecommendations(req);   // older backend
        throw err;
      }
    },
    onSuccess: (res) => {
      setRunError(null);
      saveReport(res.report, res.used_llm);
      setReport(res.report);
      setSavedOutOfDate(false);
      void refetchOptions();                       // a new handbook may have changed the form's choices
      if (hasAccount) {
        getMe().then(setMe).catch(() => {});
        void courseList.refreshFromServer();
      }
    },
    onError: (err) => {
      const msg =
        err instanceof Error && err.message
          ? err.message
          : "Unable to generate courses right now. Please check your connection and try again.";
      setRunError(msg);
      showToast(msg);
    },
  });

  const safeBack = useCallback(
    (fallbackHash: string) => {
      if (window.history.length > 1) {
        window.history.back();
      } else {
        if (window.location.pathname !== "/") {
          window.history.replaceState(null, "", "/");
        }
        navigate(fallbackHash);
      }
    },
    [navigate],
  );

  const courseByCode = useMemo(() => buildCourseMap(report), [report]);
  // results from another handbook may name courses that are gone and miss new ones: not shown, offered to run again
  const outOfDate =
    Boolean(report) &&
    (savedOutOfDate || Boolean(options?.handbook_year && report?.handbook_year !== options.handbook_year));
  const missingReportRedirect =
    !restoringResults && (hashState.route === "rankings" || hashState.route === "list") && !report;
  const missingCourseRedirect =
    !restoringResults &&
    hashState.route === "course" &&
    (!report || !hashState.arg || !courseByCode.has(hashState.arg));

  useEffect(() => {
    if (!signedIn) return;
    if (missingReportRedirect) {
      navigate("#/form");
    } else if (missingCourseRedirect) {
      navigate("#/results");
    }
  }, [signedIn, missingReportRedirect, missingCourseRedirect, navigate]);

  const courseList = useCourseList({
    hasAccount,
    hasResults: Boolean(report),
    onToast: showToast,
  });
  courseListResetRef.current = courseList.resetLocalState;

  const handleSignOut = async () => {
    const sb = getSupabase();
    if (sb) await sb.auth.signOut();
    clearLocalAuthSession();
    resetAllSessionData();
    courseList.resetLocalState();
    setReport(null);
    setSavedForm(null);
    setSavedOutOfDate(false);
    setMe(null);
    setHasAccount(false);
    setGuestMode(false);
    setUserEmail(null);
    setUserName(null);
    navigate("#/home");
  };

  const handleAccountDeleted = async () => {
    const sb = getSupabase();
    if (sb) await sb.auth.signOut({ scope: "local" });
    queryClient.clear();
    clearLocalAuthSession();
    resetAllSessionData();
    courseList.resetLocalState();
    setReport(null);
    setSavedForm(null);
    setSavedOutOfDate(false);
    setMe(null);
    setHasAccount(false);
    setGuestMode(false);
    setUserEmail(null);
    setUserName(null);
    navigate("#/home");
    showToast("Your account was deleted");
  };

  let activeRoute: AppRoute = hashState.route;
  if (activeRoute === "ctrl") {
    return (
      <>
        <Suspense fallback={<div className={c("pg")} />}>
          <AdminView
            onExitAdmin={() => {
              if (window.location.pathname.startsWith("/ctrl")) {
                window.history.replaceState(null, "", "/#/home");
              } else {
                window.location.hash = "#/home";
              }
              setHashState({ route: "home" });
              window.scrollTo({ top: 0 });
            }}
            onToast={showToast}
          />
        </Suspense>
        <Toast msg={toastMsg} />
      </>
    );
  }

  if (siteStatus?.maintenance?.on) {
    return <MaintenanceView message={siteStatus.maintenance.message} />;
  }

  if (activeRoute === "privacy" || activeRoute === "terms") {
    const dest = signedIn ? (report ? "#/results" : "#/form") : "#/home";
    return (
      <>
        <Suspense fallback={<div className={c("pg")} />}>
          <LegalView
            mode={activeRoute}
            onBack={() => safeBack(dest)}
            onNavigate={navigate}
          />
        </Suspense>
        <Toast msg={toastMsg} />
      </>
    );
  }

  if (activeRoute === "notfound") {
    const dest = signedIn ? (report ? "#/results" : "#/form") : "#/home";
    const label = signedIn ? (report ? "View results" : "Go to form") : "Go home";
    return (
      <>
        <NotFoundView
          signedIn={signedIn}
          onNavigate={(hash) => {
            if (window.location.pathname !== "/") window.history.replaceState(null, "", "/");
            navigate(hash);
          }}
          primaryLabel={label}
          onPrimary={() => {
            if (window.location.pathname !== "/") {
              window.history.replaceState(null, "", "/");
            }
            navigate(dest);
          }}
          onBack={() => safeBack(dest)}
        />
        <Toast msg={toastMsg} />
      </>
    );
  }

  // Not known yet who is signed in: wait, instead of showing the home page for a moment.
  if (!authChecked && (cameFromSignIn || !["home", "signin", "lang"].includes(activeRoute))) {
    return (
      <div className={c("pg")}>
        <main className={c("wrap")}>
          <Waiting text={cameFromSignIn ? "Signing you in…" : "Loading…"} />
        </main>
      </div>
    );
  }

  if (!langChosen && activeRoute !== "lang") {
    activeRoute = "lang";
  } else if (!signedIn && activeRoute !== "lang" && activeRoute !== "home" && activeRoute !== "signin") {
    activeRoute = "home";
  } else if (signedIn && (activeRoute === "home" || activeRoute === "signin")) {
    activeRoute = report || restoringResults ? "results" : "form";
  }

  if (activeRoute === "lang") {
    return (
      <>
        <LanguageView
          onNavigate={navigate}
          onSelect={() => {
            navigate(signedIn ? (report ? "#/results" : "#/form") : "#/home");
          }}
        />
        <Toast msg={toastMsg} />
      </>
    );
  }

  if (activeRoute === "home") {
    return (
      <>
        <HomeView onNavigate={navigate} />
        <Toast msg={toastMsg} />
      </>
    );
  }

  if (activeRoute === "signin") {
    return (
      <>
        <SignInView
          onSignedIn={(signedInEmail, signedInAvatar, isNewAccount, signedInName) => {
            setHasAccount(true);
            if (signedInEmail) setUserEmail(signedInEmail);
            if (signedInName) setUserName(signedInName);
            if (signedInAvatar && AVATARS.some((a) => a.id === signedInAvatar)) {
              setAvatarId(signedInAvatar);
              saveAvatar(signedInAvatar);
            }
            if (isNewAccount) {
              setShowAvatarPopup(true);
            }
            navigate("#/form");
          }}
          onContinueGuest={
            !supabaseEnabled
              ? () => {
                  if (claimSessionData("guest")) setReport(null);
                  setGuestMode(true);
                  navigate("#/form");
                }
              : undefined
          }
          onBackHome={() => navigate("#/home")}
          onToast={showToast}
          signupsOpen={siteStatus?.signups_open ?? true}
          initialNotice={redirectError}
          initialMode={hashState.arg === "create" ? "signup" : "signin"}
        />
        <Toast msg={toastMsg} />
      </>
    );
  }

  let content: React.ReactNode = null;

  if (restoringResults && (activeRoute === "results" || activeRoute === "rankings" || activeRoute === "list" || activeRoute === "course")) {
    content = <Waiting text="Loading your saved results…" />;
  } else if (outOfDate && (activeRoute === "results" || activeRoute === "rankings" || activeRoute === "list" || activeRoute === "course")) {
    content = (
      <NewHandbook
        year={options?.handbook_year ?? null}
        oldYear={report?.handbook_year ?? null}
        listCount={courseList.uniCodes.length}
        onUpdate={() => {
          if (!savedForm) return navigate("#/form");
          runMutation.mutate(savedForm);
          navigate("#/analysing");
        }}
        onEdit={() => navigate("#/form")}
      />
    );
  } else if (activeRoute === "analysing") {
    content = (
      <AnalysingView
        isDone={runMutation.isSuccess}
        error={runError}
        progress={progress}
        onCompleteAnimation={() => navigate("#/results")}
        onRetry={() => {
          if (lastRequestRef.current) {
            runMutation.mutate(lastRequestRef.current);
          } else {
            setRunError(null);
            navigate("#/form");
          }
        }}
        onBackToForm={() => {
          setRunError(null);
          navigate("#/form");
        }}
      />
    );
  } else if (activeRoute === "results") {
    if (!report) {
      content = options ? (
        <FormWizard
          options={options}
          form={form}
          hasSavedReport={false}
          onChangeForm={setForm}
          onSubmit={(req) => {
            runMutation.mutate(req);
            navigate("#/analysing");
          }}
          onViewSaved={() => navigate("#/results")}
        />
      ) : null;
    } else {
      content = (
        <ResultsView
          report={report}
          courseList={courseList.uniCodes}
          onToggleCourse={courseList.toggleCourse}
          onEditResults={() => navigate("#/form")}
          onOpenRankings={() => navigate("#/rankings")}
          onNavigate={navigate}
        />
      );
    }
  } else if (activeRoute === "rankings" || activeRoute === "list") {
    if (!report) {
      content = <Waiting text="One moment…" />;
    } else {
      content = (
        <RankingsView
          report={report}
          showList={activeRoute === "list"}
          onShowList={(on) => {
            // the same page, so no new step in the browser history and no jump to the top
            window.history.replaceState(null, "", on ? "#/list" : "#/rankings");
            setHashState(parseHash());
          }}
          courseByCode={courseByCode}
          courseList={courseList.uniCodes}
          notInResults={courseList.notInResults}
          saveState={courseList.saveState}
          syncChoice={courseList.syncChoice}
          onResolveSyncChoice={(choice) => void courseList.resolveSyncChoice(choice)}
          onToggleCourse={courseList.toggleCourse}
          onMoveCourse={courseList.moveCourse}
          onMoveToTop={courseList.moveToTop}
          onReplaceList={courseList.replaceList}
          onClearList={courseList.clearList}
          onOpenCourse={(uni) => navigate(`#/course/${encodeURIComponent(uni)}`)}
          onNavigate={navigate}
          onToast={showToast}
        />
      );
    }
  } else if (activeRoute === "course") {
    const course = hashState.arg ? courseByCode.get(hashState.arg) : undefined;
    if (!report || !course) {
      content = <Waiting text="One moment…" />;
    } else {
      content = (
        <CourseDetailView
          report={report}
          course={course}
          startAtChat={hashState.part === "ask"}
          inListIndex={courseList.uniCodes.indexOf(course.uni_code)}
          onToggleCourse={courseList.toggleCourse}
          chatUsage={me?.usage?.chat ?? null}
          firstName={me?.first_name ?? null}
          onUpdateChatUsage={(usage) =>
            setMe((prev) =>
              prev ? { ...prev, usage: { ...prev.usage, chat: usage } } : prev,
            )
          }
          onBack={() => safeBack("#/results")}
          onOpenRankings={() => navigate("#/rankings")}
          onToast={showToast}
        />
      );
    }
  } else if (activeRoute === "me") {
    content = (
      <AccountView
        me={me}
        userEmail={userEmail}
        userName={userName}
        avatarId={avatarId}
        onOpenCourse={(uni) => navigate(`#/course/${encodeURIComponent(uni)}`)}
        onSignOut={() => void handleSignOut()}
        onShowTips={() => {
          showTipsAgain();
          showToast("Tips will show again on each page");
        }}
        onAccountDeleted={() => void handleAccountDeleted()}
      />
    );
  } else {
    content = options ? (
      <FormWizard
        options={options}
        form={form}
        hasSavedReport={Boolean(report)}
        firstName={me?.first_name ?? null}
        onChangeForm={setForm}
        onSubmit={(req) => {
          runMutation.mutate(req);
          navigate("#/analysing");
        }}
        onViewSaved={() => navigate("#/results")}
      />
    ) : optionsError ? (
      <div className={c("box wait")} role="alert">
        <p>
          {optionsError instanceof Error
            ? optionsError.message
            : "Unable to load form options. Check your connection and try again."}
        </p>
        <button type="button" className={c("btn small")} disabled={optionsLoading} onClick={() => void refetchOptions()}>
          {optionsLoading ? "Retrying…" : "Try again"}
        </button>
      </div>
    ) : (
      <Waiting text="Loading…" />
    );
  }

  // every announcement opens as a popup; only those that can't be dismissed also stay as a banner
  const bannerAnnouncements = (siteStatus?.announcements ?? []).filter((a) => !a.dismissible);

  return (
    <>
      <Shell
        active={activeRoute}
        me={me}
        avatarId={avatarId}
        listCount={courseList.uniCodes.length}
        onNavigate={navigate}
      >
        {bannerAnnouncements.length > 0 && (
          <div className={c("noprint")}>
            {bannerAnnouncements.map((a) => (
              <p key={a.id} className={c("banner", a.level === "warning" && "warn")} role="status">
                {pickText(lang, a.text_en, a.text_si, a.text_ta)}
              </p>
            ))}
          </div>
        )}
        <Suspense fallback={<Waiting text="Loading…" />}>
          {content}
        </Suspense>
      </Shell>
      <AnnouncementPopup
        announcements={siteStatus?.announcements}
        dismissedIds={dismissedAnnouncements}
        onDismiss={dismissAnnouncement}
        hold={showAvatarPopup || activeRoute === "analysing"}
      />
      {(activeRoute === "form" ||
        activeRoute === "results" ||
        activeRoute === "course" ||
        activeRoute === "rankings" ||
        activeRoute === "list") && <Tips key={activeRoute} page={activeRoute} />}
      {showAvatarPopup && (
        <AvatarPickerModal
          initialAvatar={avatarId}
          onSaved={(chosen) => {
            setAvatarId(chosen);
            setShowAvatarPopup(false);
          }}
          onToast={showToast}
        />
      )}
      <Toast msg={toastMsg} />
    </>
  );
}

export function App() {
  return (
    <ErrorBoundary>
      <AppThemeProvider>
        <MockupI18nProvider>
          <QueryClientProvider client={queryClient}>
            <AppShell />
          </QueryClientProvider>
        </MockupI18nProvider>
      </AppThemeProvider>
    </ErrorBoundary>
  );
}

export default App;
