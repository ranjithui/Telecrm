"use client";

import Link from "next/link";
import { useState } from "react";
import { useApp } from "@/components/Shell";
import { Card, Chip, Empty, ErrorText, Input, Label, PageHead, Select, Tabs, cx, td, th } from "@/components/ui";
import { qs } from "@/lib/api";
import { fmtDateTime, fmtDuration, todayIST } from "@/lib/format";
import { useLoad } from "@/lib/useLoad";

type CallRow = {
  id: string;
  lead_id: string;
  lead_name: string;
  phone: string;
  user: string;
  direction: "out" | "in" | "missed" | "rejected";
  started_at: string;
  duration_s: number;
  answered: boolean;
  on_work_sim: boolean | null;
  placed_from_app: boolean;
  sim_label: string | null;
  outcome: string | null;
};
type Person = { user_id: string; user: string; dials: number; connected: number; missed_in: number; talk_s: number };
type CallList = { items: CallRow[]; total: number; dials: number; connected: number; missed_in: number; talk_s: number; people: Person[] };

const DIR: Record<string, { label: string; cls: string }> = {
  out: { label: "Outgoing", cls: "bg-sky-100 text-sky-800" },
  in: { label: "Incoming", cls: "bg-green-100 text-green-800" },
  missed: { label: "Missed", cls: "bg-red-100 text-red-800" },
  rejected: { label: "Missed", cls: "bg-red-100 text-red-800" },
};

export default function CallsView() {
  const { meta, can } = useApp();
  const [from, setFrom] = useState(todayIST());
  const [to, setTo] = useState(todayIST());
  const [person, setPerson] = useState("");
  const [direction, setDirection] = useState("");
  const { data, error } = useLoad<CallList>(`/calls${qs({ day_from: from, day_to: to < from ? from : to, user_id: person, direction })}`);
  const outcomeName = (k: string | null) => (k ? (meta.outcomes.find((o) => o.key === k)?.name ?? k) : null);
  const people = meta.users.filter((u) => u.active && u.roles.some((r) => r === "telecaller" || r === "sales"));
  const rate = data && data.dials ? Math.round((100 * data.connected) / Math.max(data.dials, 1)) : 0;

  return (
    <>
      <PageHead title="Calls" sub="Read from each telecaller's phone after the call. Only calls with lead numbers are kept, never personal calls, and nothing is recorded." />

      <div className="mb-4 flex flex-wrap items-end gap-3">
        <label>
          <Label>From</Label>
          <Input type="date" value={from} max={todayIST()} onChange={(e) => setFrom(e.target.value)} className="w-40" />
        </label>
        <label>
          <Label>To</Label>
          <Input type="date" value={to} max={todayIST()} onChange={(e) => setTo(e.target.value)} className="w-40" />
        </label>
        {can("manager", "team_leader") && (
          <label>
            <Label>Person</Label>
            <Select value={person} onChange={(e) => setPerson(e.target.value)} className="w-48">
              <option value="">Everyone</option>
              {people.map((u) => (
                <option key={u.id} value={u.id}>
                  {u.name}
                </option>
              ))}
            </Select>
          </label>
        )}
      </div>

      <div className="mb-4 grid grid-cols-2 gap-3 lg:grid-cols-5">
        <Stat label="Dials" value={data?.dials} />
        <Stat label="Connected" value={data?.connected} />
        <Stat label="Connect rate" value={data ? `${rate}%` : undefined} />
        <Stat label="Talk time" value={data ? fmtDuration(data.talk_s) : undefined} />
        <Stat label="Missed from leads" value={data?.missed_in} warn={!!data?.missed_in} />
      </div>

      {can("manager", "team_leader") && data && data.people.length > 1 && (
        <Card title="By person" className="mb-4">
          <table className="w-full border-collapse">
            <thead>
              <tr>
                <th className={th}>Person</th>
                <th className={th}>Dials</th>
                <th className={th}>Connected</th>
                <th className={th}>Connect rate</th>
                <th className={th}>Talk time</th>
                <th className={th}>Missed from leads</th>
              </tr>
            </thead>
            <tbody>
              {data.people.map((p) => (
                <tr key={p.user_id}>
                  <td className={cx(td, "font-semibold")}>{p.user}</td>
                  <td className={td}>{p.dials}</td>
                  <td className={td}>{p.connected}</td>
                  <td className={td}>{p.dials ? Math.round((100 * p.connected) / p.dials) : 0}%</td>
                  <td className={td}>{fmtDuration(p.talk_s)}</td>
                  <td className={td}>{p.missed_in}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}

      <Tabs
        value={direction}
        onChange={setDirection}
        tabs={[
          { key: "", label: "All" },
          { key: "out", label: "Outgoing" },
          { key: "in", label: "Incoming" },
          { key: "missed", label: "Missed" },
        ]}
      />
      <ErrorText>{error}</ErrorText>
      <div className="overflow-x-auto rounded-xl border border-line bg-white">
        <table className="w-full min-w-[900px] border-collapse">
          <thead>
            <tr>
              <th className={th}>Time</th>
              <th className={th}>Lead</th>
              <th className={th}>Type</th>
              <th className={th}>Duration</th>
              <th className={th}>Telecaller</th>
              <th className={th}>SIM</th>
              <th className={th}>Outcome</th>
            </tr>
          </thead>
          <tbody>
            {data?.items.map((c) => (
              <tr key={c.id} className="hover:bg-slate-50">
                <td className={cx(td, "whitespace-nowrap text-muted")}>{fmtDateTime(c.started_at)}</td>
                <td className={td}>
                  <Link href={`/leads/${c.lead_id}`} className="font-semibold hover:text-brand">
                    {c.lead_name}
                  </Link>
                  <div className="text-xs text-muted">{c.phone}</div>
                </td>
                <td className={td}>
                  <Chip className={DIR[c.direction].cls}>{DIR[c.direction].label}</Chip>
                  {c.direction === "out" && !c.placed_from_app && <div className="mt-1 text-xs text-muted">from phone dialer</div>}
                </td>
                <td className={td}>{c.answered ? fmtDuration(c.duration_s) : <span className="text-muted">Not answered</span>}</td>
                <td className={td}>{c.user}</td>
                <td className={td}>
                  {c.sim_label ?? "—"}
                  {c.on_work_sim === false && <div className="text-xs font-semibold text-amber-700">Not the work SIM</div>}
                </td>
                <td className={td}>{outcomeName(c.outcome) ?? <span className="text-muted">—</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {data && data.items.length === 0 && <Empty>No calls with leads in this period yet.</Empty>}
        {!data && !error && <Empty>Loading…</Empty>}
      </div>
      {data && data.total > data.items.length && <p className="mt-2 text-sm text-muted">Showing the latest {data.items.length} of {data.total} calls.</p>}
    </>
  );
}

function Stat({ label, value, warn }: { label: string; value: string | number | undefined; warn?: boolean }) {
  return (
    <div className="rounded-xl border border-line bg-white px-4 py-3">
      <div className="text-xs font-medium text-muted">{label}</div>
      <div className={cx("mt-1 text-2xl font-bold", warn && "text-red-700")}>{value ?? "—"}</div>
    </div>
  );
}
