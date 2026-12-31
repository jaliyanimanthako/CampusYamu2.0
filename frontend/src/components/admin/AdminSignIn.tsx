import { useState, type FormEvent } from "react";
import { c } from "./parts.tsx";

/** `error` stays with the page above: it is also set when a sign-in ends while the panel is open. */
export function AdminSignIn({ error, busy, onSignIn }: {
  error: string;
  busy: boolean;
  onSignIn: (email: string, password: string) => void;
}) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [show, setShow] = useState(false);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    onSignIn(email.trim(), password);
  };

  return (
    <div className={c("gate")}>
      <form onSubmit={submit} noValidate>
        <img src="/brand/logo-whales.svg" alt="" />
        <h1>Admin <em>sign in</em></h1>
        <p className={c("muted")}>For PodiGuide admins only.</p>
        <div className={c("field")}>
          <label htmlFor="admin-email">Email</label>
          <input
            id="admin-email"
            className={c("input")}
            type="email"
            autoComplete="username"
            placeholder="you@example.com"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
          />
        </div>
        <div className={c("field")}>
          <label htmlFor="admin-pw">Password</label>
          <div className={c("pw")}>
            <input
              id="admin-pw"
              className={c("input")}
              type={show ? "text" : "password"}
              autoComplete="current-password"
              placeholder="••••••••"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
            <button
              type="button"
              className={c("ib")}
              aria-label={show ? "Hide password" : "Show password"}
              aria-pressed={show}
              onClick={() => setShow((v) => !v)}
            >
              <svg viewBox="0 0 24 24" aria-hidden="true">
                <path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z" />
                <circle cx="12" cy="12" r="3" />
                {show && <path d="M3 3l18 18" />}
              </svg>
            </button>
          </div>
        </div>
        {error && <p className={c("er")} role="alert">{error}</p>}
        <button className={c("btn")} type="submit" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button>
        <p className={c("muted sm")}>No admin account? Ask the project owner to make yours an admin.</p>
      </form>
    </div>
  );
}
