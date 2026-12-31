import { useCallback, useEffect, useState } from "react";
import type { SupabaseClient } from "@supabase/supabase-js";
import { adminApi, buildQuery, type AdminSharedAccounts } from "../../api/adminClient";
import { Empty, Loading, Status, Table, Who, c, fmtDate } from "./parts.tsx";

interface AdminSharingCardProps {
  sb: SupabaseClient | null;
  onSelectUser: (id: string) => void;
  onAuthFailure: (message: string) => void;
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
    <section className={c("box")}>
      <div className={c("bh")}>
        <h2>One account, several students</h2>
        {data && <span className={c("tag")}>{data.accounts.length}</span>}
        <button type="button" className={c("btn line small push")} onClick={() => void load()}>Refresh</button>
      </div>
      <p className={c("muted sm")} style={{ marginBottom: 16, maxWidth: "76ch" }}>
        Nobody is blocked. More than one <b>student</b> means the stream, subjects or district changed, which one
        student can&apos;t do. <b>Results</b> also counts changed grades or Z-scores: one student trying &quot;what
        if&quot; makes those too.
      </p>
      <div className={c("fil")}>
        <select className={c("input")} aria-label="Different results" value={minProfiles} onChange={(e) => setMinProfiles(Number(e.target.value))}>
          {[2, 3, 5, 10].map((n) => <option key={n} value={n}>{n} or more results</option>)}
        </select>
        <select className={c("input")} aria-label="Period" value={days} onChange={(e) => setDays(Number(e.target.value))}>
          {[7, 30, 90, 365].map((n) => <option key={n} value={n}>Last {n} days</option>)}
        </select>
      </div>
      {error ? (
        <p className={c("err")} role="alert">{error}</p>
      ) : loading && !data ? (
        <Loading />
      ) : !data || data.accounts.length === 0 ? (
        <Empty whale>No account searched with that many different results.</Empty>
      ) : (
        <Table heads={[["Account"], ["Students", "r"], ["Results", "r hp"], ["Searches", "r hp"], ["First seen", "hp"], ["Last seen"]]}>
          {data.accounts.map((a) => (
            <tr key={a.user.id} data-go="" onClick={() => onSelectUser(a.user.id)}>
              <td><Who person={a.user} onOpen={() => onSelectUser(a.user.id)} /></td>
              <td className={c("r")}>{a.cores > 1 ? <Status tone="warn">{a.cores}</Status> : a.cores}</td>
              <td className={c("r hp")}>{a.profiles}</td>
              <td className={c("r hp")}>{a.searches}</td>
              <td className={c("hp")}>{fmtDate(a.first_seen)}</td>
              <td>{fmtDate(a.last_seen)}</td>
            </tr>
          ))}
        </Table>
      )}
    </section>
  );
}
