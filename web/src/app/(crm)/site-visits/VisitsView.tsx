"use client";

import Link from "next/link";
import { useState } from "react";
import { VisitActions } from "@/components/deals";
import { useApp } from "@/components/Shell";
import { Button, Card, Chip, Empty, ErrorText, Label, PageHead, Select, cx } from "@/components/ui";
import { qs, type Visit } from "@/lib/api";
import { VISIT_STATUS, todayIST } from "@/lib/format";
import { useLoad } from "@/lib/useLoad";

type VisitList = {
  day_from: string;
  day_to: string;
  items: Visit[];
  stats: { total: number; confirmed: number; done: number; no_show: number; upcoming: number; visit_to_booking_pct: number | null; visits_done_90d: number; booked_90d: number };
};

const dayFmt = new Intl.DateTimeFormat("en-IN", { weekday: "short", day: "numeric", month: "short", timeZone: "Asia/Kolkata" });
const timeFmt = new Intl.DateTimeFormat("en-IN", { hour: "numeric", minute: "2-digit", timeZone: "Asia/Kolkata" });
const keyFmt = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" });

function addDays(day: string, n: number): string {
  const d = new Date(day + "T00:00:00Z");
  d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
}

function monday(day: string): string {
  const wd = (new Date(day + "T00:00:00Z").getUTCDay() + 6) % 7;
  return addDays(day, -wd);
}

export default function VisitsView() {
  const { meta } = useApp();
  const today = todayIST();
  const [week, setWeek] = useState(monday(today));
  const [sales, setSales] = useState("");
  const { data, error, reload } = useLoad<VisitList>(`/visits${qs({ day_from: week, day_to: addDays(week, 6), sales_owner_id: sales })}`);
  const salesUsers = meta.users.filter((u) => u.active && u.roles.includes("sales"));
  const days = Array.from({ length: 7 }, (_, i) => addDays(week, i));
  const byDay = (d: string) => data?.items.filter((v) => keyFmt.format(new Date(v.scheduled_at)) === d) ?? [];
  const todays = byDay(today);
  const st = data?.stats;

  return (
    <>
      <PageHead
        title="Site visits"
        sub="Visits booked by telecallers for sales executives. The sales executive is reminded the day before and 2 hours before."
        actions={
          <>
            <Button onClick={() => setWeek(addDays(week, -7))}>‹ Previous week</Button>
            <Button onClick={() => setWeek(monday(today))} disabled={week === monday(today)}>
              This week
            </Button>
            <Button onClick={() => setWeek(addDays(week, 7))}>Next week ›</Button>
          </>
        }
      />
      {salesUsers.length > 1 && (
        <label className="mb-4 block w-52">
          <Label>Sales executive</Label>
          <Select value={sales} onChange={(e) => setSales(e.target.value)}>
            <option value="">Everyone</option>
            {salesUsers.map((u) => (
              <option key={u.id} value={u.id}>
                {u.name}
              </option>
            ))}
          </Select>
        </label>
      )}
      <ErrorText>{error}</ErrorText>

      <div className="mb-4 grid grid-cols-2 gap-3 lg:grid-cols-5">
        <Tile label="Visits this week" value={st?.total} />
        <Tile label="Still to happen" value={st?.upcoming} sub={st ? `${st.confirmed} confirmed` : undefined} />
        <Tile label="Done" value={st?.done} />
        <Tile label="No-shows" value={st?.no_show} warn={!!st?.no_show} />
        <Tile
          label="Visit to booking"
          value={st ? (st.visit_to_booking_pct == null ? "—" : `${st.visit_to_booking_pct}%`) : undefined}
          sub={st ? `${st.booked_90d} of ${st.visits_done_90d} visited leads booked, last 90 days` : undefined}
        />
      </div>

      {week === monday(today) && (
        <Card title={`Today · ${todays.length} visit${todays.length === 1 ? "" : "s"}`} className="mb-4">
          {todays.length === 0 && <Empty>No visits today.</Empty>}
          <div className="flex flex-col divide-y divide-slate-100">
            {todays.map((v) => (
              <div key={v.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 py-3">
                <b className="w-20">{timeFmt.format(new Date(v.scheduled_at))}</b>
                <div className="min-w-48 flex-1">
                  <Link href={`/leads/${v.lead_id}`} className="font-semibold hover:text-brand">
                    {v.lead_name}
                  </Link>
                  <div className="text-xs text-muted">
                    {v.lead_phone} · {v.project ?? "No project"} · {v.sales_owner ?? "No sales executive"}
                  </div>
                </div>
                <Chip className={VISIT_STATUS[v.status].cls}>{VISIT_STATUS[v.status].text}</Chip>
                <VisitActions visit={v} onChanged={() => reload()} />
              </div>
            ))}
          </div>
        </Card>
      )}

      <div className="grid grid-cols-1 gap-2 md:grid-cols-7">
        {days.map((d) => {
          const list = byDay(d);
          return (
            <div key={d} className={cx("min-h-40 rounded-xl border bg-white p-2", d === today ? "border-brand" : "border-line")}>
              <div className={cx("mb-2 text-xs font-semibold", d === today ? "text-brand" : "text-muted")}>{dayFmt.format(new Date(d + "T06:30:00Z"))}</div>
              <div className="flex flex-col gap-1.5">
                {list.map((v) => (
                  <Link key={v.id} href={`/leads/${v.lead_id}`} className={cx("block rounded-lg px-2 py-1.5 text-xs hover:ring-1 hover:ring-brand", VISIT_STATUS[v.status].cls)}>
                    <b>{timeFmt.format(new Date(v.scheduled_at))}</b> {v.lead_name}
                    <div className="truncate opacity-80">
                      {v.sales_owner ?? "—"} · {VISIT_STATUS[v.status].text}
                    </div>
                  </Link>
                ))}
              </div>
            </div>
          );
        })}
      </div>
    </>
  );
}

function Tile({ label, value, sub, warn }: { label: string; value: string | number | undefined; sub?: string; warn?: boolean }) {
  return (
    <div className="rounded-xl border border-line bg-white px-4 py-3">
      <div className="text-xs font-medium text-muted">{label}</div>
      <div className={cx("mt-1 text-2xl font-bold", warn && "text-red-700")}>{value ?? "—"}</div>
      {sub && <div className="text-xs text-muted">{sub}</div>}
    </div>
  );
}
