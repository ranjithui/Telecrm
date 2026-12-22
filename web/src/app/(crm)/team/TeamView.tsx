"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Fragment, useState } from "react";
import { useApp } from "@/components/Shell";
import { Card, Chip, Empty, ErrorText, Label, PageHead, Select, cx, td, th } from "@/components/ui";
import { qs } from "@/lib/api";
import { fmtDateTime, fmtDuration, todayIST } from "@/lib/format";
import { useLoad } from "@/lib/useLoad";
import { Filters, daysAgoIST } from "../overview/OverviewView";

type Flag = { kind: string; text: string; items: Record<string, unknown>[] };
type Person = {
  user_id: string;
  name: string;
  targets: { dials: number; connected: number; visits: number };
  activity: { dials: number; connected: number; connect_pct: number; talk_s: number; avg_call_s: number; first_call: string | null; last_call: string | null; idle_gaps: number };
  discipline: { avg_first_response_min: number | null; within_5_pct: number | null; followups_due: number; followups_done: number; followups_on_time: number; overdue: number; no_next_step: number };
  results: { qualified: number; visits_booked: number; visits_done: number; bookings: number };
  score: { total: number; activity: number; discipline: number; results: number };
  flags: Flag[];
};
type Sim = { sim: string; user: string | null; dials: number; connected: number; connect_pct: number | null; prev_connect_pct: number | null; dropped: boolean };
type TeamData = { range: { days: number }; people: Person[]; sims: Sim[] };

export default function TeamView() {
  const { meta, can } = useApp();
  const params = useSearchParams();
  const [from, setFrom] = useState(daysAgoIST(6));
  const [to, setTo] = useState(todayIST());
  const [leader, setLeader] = useState("");
  const [person, setPerson] = useState(params.get("user_id") ?? "");
  const [open, setOpen] = useState<string>("");
  const { data, error } = useLoad<TeamData>(`/dashboard/team${qs({ day_from: from, day_to: to, team_leader_id: leader, user_id: person })}`);
  const leaders = meta.users.filter((u) => u.active && u.roles.includes("team_leader"));
  const callers = meta.users.filter((u) => u.active && u.roles.some((r) => r === "telecaller" || r === "sales"));
  const oneDay = from === to;

  return (
    <>
      <PageHead
        title="Team performance"
        sub="Activity, discipline and results for each person. The week score is 30% activity, 30% discipline and 40% results, so call count alone cannot top it."
      />
      <Filters
        from={from}
        to={to}
        setFrom={setFrom}
        setTo={setTo}
        extra={
          can("manager", "team_leader") && (
            <>
              {can("manager") && leaders.length > 0 && (
                <label>
                  <Label>Team</Label>
                  <Select value={leader} onChange={(e) => setLeader(e.target.value)} className="w-40">
                    <option value="">All teams</option>
                    {leaders.map((u) => (
                      <option key={u.id} value={u.id}>
                        {u.name}
                      </option>
                    ))}
                  </Select>
                </label>
              )}
              <label>
                <Label>Person</Label>
                <Select value={person} onChange={(e) => setPerson(e.target.value)} className="w-44">
                  <option value="">Everyone</option>
                  {callers.map((u) => (
                    <option key={u.id} value={u.id}>
                      {u.name}
                    </option>
                  ))}
                </Select>
              </label>
            </>
          )
        }
      />
      <ErrorText>{error}</ErrorText>

      <Card title="Scorecard" className="mb-4">
        <div className="overflow-x-auto">
          <table className="w-full min-w-[1100px] border-collapse">
            <thead>
              <tr>
                <th className={th}>Person</th>
                <th className={th}>Score</th>
                <th className={th} title="Dials / connected, against daily targets">Calls</th>
                <th className={th}>Connect</th>
                <th className={th}>Talk time</th>
                <th className={th}>Avg call</th>
                {oneDay && <th className={th}>First / last call</th>}
                <th className={th} title="Working minutes from assignment to first call">First response</th>
                <th className={th}>Called in 5 min</th>
                <th className={th} title="Done on time / due">Follow-ups</th>
                <th className={th}>Overdue</th>
                <th className={th} title="Open leads with no follow-up planned">No next step</th>
                <th className={th}>Qualified</th>
                <th className={th}>Visits booked / done</th>
                <th className={th}>Bookings</th>
                <th className={th}>Flags</th>
              </tr>
            </thead>
            <tbody>
              {data?.people.map((p) => (
                <Fragment key={p.user_id}>
                  <tr className={cx(p.flags.length > 0 && "cursor-pointer hover:bg-slate-50")} onClick={() => p.flags.length && setOpen(open === p.user_id ? "" : p.user_id)}>
                    <td className={cx(td, "font-semibold")}>{p.name}</td>
                    <td className={td}>
                      <b className="text-base">{p.score.total}</b>
                      <div className="text-[11px] text-muted">
                        A {p.score.activity} · D {p.score.discipline} · R {p.score.results}
                      </div>
                    </td>
                    <td className={td}>
                      {p.activity.dials} / {p.activity.connected}
                      <div className="text-[11px] text-muted">
                        target {p.targets.dials * (data.range.days || 1)} / {p.targets.connected * (data.range.days || 1)}
                      </div>
                    </td>
                    <td className={td}>{p.activity.connect_pct}%</td>
                    <td className={td}>{fmtDuration(p.activity.talk_s)}</td>
                    <td className={td}>{p.activity.avg_call_s ? fmtDuration(p.activity.avg_call_s) : "—"}</td>
                    {oneDay && (
                      <td className={cx(td, "whitespace-nowrap")}>
                        {p.activity.first_call ? `${fmtDateTime(p.activity.first_call)} – ${fmtDateTime(p.activity.last_call!)}` : "—"}
                      </td>
                    )}
                    <td className={td}>{p.discipline.avg_first_response_min == null ? "—" : `${p.discipline.avg_first_response_min} min`}</td>
                    <td className={cx(td, p.discipline.within_5_pct != null && p.discipline.within_5_pct < 80 && "font-semibold text-red-700")}>
                      {p.discipline.within_5_pct == null ? "—" : `${p.discipline.within_5_pct}%`}
                    </td>
                    <td className={td}>
                      {p.discipline.followups_on_time} / {p.discipline.followups_due}
                    </td>
                    <td className={cx(td, p.discipline.overdue > 0 && "font-semibold text-red-700")}>{p.discipline.overdue}</td>
                    <td className={cx(td, p.discipline.no_next_step > 0 && "text-amber-800")}>{p.discipline.no_next_step}</td>
                    <td className={td}>{p.results.qualified}</td>
                    <td className={td}>
                      {p.results.visits_booked} / {p.results.visits_done}
                    </td>
                    <td className={td}>{p.results.bookings}</td>
                    <td className={td}>
                      {p.flags.length ? <Chip className="bg-amber-100 text-amber-900">{p.flags.length} to check</Chip> : <span className="text-muted">—</span>}
                    </td>
                  </tr>
                  {open === p.user_id && (
                    <tr>
                      <td colSpan={oneDay ? 16 : 15} className="bg-amber-50/50 px-4 py-3">
                        <FlagList flags={p.flags} />
                      </td>
                    </tr>
                  )}
                </Fragment>
              ))}
            </tbody>
          </table>
        </div>
        {data && data.people.length === 0 && <Empty>No telecallers or sales executives here.</Empty>}
        <p className="mt-3 text-xs text-muted">Click a row with flags to see the calls or leads behind them. Flags are patterns worth checking, not proof of anything wrong.</p>
      </Card>

      <Card title="Connect rate per work SIM">
        <p className="mb-3 text-sm text-muted">A number that makes many calls a day can be marked as spam by caller-ID apps, so fewer customers answer. A sudden drop compared with the period before is flagged.</p>
        <table className="w-full border-collapse">
          <thead>
            <tr>
              <th className={th}>SIM</th>
              <th className={th}>Person</th>
              <th className={th}>Dials</th>
              <th className={th}>Connected</th>
              <th className={th}>Connect rate</th>
              <th className={th}>Period before</th>
            </tr>
          </thead>
          <tbody>
            {data?.sims.map((s, i) => (
              <tr key={i}>
                <td className={cx(td, "font-semibold")}>{s.sim}</td>
                <td className={td}>{s.user ?? "—"}</td>
                <td className={td}>{s.dials}</td>
                <td className={td}>{s.connected}</td>
                <td className={cx(td, s.dropped && "font-semibold text-red-700")}>
                  {s.connect_pct == null ? "—" : `${s.connect_pct}%`}
                  {s.dropped && <span className="ml-2 text-xs">dropped, check the number</span>}
                </td>
                <td className={cx(td, "text-muted")}>{s.prev_connect_pct == null ? "—" : `${s.prev_connect_pct}%`}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {data && data.sims.length === 0 && <Empty>No calls from the app in this period.</Empty>}
      </Card>
    </>
  );
}

function FlagList({ flags }: { flags: Flag[] }) {
  return (
    <div className="flex flex-col gap-3">
      {flags.map((f) => (
        <div key={f.kind}>
          <div className="text-sm font-semibold text-amber-900">{f.text}</div>
          <ul className="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-sm">
            {f.items.map((it, i) => (
              <li key={i}>
                {it.lead_id ? (
                  <Link href={`/leads/${String(it.lead_id)}`} className="font-medium hover:text-brand">
                    {String(it.name ?? "Lead")}
                  </Link>
                ) : null}
                <span className="text-muted">
                  {it.at ? ` ${fmtDateTime(String(it.at))}` : ""}
                  {it.duration_s != null ? ` · ${String(it.duration_s)} s` : ""}
                  {it.day ? ` ${String(it.day)}` : ""}
                  {it.count ? ` · ${String(it.count)} dials` : ""}
                  {it.minutes ? `${fmtDateTime(String(it.from))} → ${fmtDateTime(String(it.to))} · ${String(it.minutes)} min idle` : ""}
                </span>
              </li>
            ))}
          </ul>
        </div>
      ))}
    </div>
  );
}
