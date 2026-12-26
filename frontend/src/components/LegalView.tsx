import { ThemeToggleButton } from "../theme/appTheme.tsx";
import { BackIcon, BrandMark } from "./BrandMark.tsx";

interface LegalViewProps {
  mode: "privacy" | "terms";
  onBack: () => void;
  onNavigate: (hash: string) => void;
}

const CONTACT_EMAIL = "info@podiguide.lk";
const UPDATED_DATE = "December 26, 2026";

export function LegalView({ mode, onBack, onNavigate }: LegalViewProps) {
  const isPrivacy = mode === "privacy";

  return (
    <div className="wrap" style={{ padding: "28px 0 64px", maxWidth: 820 }}>
      <div className="auth-top" style={{ marginBottom: 24 }}>
        <BrandMark href="#/home" onClick={() => onNavigate("#/home")} />
        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
          <ThemeToggleButton />
          <button type="button" className="btn sm outline" onClick={onBack}>
            <BackIcon /> Back
          </button>
        </div>
      </div>

      <article className="card panel reveal" style={{ display: "grid", gap: 18 }}>
        <header>
          <span className="label">{isPrivacy ? "Privacy" : "Legal"}</span>
          <h1 style={{ marginTop: 10, fontSize: "clamp(30px, 4.5vw, 42px)" }}>
            {isPrivacy ? (
              <>
                Privacy <span className="accent">Policy.</span>
              </>
            ) : (
              <>
                Terms of <span className="accent">Service.</span>
              </>
            )}
          </h1>
          <p className="faint" style={{ margin: "8px 0 0", fontSize: 13.5 }}>
            Last updated: {UPDATED_DATE}
          </p>
        </header>

        {isPrivacy ? (
          <div className="muted" style={{ display: "grid", gap: 16, fontSize: 15, lineHeight: 1.7 }}>
            <p style={{ margin: 0 }}>
              PodiGuide respects your privacy and aims to protect your personal information in line with
              Sri Lanka&apos;s Personal Data Protection Act (PDPA, No. 9 of 2022).
            </p>

            <section>
              <h3 style={{ margin: "0 0 6px", color: "var(--ink)" }}>1. Information we collect</h3>
              <ul style={{ margin: 0, paddingLeft: 20, display: "grid", gap: 4 }}>
                <li>Account details: your email address, display name, and sign-in provider (email/password or Google).</li>
                <li>Academic details you enter: A/L stream, A/L subjects and grades, O/L results, CGT mark, Z-score, admission district, home district/town, and course preferences.</li>
                <li>Usage data: your saved course shortlist, course chat messages, and daily usage counts.</li>
                <li>Security/anti-abuse hashes: one-way hashes to detect abnormal account sharing (never raw marks in that table).</li>
              </ul>
            </section>

            <section>
              <h3 style={{ margin: "0 0 6px", color: "var(--ink)" }}>2. Why we use it</h3>
              <ul style={{ margin: 0, paddingLeft: 20, display: "grid", gap: 4 }}>
                <li>To check your eligibility for Sri Lankan state university courses and estimate admission bands and travel times.</li>
                <li>To save your results, shortlist, and chat history across devices when you sign in.</li>
                <li>To answer your course-specific questions and improve reliability and prevent abuse.</li>
              </ul>
            </section>

            <section>
              <h3 style={{ margin: "0 0 6px", color: "var(--ink)" }}>3. Third-party &amp; cross-border services</h3>
              <p style={{ margin: 0 }}>
                To run PodiGuide, data may be securely processed by trusted service providers (which may operate outside Sri Lanka):
              </p>
              <ul style={{ margin: "6px 0 0", paddingLeft: 20, display: "grid", gap: 4 }}>
                <li><strong>Supabase</strong> — authentication and encrypted PostgreSQL database hosting.</li>
                <li><strong>Google OAuth</strong> — optional sign-in with your Google account.</li>
                <li><strong>AI/LLM API providers</strong> — to process course chat questions, career research, and optional AI preference matching.</li>
                <li><strong>Observability / tracing tools (e.g. Langfuse)</strong> — to monitor errors and service quality.</li>
              </ul>
            </section>

            <section>
              <h3 style={{ margin: "0 0 6px", color: "var(--ink)" }}>4. Data security &amp; retention</h3>
              <p style={{ margin: 0 }}>
                Database tables use Row Level Security (RLS) so clients cannot read other users&apos; records directly.
                We keep your account data only while your account is active or as needed to provide the service.
              </p>
            </section>

            <section>
              <h3 style={{ margin: "0 0 6px", color: "var(--ink)" }}>5. Your rights &amp; contact</h3>
              <p style={{ margin: 0 }}>
                You can clear your course chats anytime from the course page. To request access to, export, correction,
                or deletion of your account and personal data, contact us at{" "}
                <a href={`mailto:${CONTACT_EMAIL}`} style={{ color: "var(--blue-ink)", fontWeight: 600 }}>
                  {CONTACT_EMAIL}
                </a>
                .
              </p>
            </section>
          </div>
        ) : (
          <div className="muted" style={{ display: "grid", gap: 16, fontSize: 15, lineHeight: 1.7 }}>
            <section>
              <h3 style={{ margin: "0 0 6px", color: "var(--ink)" }}>1. Independent guide disclaimer</h3>
              <p style={{ margin: 0 }}>
                PodiGuide is an independent educational guide built using the UGC Student Handbook (2024/25) and historical cut-off data.
                We are <strong>not</strong> the official University Grants Commission (UGC) website. Always verify your final eligibility,
                rules, and application through the official UGC process.
              </p>
            </section>

            <section>
              <h3 style={{ margin: "0 0 6px", color: "var(--ink)" }}>2. AI &amp; estimates disclaimer</h3>
              <p style={{ margin: 0 }}>
                Course chat answers, career outlook summaries, travel-time estimates, and admission chance bands are informational guidance
                and may contain errors or change over time. They do not guarantee admission to any university or course.
              </p>
            </section>

            <section>
              <h3 style={{ margin: "0 0 6px", color: "var(--ink)" }}>3. Accounts &amp; acceptable use</h3>
              <ul style={{ margin: 0, paddingLeft: 20, display: "grid", gap: 4 }}>
                <li>Keep your login credentials secure and do not share one account across multiple students.</li>
                <li>Do not attempt to scrape, overload, reverse-engineer, or abuse the API or usage limits.</li>
                <li>We may suspend or deactivate accounts showing suspicious or abusive activity.</li>
              </ul>
            </section>

            <section>
              <h3 style={{ margin: "0 0 6px", color: "var(--ink)" }}>4. Availability &amp; changes</h3>
              <p style={{ margin: 0 }}>
                We may update features, usage limits, or these Terms as PodiGuide evolves. Continued use of the service after changes
                means you accept the updated Terms.
              </p>
            </section>

            <section>
              <h3 style={{ margin: "0 0 6px", color: "var(--ink)" }}>5. Contact</h3>
              <p style={{ margin: 0 }}>
                Questions about these Terms? Email us at{" "}
                <a href={`mailto:${CONTACT_EMAIL}`} style={{ color: "var(--blue-ink)", fontWeight: 600 }}>
                  {CONTACT_EMAIL}
                </a>
                .
              </p>
            </section>
          </div>
        )}

        <div
          style={{
            display: "flex",
            gap: 16,
            flexWrap: "wrap",
            paddingTop: 14,
            borderTop: "1px solid var(--line-soft)",
            fontSize: 13.5,
          }}
        >
          <a
            href="#/privacy"
            onClick={(e) => {
              e.preventDefault();
              onNavigate("#/privacy");
            }}
            style={{ color: isPrivacy ? "var(--ink)" : "var(--blue-ink)", fontWeight: isPrivacy ? 700 : 500 }}
          >
            Privacy Policy
          </a>
          <a
            href="#/terms"
            onClick={(e) => {
              e.preventDefault();
              onNavigate("#/terms");
            }}
            style={{ color: !isPrivacy ? "var(--ink)" : "var(--blue-ink)", fontWeight: !isPrivacy ? 700 : 500 }}
          >
            Terms of Service
          </a>
        </div>
      </article>
    </div>
  );
}
