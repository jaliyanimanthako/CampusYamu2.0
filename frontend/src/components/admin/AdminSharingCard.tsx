import { useCallback, useEffect, useState } from "react";
import type { SupabaseClient } from "@supabase/supabase-js";
import { adminApi, buildQuery, type AdminSharedAccounts } from "../../api/adminClient";

interface AdminSharingCardProps {
  sb: SupabaseClient | null;
  onSelectUser: (id: string) => void;
  onAuthFailure: (message: string) => void;
}

function fmtDate(iso?: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  return Number.isNaN(d.getTime())
    ? iso.slice(0, 10)
    : d.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
}

/** Account sharing, stage 1: accounts that searched with several different students' results. Nothing is blocked;
 *  this only shows who to look at. "Students" (cores) counts different stream / subjects / district: one student
 *  can't change those, so above 1 is the strong sign. "Results" counts any change (grades, Z-score). */
export function AdminSharingCard({ sb, onSelectUser, onAuthFailure }: AdminSharingCardProps) {
  const [minProfiles, setMinProfiles] = useState(3);
  const [days, setDays] = useState(90);
  const [data, setData] = useState<AdminSharedAccounts | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const qs = buildQuery({ min_profiles: minProfiles, days });
      setData(await adminApi<AdminSharedAccounts>(`/users/sharing${qs}`, sb, undefined, onAuthFailure));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load shared accounts.");
    } finally {
      setLoading(false);
    }
  }, [minProfiles, days, sb, onAuthFailure]);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <section className="card" style={{ marginTop: 18 }}>
      <div className="adm-row-between">
        <div>
          <span className="label">Account sharing (measuring only)</span>
          <h2>Accounts searching for several students {data ? `(${data.accounts.length})` : ""}</h2>
        </div>
        <button type="button" className="btn outline sm" onClick={() => void load()}>
          Refresh
        </button>
      </div>
      <p className="muted" style={{ marginTop: 6 }}>
        Nobody is blocked. <b>Students</b> counts different stream, A/L subjects or district: one student can&apos;t
        change those, so more than 1 is the strong sign. <b>Results</b> also counts grade or Z-score changes, which
        one student trying &quot;what if&quot; can make too.
      </p>
      <div className="adm-filters" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(160px, 220px))" }}>
        <select className="select" value={minProfiles} onChange={(e) => setMinProfiles(Number(e.target.value))}>
          {[2, 3, 5, 10].map((n) => (
            <option key={n} value={n}>
              {n}+ different results
            </option>
          ))}
        </select>
        <select className="select" value={days} onChange={(e) => setDays(Number(e.target.value))}>
          {[7, 30, 90, 365].map((n) => (
            <option key={n} value={n}>
              Last {n} days
            </option>
          ))}
        </select>
      </div>
      {error ? (
        <p className="warn-text" style={{ marginTop: 14 }}>{error}</p>
      ) : loading && !data ? (
        <div className="empty">Loading…</div>
      ) : !data || data.accounts.length === 0 ? (
        <div className="empty">No account searched with that many different results.</div>
      ) : (
        <div className="tbl-wrap">
          <table className="tbl adm-click-rows">
            <thead>
              <tr>
                <th>User</th>
                <th>Students</th>
                <th>Results</th>
                <th>Searches</th>
                <th>First seen</th>
                <th>Last seen</th>
              </tr>
            </thead>
            <tbody>
              {data.accounts.map((a) => (
                <tr key={a.user.id} onClick={() => onSelectUser(a.user.id)}>
                  <td>
                    <div className="adm-user-cell">
                      <strong>{a.user.name || a.user.email || a.user.id}</strong>
                      {a.user.name && a.user.email && <span className="muted">{a.user.email}</span>}
                    </div>
                  </td>
                  <td>
                    <span className={`chip ${a.cores > 1 ? "no" : "plain"}`}>{a.cores}</span>
                  </td>
                  <td>{a.profiles}</td>
                  <td>{a.searches}</td>
                  <td>{fmtDate(a.first_seen)}</td>
                  <td>{fmtDate(a.last_seen)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
