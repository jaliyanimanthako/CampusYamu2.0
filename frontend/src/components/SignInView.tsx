import { useEffect, useRef, useState, type FormEvent, type InputHTMLAttributes } from "react";
import { postSignIn, postSignUp } from "../api/client.ts";
import {
  getSupabase,
  isSupabaseEnabled,
  setLocalAuthSession,
} from "../auth/supabase.ts";
import { useMockupI18n } from "../i18n/mockupI18n.tsx";
import { cx, only } from "../styles/tiles/cx.ts";
import page from "../styles/tiles/signIn.module.css";
import { type AvatarId } from "./AnimalAvatar.tsx";
import { LangMenu } from "./LangMenu.tsx";
import { ModeButton, Word, linkTo } from "./tiles/parts.tsx";
import { PeopleTiles } from "./tiles/PeopleTiles.tsx";

const c = only(page);
const root = `${cx()("pg")} ${c("page")}`;

type Mode = "signin" | "signup";
type Field = "email" | "pw" | "pw2";

const HEAD: Record<Mode, { title: [string, string]; sub: string; hey: string; line: string }> = {
  signin: {
    title: ["Find your", "course."],
    sub: "Sign in to see the courses you can apply for and the list you saved.",
    hey: "Welcome back",
    line: "Your courses are where you left them.",
  },
  signup: {
    title: ["Create your", "account."],
    sub: "Enter your A/L results once and see every course you can apply for.",
    hey: "Nice to meet you",
    line: "126 courses. One search.",
  },
};

interface SignInViewProps {
  onSignedIn: (email?: string, avatar?: AvatarId, isNewAccount?: boolean, name?: string) => void;
  onContinueGuest?: () => void;
  onBackHome: () => void;
  onToast: (msg: string) => void;
  signupsOpen?: boolean;
  /** Why the student was sent back here, e.g. a refused Google sign-in. */
  initialNotice?: string | null;
  /** "Get started" opens the create-account form, "Sign in" the other one. */
  initialMode?: Mode;
}

/** Matches Supabase's password rule: 10+ chars, lowercase, uppercase, number, and symbol. */
export function passwordMeetsRule(password: string): boolean {
  return (
    password.length >= 10 &&
    /[a-z]/.test(password) &&
    /[A-Z]/.test(password) &&
    /\d/.test(password) &&
    /[^A-Za-z0-9]/.test(password)
  );
}

function getPasswordFeedback(password: string): string | null {
  const missing: string[] = [];
  if (password.length < 10) missing.push("at least 10 characters");
  if (!/[a-z]/.test(password)) missing.push("a lowercase letter");
  if (!/[A-Z]/.test(password)) missing.push("an uppercase letter");
  if (!/\d/.test(password)) missing.push("a number");
  if (!/[^A-Za-z0-9]/.test(password)) missing.push("a symbol (like @, #, or !)");
  if (missing.length === 0) return null;
  if (missing.length === 1) return `Password needs ${missing[0]}.`;
  const last = missing.pop();
  return `Password needs ${missing.join(", ")} and ${last}.`;
}

function friendlyAuthError(message: string): string {
  const m = message.toLowerCase();
  if (m.includes("password should contain")) {
    return "Use at least 10 characters with an uppercase letter, a lowercase letter, a number, and a symbol (like @, #, or !).";
  }
  if (m.includes("invalid login credentials")) {
    return "Wrong email or password. Please check and try again.";
  }
  if (m.includes("already registered") || m.includes("already exists")) {
    return "An account with this email already exists. Try signing in instead.";
  }
  if (m.includes("email not confirmed")) {
    return "Please verify your email first: check your inbox for the confirmation link.";
  }
  if (m.includes("rate limit") || m.includes("too many")) {
    return "Too many attempts. Please wait a minute and try again.";
  }
  return message;
}

/** A password box with a button to show what was typed. */
function PasswordInput({ what, ...input }: { what: string } & InputHTMLAttributes<HTMLInputElement>) {
  const [visible, setVisible] = useState(false);
  return (
    <div className={c("box pw")}>
      <input className={c("input")} type={visible ? "text" : "password"} {...input} />
      <button
        type="button"
        className={c("eye")}
        aria-label={`Show ${what}`}
        aria-pressed={visible}
        onClick={() => setVisible((v) => !v)}
      >
        <svg viewBox="0 0 24 24" aria-hidden="true">
          <path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z" />
          <circle cx="12" cy="12" r="3" />
          <path className={c("slash")} d="M3 3l18 18" />
        </svg>
      </button>
    </div>
  );
}

export function SignInView({
  onSignedIn,
  onContinueGuest,
  onBackHome,
  onToast,
  signupsOpen = true,
  initialNotice = null,
  initialMode = "signin",
}: SignInViewProps) {
  const { t } = useMockupI18n();
  const supabaseOn = isSupabaseEnabled();

  const [chosenMode, setMode] = useState<Mode>(initialMode);
  // while an admin has paused sign-ups there is only the sign-in, also for someone already on the create form
  const mode = signupsOpen ? chosenMode : "signin";
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(initialNotice);
  const [formError, setFormError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Partial<Record<Field, string>>>({});
  // the address a confirmation link was sent to: the "Check your email" panel takes the place of the form
  const [sentTo, setSentTo] = useState<string | null>(null);
  const formRef = useRef<HTMLFormElement>(null);
  const doneRef = useRef<HTMLDivElement>(null);

  useEffect(() => setMode(initialMode), [initialMode]);
  useEffect(() => {
    if (sentTo) doneRef.current?.focus();
  }, [sentTo]);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setNotice(null);
    setFormError(null);

    const trimmedEmail = email.trim();
    const creating = mode === "signup";
    const wrong: Partial<Record<Field, string>> = {};
    if (!/^\S+@\S+$/.test(trimmedEmail)) wrong.email = "Enter a valid email address.";
    const pwProblem = creating ? getPasswordFeedback(password) : password ? null : "Enter your password.";
    if (pwProblem) wrong.pw = pwProblem;
    if (creating && password !== confirmPassword) wrong.pw2 = t("signup.pwMismatch");
    setFieldErrors(wrong);
    const first = (["email", "pw", "pw2"] as const).find((f) => wrong[f]);
    if (first) {
      formRef.current?.querySelector<HTMLInputElement>(`#${first}`)?.focus();
      return;
    }

    setBusy(true);
    try {
      const sb = getSupabase();
      if (sb) {
        if (mode === "signin") {
          const { data, error } = await sb.auth.signInWithPassword({
            email: trimmedEmail,
            password,
          });
          if (error) {
            setFormError(friendlyAuthError(error.message));
            return;
          }
          const metaAvatar = data.user?.user_metadata?.avatar as AvatarId | undefined;
          const metaName =
            (data.user?.user_metadata?.full_name as string | undefined) ||
            (data.user?.user_metadata?.name as string | undefined);
          onSignedIn(data.user?.email ?? trimmedEmail, metaAvatar, false, metaName);
        } else {
          const { data, error } = await sb.auth.signUp({
            email: trimmedEmail,
            password,
            options: {
              emailRedirectTo: window.location.origin + window.location.pathname,
              data: name.trim() ? { full_name: name.trim() } : undefined,
            },
          });
          if (error) {
            setFormError(friendlyAuthError(error.message));
            return;
          }
          if (data.session) {
            onSignedIn(data.user?.email ?? trimmedEmail, undefined, true, name.trim() || undefined);
          } else {
            setSentTo(trimmedEmail);
            setMode("signin");
            setPassword("");
            setConfirmPassword("");
          }
        }
      } else {
        const res =
          mode === "signin"
            ? await postSignIn({ email: trimmedEmail, password })
            : await postSignUp({
                email: trimmedEmail,
                password,
                name: name.trim(),
              });
        setLocalAuthSession(res.access_token, res.user);
        onSignedIn(
          res.user.email,
          res.user.avatar as AvatarId | undefined,
          mode === "signup",
          res.user.name || undefined,
        );
      }
    } catch (err) {
      setFormError(friendlyAuthError(err instanceof Error ? err.message : t("error")));
    } finally {
      setBusy(false);
    }
  };

  const switchMode = (next: Mode) => {
    setMode(next);
    setNotice(null);
    setFormError(null);
    setFieldErrors({});
  };

  // a field's error goes away as soon as the student corrects it
  const clearError = (f: Field) => fieldErrors[f] && setFieldErrors({ ...fieldErrors, [f]: undefined });
  const errorProps = (f: Field, describedBy = "") => ({
    "aria-invalid": fieldErrors[f] ? true : undefined,
    "aria-describedby": `${describedBy} ${f}-err`.trim(),
  });

  const handleGoogleSignIn = async () => {
    const sb = getSupabase();
    if (!sb) return;
    setBusy(true);
    setNotice(null);
    try {
      const { error } = await sb.auth.signInWithOAuth({
        provider: "google",
        options: {
          redirectTo: window.location.origin + window.location.pathname,
        },
      });
      if (error) {
        onToast(error.message);
        setBusy(false);
      }
    } catch (err) {
      onToast(err instanceof Error ? err.message : t("error"));
      setBusy(false);
    }
  };

  const head = HEAD[mode];

  return (
    <div className={root}>
      <header>
        <div className={c("bar")}>
          <a className={c("brand")} aria-label="PodiGuide home" {...linkTo("#/home", onBackHome)}>
            <img src="/brand/logo-whales.svg" alt="" />
            <Word />
          </a>
          <div className={c("right")}>
            <a className={c("home")} {...linkTo("#/home", onBackHome)}>
              Back to home
            </a>
            <LangMenu />
            <ModeButton className={c("mode")} />
          </div>
        </div>
      </header>

      <main>
        <section className={c("form")}>
          {sentTo ? (
            <div className={c("done")} ref={doneRef} tabIndex={-1}>
              <p className={c("script")}>Almost there</p>
              <h1>
                Check your <em>email.</em>
              </h1>
              <p className={c("sub")}>
                We sent a confirmation link to <b>{sentTo}</b>. Open it, then sign in.
              </p>
              <button type="button" className={c("btn main")} onClick={() => setSentTo(null)}>
                Back to sign in
              </button>
            </div>
          ) : (
            <div>
              <h1>
                {head.title[0]} <em>{head.title[1]}</em>
              </h1>
              <p className={c("sub")}>{head.sub}</p>
              {notice && (
                <p className={c("note")} role="status">
                  {notice}
                </p>
              )}
              <form ref={formRef} onSubmit={handleSubmit} noValidate>
                {supabaseOn && (
                  <>
                    <button type="button" className={c("btn line")} disabled={busy} onClick={() => void handleGoogleSignIn()}>
                      <svg width="18" height="18" viewBox="0 0 24 24" aria-hidden="true"> 
                  <path fill="#4285F4" d="M23.52 12.27c0-.85-.08-1.68-.22-2.48H12v4.69h6.46a5.52 5.52 0 0 1-2.39 3.62v3.01h3.87c2.26-2.08 3.58-5.15 3.58-8.84z" /> 
                  <path fill="#34A853" d="M12 24c3.24 0 5.95-1.07 7.94-2.91l-3.87-3.01c-1.07.72-2.45 1.15-4.07 1.15-3.13 0-5.78-2.11-6.73-4.96H1.27v3.1A12 12 0 0 0 12 24z" /> 
                  <path fill="#FBBC05" d="M5.27 14.27A7.2 7.2 0 0 1 4.89 12c0-.79.14-1.56.38-2.27v-3.1H1.27A12 12 0 0 0 0 12c0 1.94.46 3.77 1.27 5.37l4-3.1z" /> 
                  <path fill="#EA4335" d="M12 4.77c1.76 0 3.34.61 4.58 1.8l3.44-3.44C17.95 1.19 15.24 0 12 0A12 12 0 0 0 1.27 6.63l4 3.1C6.22 6.88 8.87 4.77 12 4.77z" />
                </svg>
                      Continue with Google
                    </button>
                    <div className={c("or")}>{t("or")}</div>
                  </>
                )}
                {mode === "signup" && (
                  <div className={c("field")}>
                    <label htmlFor="name">Name (optional)</label>
                    <input
                      className={c("input")}
                      id="name"
                      type="text"
                      autoComplete="name"
                      placeholder="Your name"
                      value={name}
                      onChange={(e) => setName(e.target.value)}
                    />
                  </div>
                )}
                <div className={c("field")}>
                  <label htmlFor="email">{t("email")}</label>
                  <input
                    className={c("input")}
                    id="email"
                    type="email"
                    autoComplete="email"
                    placeholder="you@example.com"
                    value={email}
                    onChange={(e) => {
                      setEmail(e.target.value);
                      clearError("email");
                    }}
                    {...errorProps("email")}
                  />
                  <p className={c("err")} id="email-err">
                    {fieldErrors.email}
                  </p>
                </div>
                <div className={c("field")}>
                  <label htmlFor="pw">{t("password")}</label>
                  <PasswordInput
                    what="password"
                    id="pw"
                    autoComplete={mode === "signin" ? "current-password" : "new-password"}
                    value={password}
                    onChange={(e) => {
                      setPassword(e.target.value);
                      clearError("pw");
                    }}
                    {...errorProps("pw", mode === "signup" ? "pw-hint" : "")}
                  />
                  {mode === "signup" && (
                    <p className={c("hint")} id="pw-hint">
                      {t("signup.pwRule")}
                    </p>
                  )}
                  <p className={c("err")} id="pw-err">
                    {fieldErrors.pw}
                  </p>
                </div>
                {mode === "signup" && (
                  <div className={c("field")}>
                    <label htmlFor="pw2">Confirm password</label>
                    <PasswordInput
                      what="confirm password"
                      id="pw2"
                      autoComplete="new-password"
                      value={confirmPassword}
                      onChange={(e) => {
                        setConfirmPassword(e.target.value);
                        clearError("pw2");
                      }}
                      {...errorProps("pw2")}
                    />
                    <p className={c("err")} id="pw2-err">
                      {fieldErrors.pw2}
                    </p>
                  </div>
                )}
                {formError && (
                  <p className={c("err")} role="alert">
                    {formError}
                  </p>
                )}
                <button type="submit" className={c("btn main")} disabled={busy}>
                  {mode === "signin"
                    ? t(busy ? "signin.busy" : "signin.btn")
                    : busy
                      ? "Creating account…"
                      : "Create account"}
                  <i aria-hidden="true">→</i>
                </button>
                {!signupsOpen ? (
                  <p className={c("swap")} role="status">
                    Already have an account? Sign in above.
                  </p>
                ) : (
                  <p className={c("swap")}>
                    {mode === "signin" ? "New to PodiGuide?" : "Already have an account?"}{" "}
                    <button type="button" disabled={busy} onClick={() => switchMode(mode === "signin" ? "signup" : "signin")}>
                      {t(mode === "signin" ? "signin.create" : "signin.btn")}
                    </button>
                  </p>
                )}
                {!supabaseOn && onContinueGuest && (
                  <button type="button" className={c("guest")} onClick={onContinueGuest}>
                    Continue without an account (guest mode)
                  </button>
                )}
                <p className={c("legal")}>
                  By continuing, you agree to our <a href="#/terms">Terms of Service</a> and{" "}
                  <a href="#/privacy">Privacy Policy</a>.
                </p>
              </form>
            </div>
          )}
        </section>

        <aside className={c("art")}>
          <div className={c("say")}>
            <p className={c("script")}>{head.hey}</p>
            <p>{head.line}</p>
          </div>
          <PeopleTiles variant="signin" gone={Boolean(sentTo)} />
        </aside>
      </main>
    </div>
  );
}
