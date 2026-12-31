import { useLayoutEffect, useRef, useState, type FocusEvent, type FormEvent, type MouseEvent, type ReactNode } from "react";
import { AnimalAvatar, AVATARS, type AvatarId } from "../AnimalAvatar.tsx";
import { cx } from "../../styles/tiles/cx.ts";
import page from "../../styles/tiles/admin.module.css";

/** Class names of the admin design (ui-mockup/tiles/admin.*). */
export const c = cx(page);

export const FEATURE_NAMES: Record<string, string> = {
  chat: "Course chat",
  ai_recommendations: "AI recommendations",
  research: "Career research",
};
export const FEATURES = Object.entries(FEATURE_NAMES);

export const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

export function fmtDate(iso?: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso.slice(0, 10);
  return d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
}

export function fmtDateTime(iso?: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}

/** Small amounts keep more digits, so a cheap call doesn't look free. */
export function usd(v?: number | null): string {
  const n = Number(v || 0);
  return `$${n.toFixed(n > 0 && n < 0.01 ? 4 : 2)}`;
}

/** A coloured dot and a word: blue = fine, mustard = look, red = problem, hollow = off. */
export const Status = ({ tone = "", children }: { tone?: "" | "warn" | "bad" | "off"; children: ReactNode }) => (
  <span className={c("st", tone)}>{children}</span>
);

export const Loading = ({ children = "Loading…" }: { children?: ReactNode }) => (
  <p className={c("load")}>
    <span className={c("spin")} aria-hidden="true" /> {children}
  </p>
);

export function Empty({ children, whale = false }: { children: ReactNode; whale?: boolean }) {
  return (
    <div className={c("empty")}>
      {whale && <img src="/art/moods/wait.webp" alt="" />}
      {children}
    </div>
  );
}

export function Tabs<T extends string>({ items, value, onChange, label }: {
  items: readonly (readonly [T, string])[];
  value: T;
  onChange: (next: T) => void;
  label: string;
}) {
  return (
    <div className={c("tabs")} role="group" aria-label={label}>
      {items.map(([id, text]) => (
        <button key={id} type="button" aria-pressed={id === value} onClick={() => onChange(id)}>
          {text}
        </button>
      ))}
    </div>
  );
}

/** `heads`: text and an optional class ("r" = numbers on the right, "hp" = hidden on phones). */
export function Table({ heads, children }: { heads: [string, string?][]; children: ReactNode }) {
  return (
    <div className={c("tw")}>
      <table>
        <thead>
          <tr>
            {heads.map(([text, cls]) => (
              <th key={text} className={cls && c(cls)}>
                {text}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  );
}

/** Bars that compare a few amounts. */
export function Bars({ rows }: { rows: { name: string; value: number; text: string; title?: string }[] }) {
  const max = Math.max(...rows.map((r) => r.value), 0) || 1;
  return (
    <div className={c("hb")}>
      {rows.map((r) => (
        <div key={r.name} title={r.title}>
          <span className={c("wrapx")}>{r.name}</span>
          <span className={c("bar1")}>
            <i style={{ width: `${(r.value / max) * 100}%` }} />
          </span>
          <b>{r.text}</b>
        </div>
      ))}
    </div>
  );
}

/** One bar for each day; the amount shows on hover and on keyboard focus. */
export function DayChart({ days }: { days: { day: string; usd: number }[] }) {
  const [tip, setTip] = useState<{ text: string; x: number; y: number } | null>(null);
  const max = Math.max(...days.map((d) => d.usd), 0) || 1;
  const name = (day: string) =>
    new Date(`${day}T00:00:00`).toLocaleDateString("en-GB", { day: "numeric", month: "short" });
  const show = (text: string) => (e: MouseEvent<HTMLElement> | FocusEvent<HTMLElement>) => {
    const bar = e.currentTarget.firstElementChild?.getBoundingClientRect();
    if (bar) setTip({ text, x: Math.min(innerWidth - 70, Math.max(70, bar.left + bar.width / 2)), y: bar.top });
  };
  return (
    <div className={c("chart")} onMouseLeave={() => setTip(null)}>
      <div className={c("plot")}>
        {[1, 0.5].map((f) => (
          <div key={f} className={c("gl")} style={{ bottom: `${f * 100}%` }}>
            <span>{usd(max * f)}</span>
          </div>
        ))}
        {days.map((d) => {
          const text = `${name(d.day)}: ${usd(d.usd)}`;
          return (
            <div
              key={d.day}
              className={c("c")}
              role="img"
              aria-label={text}
              tabIndex={days.length > 31 ? -1 : 0}
              onMouseEnter={show(text)}
              onFocus={show(text)}
              onBlur={() => setTip(null)}
            >
              <i style={{ height: `${(d.usd / max) * 100}%` }} />
            </div>
          );
        })}
      </div>
      {days.length > 0 && (
        <div className={c("xl")}>
          <span>{name(days[0].day)}</span>
          <span>{name(days[days.length - 1].day)}</span>
        </div>
      )}
      {tip && (
        <div className={c("tipbox")} style={{ left: tip.x, top: tip.y }}>
          {tip.text}
        </div>
      )}
    </div>
  );
}

interface Person {
  id: string;
  name?: string | null;
  email?: string | null;
  avatar?: string | null;
  avatar_url?: string | null;
}

/** The animal the student picked, else (only where `photo`) their account picture, else an animal of our choice. */
export function Face({ person, size, photo = false }: { person: Person; size: number; photo?: boolean }) {
  const picked = AVATARS.find((a) => a.id === person.avatar)?.id;
  if (!picked && photo && person.avatar_url) {
    return <img className={c("photo")} src={person.avatar_url} alt="" width={size} height={size} referrerPolicy="no-referrer" />;
  }
  const sum = [...person.id].reduce((total, ch) => total + ch.charCodeAt(0), 0);
  const id: AvatarId = picked ?? AVATARS[sum % AVATARS.length].id;
  return (
    <span aria-hidden="true">
      <AnimalAvatar id={id} size={size} />
    </span>
  );
}

/** Face, name and email; the name is a button, so the row also opens from the keyboard. */
export function Who({ person, onOpen }: { person: Person; onOpen: () => void }) {
  return (
    <div className={c("pp")}>
      <Face person={person} size={38} />
      <span>
        <button type="button" className={c("rowbtn")} onClick={(e) => { e.stopPropagation(); onOpen(); }}>
          {person.name || person.email || person.id}
        </button>
        {person.name && person.email && <small>{person.email}</small>}
      </span>
    </div>
  );
}

/** The one dialog of the panel. Escape and a click outside close it, except while `busy`. */
export function Dialog({ title, text, busy = false, error, ok = "Confirm", busyText = "Saving…", onClose, onSubmit, children }: {
  title: string;
  text?: ReactNode;
  busy?: boolean;
  error?: string;
  ok?: string;
  busyText?: string;
  onClose: () => void;
  onSubmit: (e: FormEvent) => void;
  children?: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useLayoutEffect(() => {
    const dialog = ref.current;
    dialog?.showModal();
    dialog?.querySelector<HTMLElement>("input,select,textarea,[type=submit]")?.focus();
    return () => dialog?.close();                          // gives the focus back to the button that opened it
  }, []);
  const outside = (e: MouseEvent) => {
    const box = ref.current?.getBoundingClientRect();
    return Boolean(box) && e.target === ref.current &&
      (e.clientX < box!.left || e.clientX > box!.right || e.clientY < box!.top || e.clientY > box!.bottom);
  };
  return (
    <dialog
      ref={ref}
      aria-labelledby="adm-dlg-title"
      onCancel={(e) => { e.preventDefault(); if (!busy) onClose(); }}
      onClose={() => { if (!ref.current?.open) onClose(); }}
      onMouseDown={(e) => { if (!busy && outside(e)) onClose(); }}
    >
      <h2 id="adm-dlg-title">{title}</h2>
      {text && <div className={c("muted wrapx")}>{text}</div>}
      <form onSubmit={(e) => { e.preventDefault(); if (!busy) onSubmit(e); }}>
        {children}
        {error && <p className={c("er")} role="alert">{error}</p>}
        <div className={c("ft")}>
          <button type="button" className={c("btn line small")} disabled={busy} onClick={onClose}>Cancel</button>
          <button type="submit" className={c("btn small")} disabled={busy}>{busy ? busyText : ok}</button>
        </div>
      </form>
    </dialog>
  );
}

/** A labelled field in a dialog. `size`: "h" = half a row, "t" = a third. */
export const Field = ({ id, label, size = "", children }: {
  id: string;
  label: string;
  size?: "" | "h" | "t";
  children: ReactNode;
}) => (
  <div className={c("field", size)}>
    <label htmlFor={id}>{label}</label>
    {children}
  </div>
);

export const Check = ({ checked, onChange, children, className = "" }: {
  checked: boolean;
  onChange: (on: boolean) => void;
  children: ReactNode;
  className?: string;
}) => (
  <label className={c("chk", className)}>
    <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} />
    {children}
  </label>
);

export const REASON_SHORT = "Please enter a reason (at least 3 letters).";

/** Every change asks for a reason; the server refuses one under 3 letters too. */
export const Reason = ({ value, onChange }: { value: string; onChange: (v: string) => void }) => (
  <Field id="adm-reason" label="Reason (kept in the activity log)">
    <input
      id="adm-reason"
      className={c("input")}
      required
      minLength={3}
      autoComplete="off"
      placeholder="At least 3 letters"
      value={value}
      onChange={(e) => onChange(e.target.value)}
    />
  </Field>
);

const ACTIONS: Record<string, string> = {
  "user.role": "Admin role changed",
  "user.suspend": "Suspended",
  "user.reactivate": "Reactivated",
  "user.sign_out": "Signed out everywhere",
  "user.usage_reset": "Use reset",
  "user.quota_grant": "Extra use given",
  "user.quota_revoke": "Extra use taken back",
  "user.notify": "Notification sent",
  "user.subscription_grant": "Plan given",
  "user.subscription_extend": "Plan extended",
  "user.subscription_cancel": "Plan cancelled",
  "plan.create": "Plan made",
  "plan.update": "Plan changed",
  "site.maintenance": "Maintenance mode changed",
  "site.signups": "New sign-ups changed",
  "site.languages": "Languages changed",
  "site.feature.chat": "Course chat switched",
  "site.feature.ai_recommendations": "AI recommendations switched",
  "site.feature.research": "Career research switched",
  "site.announcement": "Announcement shown",
  "site.announcement_update": "Announcement changed",
  "cost.budget": "Budget changed",
  "cost.alert": "Budget alert",
  "cost.auto_pause": "Paused by the budget",
  "deploy.check": "Checked for changes",
  "deploy.request": "Deploy started",
  "edition.switch": "Edition switched",
  "book.upload": "Handbook uploaded",
  "finding.tick": "AI reader item decided",
  "rule.decide": "AI rule decided",
  "category.confirm": "Interest marks confirmed",
  "run.start": "Handbook update started",
  "run.continue": "Handbook update continued",
  "run.go_live": "Handbook put live",
};

/** An activity-log action in words; the exact name shows on hover. */
export const Action = ({ name }: { name: string }) => <b title={name}>{ACTIONS[name] ?? name}</b>;
