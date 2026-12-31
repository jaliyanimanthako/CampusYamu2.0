import { useEffect, useRef, useState, type FormEvent } from "react";
import type { Options, RecommendationRequest } from "../api/types.ts";
import { cx } from "../styles/tiles/cx.ts";
import page from "../styles/tiles/form.module.css";
import { FORM_STEPS } from "../utils/course.ts";

const c = cx(page);

export interface FormState {
  stream: string;
  al: [string, string][];
  ol: Record<string, string>;
  cgt: string;
  z_score: string;
  admission_district: string;
  home_district: string;
  home_town: string;
  preferences: string;
  use_llm: boolean;
}

export const DEFAULT_FORM_STATE: FormState = {
  stream: "Physical Science",
  al: [
    ["Combined Mathematics", "A"],
    ["Physics", "B"],
    ["Chemistry", "C"],
  ],
  ol: { Science: "B", English: "B", Mathematics: "A" },
  cgt: "40",
  z_score: "1.5600",
  admission_district: "Gampaha",
  home_district: "Gampaha",
  home_town: "Minuwangoda",
  preferences: "engineering, design",
  use_llm: false,
};

interface FormWizardProps {
  options: Options;
  form: FormState;
  hasSavedReport: boolean;
  onChangeForm: (next: FormState) => void;
  onSubmit: (req: RecommendationRequest) => void;
  onViewSaved: () => void;
  /** Signed-in student's first name from GET /v1/me; null for guests or before it loads. */
  firstName?: string | null;
}

const zHint = (z: number): string =>
  Number.isNaN(z)
    ? "No Z-score: every course will show as “no history”."
    : z >= 2.5
      ? "Wow! Top of the range: most courses are open to you."
      : z >= 2
        ? "Top of the range: most courses are open to you."
        : z >= 1.2
          ? "A strong score for most science and management courses."
          : z >= 0.5
            ? "Good for many courses. Medicine and engineering will be a reach."
            : "Focus on courses with lower cut-offs and on your interests.";

/** Podi's face shows how good the score is (`public/art/moods`). */
const MOODS = ["wait", "sad", "neutral", "happy", "joy", "wow"] as const;
const zMood = (z: number): (typeof MOODS)[number] =>
  Number.isNaN(z) ? "wait" : z >= 2.5 ? "wow" : z >= 2 ? "joy" : z >= 1.2 ? "happy" : z >= 0.5 ? "neutral" : "sad";

function Grades({
  name,
  options,
  value,
  onPick,
}: {
  name: string;
  options: readonly string[];
  value: string | undefined;
  onPick: (grade: string) => void;
}) {
  return (
    <div className={c("gr")} role="group" aria-label={`${name} grade`}>
      {options.map((g) => (
        <button key={g} type="button" aria-pressed={g === value} onClick={() => onPick(g)}>
          {g}
        </button>
      ))}
    </div>
  );
}

const Opts = ({ items }: { items: readonly string[] }) =>
  items.map((x) => (
    <option key={x} value={x}>
      {x}
    </option>
  ));

const INTEREST_CHIPS = ["medicine", "computing", "law", "management", "architecture", "teaching"];

export function FormWizard({
  options,
  form,
  hasSavedReport,
  onChangeForm,
  onSubmit,
  onViewSaved,
  firstName = null,
}: FormWizardProps) {
  const [step, setStep] = useState(0);

  const [error, setError] = useState("");
  const formRef = useRef<HTMLFormElement>(null);
  const moved = useRef(false);

  const zVal = Number.parseFloat(form.z_score);
  const hasZ = !Number.isNaN(zVal);
  const mood = zMood(zVal);

  const goTo = (next: number, problem = "") => {
    moved.current = next !== step;
    setStep(next);
    setError(problem);
  };

  // a new step: read its title out and bring the top of the form into view
  useEffect(() => {
    if (!moved.current) return;
    moved.current = false;
    formRef.current?.querySelector("h2")?.focus({ preventScroll: true });
    if ((formRef.current?.getBoundingClientRect().top ?? 0) < 80) formRef.current?.scrollIntoView();
  }, [step]);

  // the faces are ready before they are needed
  useEffect(() => {
    for (const m of MOODS) new Image().src = `/art/moods/${m}.webp`;
  }, []);

  const handleStreamSelect = (stream: string) => {
    const defaults = options.stream_hints?.[stream]?.defaults ?? [];
    const nextAl: [string, string][] =
      defaults.length === 3
        ? defaults.map((sub, i) => [sub, form.al[i]?.[1] ?? "A"])
        : form.al;
    onChangeForm({ ...form, stream, al: nextAl });
  };

  const handleAddInterestTag = (tag: string) => {
    const cur = form.preferences.trim();
    const next = cur ? `${cur.replace(/,$/, "")}, ${tag}` : tag;
    onChangeForm({ ...form, preferences: next });
  };

  const townList = options.towns[form.home_district] ?? [];

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    const last = step === FORM_STEPS.length - 1;
    const cgtNum = Number(form.cgt);
    if ((last || step === 0) && new Set(form.al.map(([sub]) => sub)).size !== 3) {
      return goTo(0, "Choose three different A/L subjects.");
    }
    if ((last || step === 1) && (form.cgt.trim() === "" || Number.isNaN(cgtNum) || cgtNum < 0 || cgtNum > 100)) {
      return goTo(1, "The Common General Test mark must be between 0 and 100.");
    }
    if ((last || step === 2) && !townList.includes(form.home_town)) {
      return goTo(2, "Choose your home town.");
    }
    if (!last) return goTo(step + 1);

    onSubmit({
      stream: form.stream,
      al: form.al.map(([subject, grade]) => ({ subject, grade })),
      ol: Object.entries(form.ol).map(([subject, grade]) => ({ subject, grade })),
      cgt: cgtNum,
      z_score: form.z_score.trim() === "" ? null : Number(form.z_score),
      admission_district: form.admission_district,
      home_district: form.home_district,
      home_town: form.home_town,
      preferences: form.preferences,
      use_llm: form.use_llm,
      suggestions: 20,
    });
  };

  const setAl = (idx: number, subject: string, grade: string) =>
    onChangeForm({ ...form, al: form.al.map((x, i) => (i === idx ? [subject, grade] : x)) });

  return (
    <div className={c("page")}>
      {hasSavedReport && step === 0 && (
        <div className={c("saved")}>
          <span className={c("tag band b-reach")}>Saved</span>
          <span className={c("muted")}>You have a saved search from last time.</span>
          <button type="button" className={c("btn line small push")} onClick={onViewSaved}>
            View courses <i aria-hidden="true">→</i>
          </button>
        </div>
      )}
      <p className={c("kick")}>Hi {firstName || "there"}, let’s find the courses you can apply for</p>
      <h1>
        Your A/L <em>results</em>
      </h1>
      <div className={c("lay")}>
        <div className={c("pie")} data-tip="form-steps" role="group" aria-label="Steps">
          {FORM_STEPS.map((label, i) => (
            <button
              key={label}
              type="button"
              className={c(i < step && "done")}
              aria-current={i === step ? "step" : undefined}
              onClick={() => goTo(i)}
            >
              <span>
                <i>{i < step ? "✓" : i + 1}</i>
                {label}
              </span>
            </button>
          ))}
          <div className={c("mid")} aria-hidden="true">
            <img src="/brand/logo-whales.svg" alt="" />
          </div>
        </div>

        <form ref={formRef} className={c("box")} onSubmit={handleSubmit} noValidate>
          {step === 0 && (
            <>
              <div>
                <h2 tabIndex={-1}>Stream and subjects</h2>
                <p className={c("muted")}>
                  Pick your stream and we’ll fill in the usual subjects. Change any of them.
                </p>
              </div>
              <div>
                <span className={c("lbl")}>Stream</span>
                <div className={c("chips")} role="group" aria-label="Stream">
                  {options.streams.map((s) => (
                    <button key={s} type="button" aria-pressed={form.stream === s} onClick={() => handleStreamSelect(s)}>
                      {s}
                    </button>
                  ))}
                </div>
              </div>
              <div>
                {form.al.map(([sub, grade], i) => (
                  <div key={i} className={c("sub")}>
                    <div className={c("field")}>
                      <label htmlFor={`al${i}`}>A/L subject {i + 1}</label>
                      <select
                        className={c("input")}
                        id={`al${i}`}
                        value={sub}
                        onChange={(e) => setAl(i, e.target.value, grade)}
                      >
                        <Opts items={options.al_subjects} />
                      </select>
                    </div>
                    <Grades
                      name={`Subject ${i + 1}`}
                      options={options.al_grades}
                      value={grade}
                      onPick={(g) => setAl(i, sub, g)}
                    />
                  </div>
                ))}
              </div>
            </>
          )}

          {step === 1 && (
            <>
              <div>
                <h2 tabIndex={-1}>Your scores</h2>
                <p className={c("muted")}>
                  The Z-score sets your chances. Leave it empty if results aren’t out yet.
                </p>
              </div>
              <div className={c("two")}>
                <div className={c("field")}>
                  <label htmlFor="cgt">Common General Test mark</label>
                  <input
                    className={c("input num")}
                    id="cgt"
                    type="number"
                    min={0}
                    max={100}
                    value={form.cgt}
                    onChange={(e) => onChangeForm({ ...form, cgt: e.target.value })}
                  />
                  <p className={c("hint")}>Required, out of 100.</p>
                </div>
                <div className={c("field")}>
                  <label htmlFor="z">Z-score</label>
                  <input
                    className={c("input num")}
                    id="z"
                    type="number"
                    step="0.0001"
                    placeholder="e.g. 1.5623"
                    value={form.z_score}
                    onChange={(e) => onChangeForm({ ...form, z_score: e.target.value })}
                  />
                  <p className={c("hint")}>Optional.</p>
                </div>
              </div>
              <div
                className={c("z", !hasZ && "no")}
                style={{ ["--at" as string]: `${(Math.max(0, Math.min(3, hasZ ? zVal : 0)) / 3) * 100}%` }}
              >
                <div className={c("zpic")} aria-hidden="true">
                  <img
                    key={mood}
                    src={`/art/moods/${mood}.webp`}
                    alt=""
                    className={c((mood === "joy" || mood === "wow") && "hop")}
                  />
                </div>
                <div className={c("ztx")}>
                  <b className={c("num")}>{hasZ ? zVal.toFixed(4) : "—"}</b>
                  <p className={c("sm zh")}>{zHint(zVal)}</p>
                  <div aria-hidden="true">
                    <div className={c("zs")}>
                      <i />
                    </div>
                    <div className={c("zn")}>
                      <span>0</span>
                      <span>1</span>
                      <span>2</span>
                      <span>3</span>
                    </div>
                  </div>
                </div>
              </div>
              <div>
                <span className={c("lbl")}>O/L grades</span>
                <div className={c("three")}>
                  {options.ol_subjects.map((s) => (
                    <div key={s}>
                      <p>{s}</p>
                      <Grades
                        name={s}
                        options={options.ol_grades}
                        value={form.ol[s]}
                        onPick={(g) => onChangeForm({ ...form, ol: { ...form.ol, [s]: g } })}
                      />
                    </div>
                  ))}
                </div>
              </div>
            </>
          )}

          {step === 2 && (
            <>
              <div>
                <h2 tabIndex={-1}>Where you live</h2>
                <p className={c("muted")}>Your admission district sets the cut-offs. Your home sets travel time.</p>
              </div>
              <div className={c("field")}>
                <label htmlFor="adm">Admission district</label>
                <select
                  className={c("input")}
                  id="adm"
                  value={form.admission_district}
                  onChange={(e) => onChangeForm({ ...form, admission_district: e.target.value })}
                >
                  <Opts items={options.districts} />
                </select>
              </div>
              <div className={c("two")}>
                <div className={c("field")}>
                  <label htmlFor="hd">Home district</label>
                  <select
                    className={c("input")}
                    id="hd"
                    value={form.home_district}
                    onChange={(e) =>
                      onChangeForm({
                        ...form,
                        home_district: e.target.value,
                        home_town: options.towns[e.target.value]?.[0] ?? "",
                      })
                    }
                  >
                    <Opts items={options.districts} />
                  </select>
                </div>
                <div className={c("field")}>
                  <label htmlFor="town">Home town</label>
                  <select
                    className={c("input")}
                    id="town"
                    value={townList.includes(form.home_town) ? form.home_town : ""}
                    onChange={(e) => onChangeForm({ ...form, home_town: e.target.value })}
                  >
                    {!townList.includes(form.home_town) && (
                      <option value="" disabled>
                        Choose your home town
                      </option>
                    )}
                    <Opts items={townList} />
                  </select>
                </div>
              </div>
            </>
          )}

          {step === 3 && (
            <>
              <div>
                <h2 tabIndex={-1}>What you’d like to study</h2>
                <p className={c("muted")}>In your own words. It shapes the ranked order, not your eligibility.</p>
              </div>
              <div className={c("field")}>
                <label htmlFor="pref">Interests</label>
                <textarea
                  className={c("input")}
                  id="pref"
                  maxLength={2000}
                  placeholder="e.g. engineering, design, working with people"
                  value={form.preferences}
                  onChange={(e) => onChangeForm({ ...form, preferences: e.target.value })}
                />
              </div>
              <div className={c("chips")}>
                {INTEREST_CHIPS.map((tag) => (
                  <button key={tag} type="button" onClick={() => handleAddInterestTag(tag)}>
                    + {tag}
                  </button>
                ))}
              </div>
              {(options.llm_available || options.preference_ai_available) && (
                <div className={c("sw")}>
                  <button
                    type="button"
                    role="switch"
                    aria-checked={form.use_llm}
                    aria-label="Read my interests with AI"
                    onClick={() => onChangeForm({ ...form, use_llm: !form.use_llm })}
                  />
                  <div>
                    <b>Read my interests with AI</b>
                    <p className={c("hint")}>
                      Understands phrases like “something with animals”. Takes 20 to 40 seconds.
                    </p>
                  </div>
                </div>
              )}
            </>
          )}

          <p className={c("err")} role="alert">
            {error}
          </p>
          <div className={c("act")}>
            <button type="button" className={c("btn line")} disabled={step === 0} onClick={() => goTo(step - 1)}>
              Back
            </button>
            <button type="submit" className={c("btn")}>
              {step < FORM_STEPS.length - 1 ? "Continue" : "Find my courses"} <i aria-hidden="true">→</i>
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
