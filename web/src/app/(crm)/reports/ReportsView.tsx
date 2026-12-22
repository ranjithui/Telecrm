"use client";

import { useState } from "react";
import { useApp } from "@/components/Shell";
import { Card, Empty, ErrorText, Input, Label, PageHead, cx, td, th } from "@/components/ui";
import { qs } from "@/lib/api";
import { fmtINRShort, todayIST } from "@/lib/format";
import { useLoad } from "@/lib/useLoad";
import { daysAgoIST } from "../overview/OverviewView";

type Preview = {
  sources: { source: string; leads: number; connected: number; qualified: number; visits: number; bookings: number; revenue: number; lead_to_visit_pct: number | null; lead_to_booking_pct: number | null; avg_first_response_min: number | null }[];
  speed: { bucket: string; leads: number; visits: number; bookings: number; booking_pct: number | null }[];
};

const REPORTS: { kind: string; title: string; about: string; period: "day" | "week" | "range" }[] = [
  { kind: "daily", title: "Daily telecaller report", about: "Each person’s calls, discipline and results for one day, with activity flags.", period: "day" },
  { kind: "weekly", title: "Weekly team report", about: "The week’s scorecard plus a sheet of dials, connects and visits for each day.", period: "week" },
  { kind: "monthly", title: "Monthly sales report", about: "Bookings with deal values and credit, every site visit, and a summary per sales executive.", period: "range" },
  { kind: "source", title: "Lead source report", about: "Leads, visits, bookings and revenue per source, and how call speed relates to bookings.", period: "range" },
  { kind: "lost", title: "Lost-lead report", about: "Every lead marked Lost with its reason, stage and owner, and a reasons summary.", period: "range" },
];

function monthStart(): string {
  return todayIST().slice(0, 8) + "01";
}

export default function ReportsView() {
  const { can } = useApp();
  const allowed = can("manager", "team_leader");
  const [from, setFrom] = useState(monthStart());
  const [to, setTo] = useState(todayIST());
  const [day, setDay] = useState(todayIST());
  const [weekEnd, setWeekEnd] = useState(todayIST());
  const { data, error } = useLoad<Preview>(allowed ? `/reports/preview${qs({ day_from: from, day_to: to })}` : null);
  if (!allowed) return <ErrorText>Reports are for managers and team leaders.</ErrorText>;

  const link = (kind: string, period: string) => {
    const params = period === "day" ? { day_to: day } : period === "week" ? { day_from: shift(weekEnd, -6), day_to: weekEnd } : { day_from: from, day_to: to };
    return `/api/reports/${kind}.xlsx${qs(params)}`;
  };
  const maxBooking = Math.max(1, ...(data?.speed.map((s) => s.booking_pct ?? 0) ?? [1]));

  return (
    <>
      <PageHead title="Reports" sub="Excel downloads for daily reviews, weekly meetings and month-end. Every download is recorded in the audit log." />

      <Card className="mb-4">
        <div className="mb-3 flex flex-wrap items-end gap-4">
          <label>
            <Label>Day</Label>
            <Input type="date" value={day} max={todayIST()} onChange={(e) => setDay(e.target.value)} className="w-40" />
          </label>
          <label>
            <Label hint="(7 days ending)">Week</Label>
            <Input type="date" value={weekEnd} max={todayIST()} onChange={(e) => setWeekEnd(e.target.value)} className="w-40" />
          </label>
          <label>
            <Label>From</Label>
            <Input type="date" value={from} max={todayIST()} onChange={(e) => setFrom(e.target.value)} className="w-40" />
          </label>
          <label>
            <Label>To</Label>
            <Input type="date" value={to} max={todayIST()} onChange={(e) => setTo(e.target.value)} className="w-40" />
          </label>
          <button className="pb-2 text-sm text-brand" onClick={() => (setFrom(daysAgoIST(29)), setTo(todayIST()))}>
            Last 30 days
          </button>
        </div>
        <div className="flex flex-col divide-y divide-slate-100">
          {REPORTS.map((r) => (
            <div key={r.kind} className="flex flex-wrap items-center justify-between gap-3 py-3">
              <div>
                <div className="font-semibold">{r.title}</div>
                <div className="text-sm text-muted">{r.about}</div>
              </div>
              <div className="flex items-center gap-3">
                <span className="text-xs text-muted">
                  {r.period === "day" ? day : r.period === "week" ? `${shift(weekEnd, -6)} to ${weekEnd}` : `${from} to ${to}`}
                </span>
                <a
                  href={link(r.kind, r.period)}
                  className="inline-flex h-9 items-center rounded-lg bg-brand px-3.5 text-sm font-semibold text-white hover:bg-brand-dark"
                >
                  Download Excel
                </a>
              </div>
            </div>
          ))}
        </div>
        <p className="mt-2 text-xs text-muted">Scheduled report emails need an email service set up first; for now, download them here.</p>
      </Card>

      <ErrorText>{error}</ErrorText>
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-[1fr_420px]">
        <Card title={`Lead sources · ${from} to ${to}`}>
          <div className="overflow-x-auto">
            <table className="w-full border-collapse">
              <thead>
                <tr>
                  <th className={th}>Source</th>
                  <th className={th}>Leads</th>
                  <th className={th}>Qualified</th>
                  <th className={th}>Visits</th>
                  <th className={th}>Bookings</th>
                  <th className={th}>Revenue</th>
                  <th className={th}>Lead to booking</th>
                  <th className={th}>First call</th>
                </tr>
              </thead>
              <tbody>
                {data?.sources.map((s) => (
                  <tr key={s.source}>
                    <td className={cx(td, "font-semibold")}>{s.source}</td>
                    <td className={td}>{s.leads}</td>
                    <td className={td}>{s.qualified}</td>
                    <td className={td}>{s.visits}</td>
                    <td className={td}>{s.bookings}</td>
                    <td className={td}>{s.revenue ? fmtINRShort(s.revenue) : "—"}</td>
                    <td className={td}>{s.lead_to_booking_pct == null ? "—" : `${s.lead_to_booking_pct}%`}</td>
                    <td className={td}>{s.avg_first_response_min == null ? "—" : `${s.avg_first_response_min} min`}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {data && data.sources.length === 0 && <Empty>No leads created in these dates.</Empty>}
        </Card>

        <Card title="Speed to call vs booking rate">
          <p className="mb-3 text-sm text-muted">Leads created in these dates, grouped by how fast (in working time) the first call was made.</p>
          <div className="flex flex-col gap-2.5">
            {data?.speed.map((s) => (
              <div key={s.bucket}>
                <div className="flex justify-between text-sm">
                  <span className="font-medium">{s.bucket}</span>
                  <span className="text-muted">
                    {s.bookings} of {s.leads} booked{s.booking_pct != null && <b className="ml-1.5 text-ink">{s.booking_pct}%</b>}
                  </span>
                </div>
                <div className="mt-1 h-2 rounded bg-slate-100">
                  <div className="h-2 rounded bg-emerald-500" style={{ width: `${((s.booking_pct ?? 0) / maxBooking) * 100}%` }} />
                </div>
              </div>
            ))}
          </div>
        </Card>
      </div>
    </>
  );
}

function shift(day: string, n: number): string {
  const d = new Date(day + "T00:00:00Z");
  d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
}
