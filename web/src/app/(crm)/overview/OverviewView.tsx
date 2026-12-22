"use client";

import Link from "next/link";
import { useState } from "react";
import { useApp } from "@/components/Shell";
import { Card, Chip, Empty, ErrorText, Input, Label, PageHead, Select, cx, td, th } from "@/components/ui";
import { qs } from "@/lib/api";
import { fmtDateTime, fmtINRShort, scoreLabel, stageColor, stageName, todayIST } from "@/lib/format";
import { useLoad } from "@/lib/useLoad";

type LeadLink = { lead_id: string; name: string; stage: string; owner: string | null; score: number } & Record<string, unknown>;
type Overview = {
  today: { new_leads: number; called_within_5_pct: number | null; dialed: number; connected: number; site_visits: number };
  month: { bookings: number; revenue: number };
  funnel: { step: string; count: number; pct_of_previous: number | null }[];
  attention: {
    uncalled: LeadLink[];
    uncalled_count: number;
    overdue: LeadLink[];
    overdue_count: number;
    hot_idle: LeadLink[];
    hot_idle_count: number;
    stale: LeadLink[];
    stale_count: number;
    idle_telecallers: { user_id: string; name: string; last_call: string | null }[];
  };
  leaderboard: { user_id: string; name: string; dials: number; connected: number; visits_booked: number; weekly_score: number }[];
  sources: { source: string; leads: number; qualified: number; visits: number; bookings: number }[];
};

export function daysAgoIST(n: number): string {
  const d = new Date(Date.now() + 5.5 * 3600_000 - n * 86400_000);
  return d.toISOString().slice(0, 10);
}

export function Filters({
  from,
  to,
  setFrom,
  setTo,
  extra,
}: {
  from: string;
  to: string;
  setFrom: (v: string) => void;
  setTo: (v: string) => void;
  extra?: React.ReactNode;
}) {
  return (
    <div className="mb-5 flex flex-wrap items-end gap-3">
      <label>
        <Label>From</Label>
        <Input type="date" value={from} max={todayIST()} onChange={(e) => setFrom(e.target.value)} className="w-40" />
      </label>
      <label>
        <Label>To</Label>
        <Input type="date" value={to} max={todayIST()} onChange={(e) => setTo(e.target.value)} className="w-40" />
      </label>
      {extra}
    </div>
  );
}

export default function OverviewView() {
  const { meta, can } = useApp();
  const [from, setFrom] = useState(daysAgoIST(29));
  const [to, setTo] = useState(todayIST());
  const [project, setProject] = useState("");
  const [source, setSource] = useState("");
  const [leader, setLeader] = useState("");
  const [person, setPerson] = useState("");
  const { data, error } = useLoad<Overview>(
    can("manager", "team_leader")
      ? `/dashboard/overview${qs({ day_from: from, day_to: to, project_id: project, source, team_leader_id: leader, user_id: person })}`
      : null,
  );
  if (!can("manager", "team_leader")) return <ErrorText>The Overview is for managers and team leaders.</ErrorText>;

  const leaders = meta.users.filter((u) => u.active && u.roles.includes("team_leader"));
  const callers = meta.users.filter((u) => u.active && u.roles.includes("telecaller"));
  const sources = data?.sources.map((s) => s.source) ?? [];
  const t = data?.today;
  const rate = t && t.dialed ? Math.round((100 * t.connected) / t.dialed) : null;

  return (
    <>
      <PageHead title="Overview" sub="Today’s numbers, what needs attention now, and how leads move to bookings." />
      <Filters
        from={from}
        to={to}
        setFrom={setFrom}
        setTo={setTo}
        extra={
          <>
            <label>
              <Label>Project</Label>
              <Select value={project} onChange={(e) => setProject(e.target.value)} className="w-44">
                <option value="">All projects</option>
                {meta.projects.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </Select>
            </label>
            <label>
              <Label>Source</Label>
              <Select value={source} onChange={(e) => setSource(e.target.value)} className="w-40">
                <option value="">All sources</option>
                {[...new Set([source, ...sources].filter(Boolean))].map((s) => (
                  <option key={s}>{s}</option>
                ))}
              </Select>
            </label>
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
              <Label>Telecaller</Label>
              <Select value={person} onChange={(e) => setPerson(e.target.value)} className="w-40">
                <option value="">Everyone</option>
                {callers.map((u) => (
                  <option key={u.id} value={u.id}>
                    {u.name}
                  </option>
                ))}
              </Select>
            </label>
          </>
        }
      />
      <ErrorText>{error}</ErrorText>

      <div className="mb-1 text-xs font-semibold tracking-wide text-muted uppercase">Today</div>
      <div className="mb-5 grid grid-cols-2 gap-3 lg:grid-cols-5">
        <Tile label="New leads" value={t?.new_leads} href="/leads" />
        <Tile label="Called within 5 min" value={t ? (t.called_within_5_pct == null ? "—" : `${t.called_within_5_pct}%`) : undefined} warn={t != null && t.called_within_5_pct != null && t.called_within_5_pct < 80} />
        <Tile label="Connected of dialled" value={t ? `${t.connected} / ${t.dialed}` : undefined} sub={rate != null ? `${rate}% connect rate` : undefined} href="/calls" />
        <Tile label="Site visits today" value={t?.site_visits} href="/follow-ups" />
        <Tile label="Bookings this month" value={data?.month.bookings} sub={data ? `${fmtINRShort(data.month.revenue)} revenue` : undefined} href="/pipeline" />
      </div>

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-[1fr_380px]">
        <div className="flex min-w-0 flex-col gap-4">
          <Card title="Needs attention">
            {data && <Attention a={data.attention} />}
          </Card>
          <Card title="Lead source performance">
            <table className="w-full border-collapse">
              <thead>
                <tr>
                  <th className={th}>Source</th>
                  <th className={th}>Leads</th>
                  <th className={th}>Qualified</th>
                  <th className={th}>Site visits</th>
                  <th className={th}>Bookings</th>
                  <th className={th}>Lead to visit</th>
                </tr>
              </thead>
              <tbody>
                {data?.sources.map((s) => (
                  <tr key={s.source}>
                    <td className={cx(td, "font-semibold")}>
                      <Link href={`/leads${qs({ source: s.source === "Unknown" ? "" : s.source })}`} className="hover:text-brand">
                        {s.source}
                      </Link>
                    </td>
                    <td className={td}>{s.leads}</td>
                    <td className={td}>{s.qualified}</td>
                    <td className={td}>{s.visits}</td>
                    <td className={td}>{s.bookings}</td>
                    <td className={td}>{s.leads ? Math.round((100 * s.visits) / s.leads) : 0}%</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {data && data.sources.length === 0 && <Empty>No leads in this period.</Empty>}
          </Card>
        </div>

        <div className="flex flex-col gap-4">
          <Card title="Conversion funnel">
            <div className="flex flex-col gap-2">
              {data?.funnel.map((f) => {
                const top = data.funnel[0].count || 1;
                return (
                  <div key={f.step}>
                    <div className="flex justify-between text-sm">
                      <span className="font-medium">{f.step}</span>
                      <span>
                        <b>{f.count}</b>
                        {f.pct_of_previous != null && <span className="ml-2 text-xs text-muted">{f.pct_of_previous}% of previous</span>}
                      </span>
                    </div>
                    <div className="mt-1 h-2 rounded bg-slate-100">
                      <div className="h-2 rounded bg-brand" style={{ width: `${Math.max(2, (100 * f.count) / top)}%` }} />
                    </div>
                  </div>
                );
              })}
            </div>
            <p className="mt-3 text-xs text-muted">Leads created in the chosen dates, and how far each has got.</p>
          </Card>
          <Card title="Telecaller leaderboard">
            <table className="w-full border-collapse">
              <thead>
                <tr>
                  <th className={th}>#</th>
                  <th className={th}>Name</th>
                  <th className={th} title="Dials / connected in the chosen dates">Calls</th>
                  <th className={th}>Visits</th>
                  <th className={th} title="Last 7 days: 30% activity, 30% discipline, 40% results">Week score</th>
                </tr>
              </thead>
              <tbody>
                {data?.leaderboard.map((r, i) => (
                  <tr key={r.user_id}>
                    <td className={cx(td, "text-muted")}>{i + 1}</td>
                    <td className={cx(td, "font-semibold")}>
                      <Link href={`/team${qs({ user_id: r.user_id })}`} className="hover:text-brand">
                        {r.name}
                      </Link>
                    </td>
                    <td className={td}>
                      {r.dials} / {r.connected}
                    </td>
                    <td className={td}>{r.visits_booked}</td>
                    <td className={td}>
                      <b>{r.weekly_score}</b>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {data && data.leaderboard.length === 0 && <Empty>No telecallers yet.</Empty>}
          </Card>
        </div>
      </div>
    </>
  );
}

function Tile({ label, value, sub, href, warn }: { label: string; value: string | number | undefined; sub?: string; href?: string; warn?: boolean }) {
  const body = (
    <div className={cx("rounded-xl border border-line bg-white px-4 py-3", href && "hover:border-brand")}>
      <div className="text-xs font-medium text-muted">{label}</div>
      <div className={cx("mt-1 text-2xl font-bold", warn && "text-red-700")}>{value ?? "—"}</div>
      {sub && <div className="text-xs text-muted">{sub}</div>}
    </div>
  );
  return href ? <Link href={href}>{body}</Link> : body;
}

function Attention({ a }: { a: Overview["attention"] }) {
  const { meta } = useApp();
  const [open, setOpen] = useState<string>("");
  const groups: { key: string; title: string; count: number; items: LeadLink[]; detail: (l: LeadLink) => string }[] = [
    { key: "uncalled", title: "New leads not called yet", count: a.uncalled_count, items: a.uncalled, detail: (l) => `waiting ${l.waiting_min} min` },
    { key: "overdue", title: "Overdue follow-ups", count: a.overdue_count, items: a.overdue, detail: (l) => `${l.followup} · due ${fmtDateTime(String(l.due_at))}${l.assignee ? ` · ${l.assignee}` : ""}` },
    { key: "hot", title: "Hot leads with no activity for 2 days", count: a.hot_idle_count, items: a.hot_idle, detail: (l) => `last activity ${fmtDateTime(String(l.last_activity_at))}` },
    { key: "stale", title: "Stale deals", count: a.stale_count, items: a.stale, detail: (l) => `no activity since ${fmtDateTime(String(l.last_activity_at))}` },
  ];
  const nothing = groups.every((g) => g.count === 0) && a.idle_telecallers.length === 0;
  if (nothing) return <p className="text-sm text-green-700">Nothing needs attention right now.</p>;
  return (
    <div className="flex flex-col divide-y divide-slate-100">
      {groups.map((g) => (
        <div key={g.key} className="py-2">
          <button className="flex w-full items-center justify-between text-left text-sm" onClick={() => setOpen(open === g.key ? "" : g.key)} disabled={!g.count}>
            <span className={cx("font-medium", !g.count && "text-muted")}>{g.title}</span>
            <Chip className={g.count ? "bg-red-100 text-red-800" : "bg-slate-100 text-slate-500"}>{g.count}</Chip>
          </button>
          {open === g.key && (
            <ul className="mt-2 flex flex-col gap-1.5">
              {g.items.map((l, i) => (
                <li key={`${l.lead_id}-${i}`} className="flex flex-wrap items-center gap-2 text-sm">
                  <Link href={`/leads/${l.lead_id}`} className="font-semibold hover:text-brand">
                    {l.name}
                  </Link>
                  <Chip className={stageColor(l.stage, meta.stages)}>{stageName(l.stage, meta.stages)}</Chip>
                  {l.score >= 40 && <Chip className={scoreLabel(l.score).cls}>{scoreLabel(l.score).text}</Chip>}
                  <span className="text-muted">
                    {g.detail(l)}
                    {l.owner ? ` · ${l.owner}` : ""}
                  </span>
                </li>
              ))}
              {g.count > g.items.length && <li className="text-xs text-muted">and {g.count - g.items.length} more</li>}
            </ul>
          )}
        </div>
      ))}
      <div className="py-2 text-sm">
        <span className={cx("font-medium", !a.idle_telecallers.length && "text-muted")}>Idle telecallers (no call in the last hour)</span>
        {a.idle_telecallers.length > 0 ? (
          <div className="mt-1 flex flex-wrap gap-2">
            {a.idle_telecallers.map((u) => (
              <Chip key={u.user_id} className="bg-amber-100 text-amber-900">
                {u.name} · {u.last_call ? `last call ${fmtDateTime(u.last_call)}` : "no calls today"}
              </Chip>
            ))}
          </div>
        ) : (
          <span className="ml-2 text-muted">none</span>
        )}
      </div>
    </div>
  );
}
