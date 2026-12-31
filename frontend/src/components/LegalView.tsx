import { cx } from "../styles/tiles/cx.ts";
import page from "../styles/tiles/legal.module.css";
import { TopBar } from "./tiles/parts.tsx";

const c = cx(page);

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
    <div className={c("pg page")}>
      <TopBar home="#/home" homeLabel="PodiGuide home" onNavigate={onNavigate}>
        <button type="button" className={c("btn line small")} onClick={onBack}>
          Back
        </button>
      </TopBar>
      <main className={c("wrap")}>
        <div className={c("tabs")}>
          <button type="button" aria-pressed={isPrivacy} onClick={() => onNavigate("#/privacy")}>
            Privacy Policy
          </button>
          <button type="button" aria-pressed={!isPrivacy} onClick={() => onNavigate("#/terms")}>
            Terms of Service
          </button>
        </div>
        <h1>
          {isPrivacy ? "Privacy " : "Terms of "}
          <em>{isPrivacy ? "Policy" : "Service"}</em>
        </h1>
        <p className={c("muted sm")}>Last updated: {UPDATED_DATE}</p>
        <article className={c("box")}>
          {isPrivacy ? (
          <div>
            <p>
              PodiGuide respects your privacy and aims to protect your personal information in line with
              Sri Lanka&apos;s Personal Data Protection Act (PDPA, No. 9 of 2022).
            </p>

            <section>
              <h3>1. Information we collect</h3>
              <ul>
                <li>Account details: your email address, display name, and sign-in provider (email/password or Google).</li>
                <li>Academic details you enter: A/L stream, A/L subjects and grades, O/L results, CGT mark, Z-score, admission district, home district/town, and course preferences.</li>
                <li>Usage data: your saved course shortlist, course chat messages, and daily usage counts.</li>
                <li>Security/anti-abuse hashes: one-way hashes to detect abnormal account sharing (never raw marks in that table).</li>
              </ul>
            </section>

            <section>
              <h3>2. Why we use it</h3>
              <ul>
                <li>To check your eligibility for Sri Lankan state university courses and estimate admission bands and travel times.</li>
                <li>To save your results, shortlist, and chat history across devices when you sign in.</li>
                <li>To answer your course-specific questions and improve reliability and prevent abuse.</li>
              </ul>
            </section>

            <section>
              <h3>3. Third-party &amp; cross-border services</h3>
              <p>
                To run PodiGuide, data may be securely processed by trusted service providers (which may operate outside Sri Lanka):
              </p>
              <ul>
                <li><strong>Supabase</strong>: authentication and encrypted PostgreSQL database hosting.</li>
                <li><strong>Google OAuth</strong>: optional sign-in with your Google account.</li>
                <li><strong>AI/LLM API providers</strong>: to process course chat questions, career research, and optional AI preference matching.</li>
                <li><strong>Observability / tracing tools (e.g. Langfuse)</strong>: to monitor errors and service quality.</li>
              </ul>
            </section>

            <section>
              <h3>4. Data security &amp; retention</h3>
              <p>
                Database tables use Row Level Security (RLS) so clients cannot read other users&apos; records directly.
                We keep your account data only while your account is active or as needed to provide the service.
              </p>
            </section>

            <section>
              <h3>5. Your rights &amp; contact</h3>
              <p>
                You can clear your course chats anytime from the course page. To request access to, export, correction,
                or deletion of your account and personal data, contact us at{" "}
                <a href={`mailto:${CONTACT_EMAIL}`}>
                  {CONTACT_EMAIL}
                </a>
                .
              </p>
            </section>
          </div>
          ) : (
          <div>
            <section>
              <h3>1. Independent guide disclaimer</h3>
              <p>
                PodiGuide is an independent educational guide built using the UGC Student Handbook (2024/25) and historical cut-off data.
                We are <strong>not</strong> the official University Grants Commission (UGC) website. Always verify your final eligibility,
                rules, and application through the official UGC process.
              </p>
            </section>

            <section>
              <h3>2. AI &amp; estimates disclaimer</h3>
              <p>
                Course chat answers, career outlook summaries, travel-time estimates, and admission chance bands are informational guidance
                and may contain errors or change over time. They do not guarantee admission to any university or course.
              </p>
            </section>

            <section>
              <h3>3. Accounts &amp; acceptable use</h3>
              <ul>
                <li>Keep your login credentials secure and do not share one account across multiple students.</li>
                <li>Do not attempt to scrape, overload, reverse-engineer, or abuse the API or usage limits.</li>
                <li>We may suspend or deactivate accounts showing suspicious or abusive activity.</li>
              </ul>
            </section>

            <section>
              <h3>4. Availability &amp; changes</h3>
              <p>
                We may update features, usage limits, or these Terms as PodiGuide evolves. Continued use of the service after changes
                means you accept the updated Terms.
              </p>
            </section>

            <section>
              <h3>5. Contact</h3>
              <p>
                Questions about these Terms? Email us at{" "}
                <a href={`mailto:${CONTACT_EMAIL}`}>
                  {CONTACT_EMAIL}
                </a>
                .
              </p>
            </section>
          </div>
          )}
        </article>
      </main>
    </div>
  );
}
