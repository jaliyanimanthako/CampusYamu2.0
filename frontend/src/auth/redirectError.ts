/**
 * Supabase sends a refused sign-in back to us with the error in the address (#error=...&error_description=...), which
 * is no page of ours. Read it once before anything looks at the address, and put the sign-in page there instead.
 * Only our own words are shown: anyone can write an address, so its text must never reach the page.
 */
function takeRedirectError(): string | null {
  if (typeof window === "undefined" || window.location.pathname.startsWith("/ctrl")) return null;
  const hash = new URLSearchParams(window.location.hash.replace(/^#\/?/, ""));
  const query = new URLSearchParams(window.location.search);
  const params = [hash, query].find((p) => p.has("error") && (p.has("error_description") || p.has("error_code")));
  if (!params) return null;
  window.history.replaceState(null, "", `${window.location.pathname}#/signin`);
  if (/sign-ups are paused/i.test(params.get("error_description") ?? "")) {
    return "New accounts can't be created right now. Please try again later. If you already have an account, sign in below.";
  }
  if (params.get("error_code") === "otp_expired") {
    return "This email link has expired or was already used. Try signing in.";
  }
  return "Sign-in didn't work. Please try again.";
}

export const redirectError = takeRedirectError();
