import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { QueryClient, QueryClientProvider, useMutation, useQuery } from "@tanstack/react-query";
import {
  getMe,
  getMyResults,
  getOptions,
  postRecommendations,
  postRecommendationsStream,
  StreamUnsupportedError,
  setDemoMode,
} from "./api/client.ts";
import {
  BAND_ORDER,
  type CourseRow,
  type Me,
  type ProgressEvent,
  type RecommendationReport,
  type RecommendationRequest,
} from "./api/types.ts";
import {
  clearLocalAuthSession,
  getCurrentUser,
  getLocalAuthUser,
  getSupabase,
  hasLocalAccountToken,
  isAuthEnabled,
} from "./auth/supabase.ts";
import { AccountView } from "./components/AccountView.tsx";
import { AdminView } from "./components/AdminView.tsx";
import { AnalysingView } from "./components/AnalysingView.tsx";
import { AVATARS, loadSavedAvatar, saveAvatar, type AvatarId } from "./components/AnimalAvatar.tsx";
import { AvatarPickerModal } from "./components/AvatarPickerModal.tsx";
import { CourseDetailView } from "./components/CourseDetailView.tsx";
import { DEFAULT_FORM_STATE, FormWizard, type FormState } from "./components/FormWizard.tsx";
import { HomeView } from "./components/HomeView.tsx";
import { LanguageView } from "./components/LanguageView.tsx";
import { RankingsView } from "./components/RankingsView.tsx";
import { ResultsView } from "./components/ResultsView.tsx";
import { Shell, type AppRoute } from "./components/Shell.tsx";
import { SignInView } from "./components/SignInView.tsx";
import { MockupI18nProvider, useMockupI18n } from "./i18n/mockupI18n.tsx";
import { loadReport, resetAllSessionData, saveReport } from "./state/sessionStore.ts";
import { AppThemeProvider } from "./theme/appTheme.tsx";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      refetchOnWindowFocus: false,
      staleTime: 60_000,
    },
  },
});

function parseHash(): { route: AppRoute; arg?: string } {
  const raw = window.location.hash.replace(/^#\/?/, "");
  const [head, arg] = raw.split("/");
  if (!head && window.location.pathname.replace(/\/+$/, "") === "/ctrl") {
    return { route: "ctrl" };
  }
  switch (head) {
    case "lang":
    case "home":
    case "signin":
    case "form":
    case "analysing":
    case "results":
    case "rankings":
    case "course":
    case "me":
    case "ctrl":
      return { route: head, arg: arg ? decodeURIComponent(arg) : undefined };
    default:
      return { route: "home" };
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
  const { langChosen } = useMockupI18n();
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
  const [report, setReport] = useState<RecommendationReport | null>(() => loadReport());
  const [restoringResults, setRestoringResults] = useState<boolean>(
    () => (supabaseEnabled || hasLocalAccountToken()) && !loadReport(),
  );
  const [form, setForm] = useState<FormState>(DEFAULT_FORM_STATE);
  const [me, setMe] = useState<Me | null>(null);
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
    const onHashChange = () => {
      setHashState(parseHash());
      window.scrollTo({ top: 0 });
    };
    window.addEventListener("hashchange", onHashChange);
    return () => window.removeEventListener("hashchange", onHashChange);
  }, []);

  useEffect(() => {
    if (!supabaseEnabled) return;
    const sb = getSupabase();
    if (!sb) return;

    getCurrentUser().then((user) => {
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

  const { data: options } = useQuery({
    queryKey: ["options"],
    queryFn: async () => {
      try {
        return await getOptions();
      } catch {
        setDemoMode(true);
        showToast("API offline, running with sample data.");
        return await getOptions();
      }
    },
    enabled: signedIn,
  });

  useEffect(() => {
    if (!hasAccount) {
      setRestoringResults(false);
      return;
    }
    getMe()
      .then(setMe)
      .catch(() => {});
    getMyResults()
      .then((saved) => {
        saveReport(saved.report, saved.used_llm);
        setReport(saved.report);
        if (saved.form) setForm(formStateFromSaved(saved.form));
      })
      .catch(() => {})
      .finally(() => setRestoringResults(false));
  }, [hasAccount]);

  const runMutation = useMutation({
    mutationFn: async (req: RecommendationRequest) => {
      setProgress([]);
      const onProgress = (event: ProgressEvent) => setProgress((prev) => [...prev, event]);
      const run = async () => {
        try {
          return await postRecommendationsStream(req, onProgress);   // live steps for the analysing screen
        } catch (err) {
          if (err instanceof StreamUnsupportedError) return await postRecommendations(req);   // older backend
          throw err;
        }
      };
      try {
        return await run();
      } catch (err) {
        if (err instanceof Error && err.message.includes("Unable to reach")) {
          setDemoMode(true);
          return await run();
        }
        throw err;
      }
    },
    onSuccess: (res) => {
      saveReport(res.report, res.used_llm);
      setReport(res.report);
      if (hasAccount) {
        getMe().then(setMe).catch(() => {});
      }
    },
    onError: (err) => {
      showToast(err instanceof Error ? err.message : "Failed to run recommendations");
      navigate("#/form");
    },
  });

  const courseByCode = useMemo(() => buildCourseMap(report), [report]);

  const handleSignOut = async () => {
    const sb = getSupabase();
    if (sb) await sb.auth.signOut();
    clearLocalAuthSession();
    resetAllSessionData();
    setReport(null);
    setMe(null);
    setHasAccount(false);
    setGuestMode(false);
    setUserEmail(null);
    setUserName(null);
    navigate("#/home");
  };

  let activeRoute: AppRoute = hashState.route;
  if (activeRoute === "ctrl") {
    return (
      <>
        <AdminView
          onExitAdmin={() => {
            if (window.location.pathname.startsWith("/ctrl")) {
              window.history.replaceState(null, "", "/#/home");
            }
            navigate("#/home");
          }}
          onToast={showToast}
        />
        <div id="toast" className={toastMsg ? "show" : ""} role="status">
          {toastMsg ?? ""}
        </div>
      </>
    );
  }
  if (!langChosen && activeRoute !== "lang") {
    activeRoute = "lang";
  } else if (!signedIn && activeRoute !== "lang" && activeRoute !== "home" && activeRoute !== "signin") {
    activeRoute = "home";
  } else if (signedIn && (activeRoute === "home" || activeRoute === "signin")) {
    activeRoute = report ? "results" : "form";
  }

  if (activeRoute === "lang") {
    return (
      <>
        <LanguageView
          onSelect={() => {
            navigate(signedIn ? (report ? "#/results" : "#/form") : "#/home");
          }}
        />
        <div id="toast" className={toastMsg ? "show" : ""} role="status">
          {toastMsg ?? ""}
        </div>
      </>
    );
  }

  if (activeRoute === "home") {
    return (
      <>
        <HomeView
          onStart={() => {
            navigate(signedIn ? (report ? "#/results" : "#/form") : "#/signin");
          }}
        />
        <div id="toast" className={toastMsg ? "show" : ""} role="status">
          {toastMsg ?? ""}
        </div>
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
                  setGuestMode(true);
                  navigate("#/form");
                }
              : undefined
          }
          onBackHome={() => navigate("#/home")}
          onToast={showToast}
        />
        <div id="toast" className={toastMsg ? "show" : ""} role="status">
          {toastMsg ?? ""}
        </div>
      </>
    );
  }

  let content: React.ReactNode = null;

  if (restoringResults && (activeRoute === "results" || activeRoute === "rankings" || activeRoute === "course")) {
    content = <div className="card empty">Loading your saved results…</div>;
  } else if (activeRoute === "analysing") {
    content = (
      <AnalysingView
        isDone={runMutation.isSuccess}
        progress={progress}
        onCompleteAnimation={() => navigate("#/results")}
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
          onToast={showToast}
        />
      ) : null;
    } else {
      content = (
        <ResultsView
          report={report}
          onEditResults={() => navigate("#/form")}
          onOpenRankings={() => navigate("#/rankings")}
          onOpenCourse={(uni) => navigate(`#/course/${encodeURIComponent(uni)}`)}
        />
      );
    }
  } else if (activeRoute === "rankings") {
    if (!report) {
      navigate("#/form");
    } else {
      content = (
        <RankingsView
          report={report}
          onOpenCourse={(uni) => navigate(`#/course/${encodeURIComponent(uni)}`)}
        />
      );
    }
  } else if (activeRoute === "course") {
    const course = hashState.arg ? courseByCode.get(hashState.arg) : undefined;
    if (!report || !course) {
      navigate("#/results");
    } else {
      content = (
        <CourseDetailView
          report={report}
          course={course}
          chatUsage={me?.usage?.chat ?? null}
          firstName={me?.first_name ?? null}
          onUpdateChatUsage={(usage) =>
            setMe((prev) =>
              prev ? { ...prev, usage: { ...prev.usage, chat: usage } } : prev,
            )
          }
          onBack={() => window.history.back()}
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
        onToast={showToast}
      />
    ) : (
      <div className="card empty">Loading options…</div>
    );
  }

  return (
    <>
      <Shell active={activeRoute} me={me} avatarId={avatarId} onNavigate={navigate}>
        {content}
      </Shell>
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
      <div id="toast" className={toastMsg ? "show" : ""} role="status">
        {toastMsg ?? ""}
      </div>
    </>
  );
}

export function App() {
  return (
    <AppThemeProvider>
      <MockupI18nProvider>
        <QueryClientProvider client={queryClient}>
          <AppShell />
        </QueryClientProvider>
      </MockupI18nProvider>
    </AppThemeProvider>
  );
}

export default App;
