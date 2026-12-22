"use client";

import Link from "next/link";
import { useState } from "react";
import { StageModal } from "@/components/deals";
import { useApp } from "@/components/Shell";
import { Card, Chip, ErrorText, Label, PageHead, Select, cx } from "@/components/ui";
import { qs } from "@/lib/api";
import { fmtDateTime, fmtINRShort, scoreLabel } from "@/lib/format";
import { useLoad } from "@/lib/useLoad";

type Deal = {
  id: string;
  name: string;
  stage: string;
  project: string | null;
  owner: string | null;
  sales_owner: string | null;
  value: number | null;
  unit: string | null;
  days_in_stage: number;
  stuck: string | null;
  score: number;
  next_visit_at: string | null;
  booking_date?: string;
};
type Column = { key: string; name: string; kind: string; probability: number; count: number; value: number; cards: Deal[] };
type Board = {
  columns: Column[];
  summary: {
    open_deals: number;
    open_value: number;
    expected_value: number;
    deals_without_value: number;
    booked_this_month: number;
    booked_value_this_month: number;
    stuck: number;
  };
  lost_reasons: { reason: string; count: number }[];
  avg_days_in_stage: Record<string, number | null>;
};

export default function PipelineView() {
  const { meta } = useApp();
  const [project, setProject] = useState("");
  const [sales, setSales] = useState("");
  const [owner, setOwner] = useState("");
  const { data, error, reload } = useLoad<Board>(`/pipeline${qs({ project_id: project, sales_owner_id: sales, owner_id: owner })}`);
  const [drag, setDrag] = useState<Deal | null>(null);
  const [over, setOver] = useState("");
  const [move, setMove] = useState<{ deal: Deal; to: string } | null>(null);
  const salesUsers = meta.users.filter((u) => u.active && u.roles.includes("sales"));
  const callers = meta.users.filter((u) => u.active && u.roles.includes("telecaller"));
  const s = data?.summary;
  const totalLost = data?.lost_reasons.reduce((a, r) => a + r.count, 0) ?? 0;

  function drop(col: Column) {
    setOver("");
    if (!drag || drag.stage === col.key || drag.booking_date) return;
    if (!meta.allowed_stages.includes(col.key)) return;
    setMove({ deal: drag, to: col.key });
    setDrag(null);
  }

  return (
    <>
      <PageHead title="Sales pipeline" sub="Deals from Qualified to Booked. Drag a card to move it; stages that need details will ask for them." />
      <div className="mb-4 flex flex-wrap items-end gap-3">
        <label>
          <Label>Project</Label>
          <Select value={project} onChange={(e) => setProject(e.target.value)} className="w-48">
            <option value="">All projects</option>
            {meta.projects.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </Select>
        </label>
        {salesUsers.length > 0 && (
          <label>
            <Label>Sales executive</Label>
            <Select value={sales} onChange={(e) => setSales(e.target.value)} className="w-44">
              <option value="">Everyone</option>
              {salesUsers.map((u) => (
                <option key={u.id} value={u.id}>
                  {u.name}
                </option>
              ))}
            </Select>
          </label>
        )}
        {callers.length > 1 && (
          <label>
            <Label>Telecaller</Label>
            <Select value={owner} onChange={(e) => setOwner(e.target.value)} className="w-44">
              <option value="">Everyone</option>
              {callers.map((u) => (
                <option key={u.id} value={u.id}>
                  {u.name}
                </option>
              ))}
            </Select>
          </label>
        )}
      </div>
      <ErrorText>{error}</ErrorText>

      <div className="mb-4 grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Tile label="Open deals" value={s ? String(s.open_deals) : "—"} sub={s ? `${fmtINRShort(s.open_value)} quoted${s.deals_without_value ? ` · ${s.deals_without_value} without a value` : ""}` : undefined} />
        <Tile label="Expected bookings" value={s ? fmtINRShort(s.expected_value) : "—"} sub="Deal value × stage probability" />
        <Tile label="Booked this month" value={s ? fmtINRShort(s.booked_value_this_month) : "—"} sub={s ? `${s.booked_this_month} booking${s.booked_this_month === 1 ? "" : "s"}` : undefined} />
        <Tile label="Stuck deals" value={s ? String(s.stuck) : "—"} sub="No activity for too long, shown in red" warn={!!s?.stuck} />
      </div>

      <div className="flex gap-3 overflow-x-auto pb-3">
        {data?.columns.map((col) => (
          <div
            key={col.key}
            onDragOver={(e) => (e.preventDefault(), setOver(col.key))}
            onDragLeave={() => setOver("")}
            onDrop={() => drop(col)}
            className={cx(
              "flex w-64 shrink-0 flex-col rounded-xl border bg-slate-50 p-2",
              over === col.key && drag ? (meta.allowed_stages.includes(col.key) ? "border-brand bg-blue-50" : "border-red-300") : "border-line",
            )}
          >
            <div className="mb-2 px-1">
              <div className="flex items-center justify-between">
                <b className="text-sm">{col.name}</b>
                <span className="text-xs text-muted">{col.count}</span>
              </div>
              <div className="text-xs text-muted">
                {fmtINRShort(col.value)}
                {col.kind === "open" && ` · ${col.probability}% likely`}
                {col.kind === "won" && " this month"}
                {data.avg_days_in_stage[col.key] != null && ` · avg ${data.avg_days_in_stage[col.key]} d`}
              </div>
            </div>
            <div className="flex min-h-24 flex-col gap-2">
              {col.cards.map((d) => (
                <div
                  key={d.id}
                  draggable={!d.booking_date}
                  onDragStart={(e) => (e.dataTransfer.setData("text/plain", d.id), (e.dataTransfer.effectAllowed = "move"), setDrag(d))}
                  onDragEnd={() => (setDrag(null), setOver(""))}
                  className={cx("rounded-lg border bg-white p-2.5 text-sm shadow-sm", d.stuck ? "border-red-300" : "border-slate-200", !d.booking_date && "cursor-grab")}
                >
                  <div className="flex items-start justify-between gap-2">
                    <Link href={`/leads/${d.id}`} className="font-semibold hover:text-brand">
                      {d.name}
                    </Link>
                    {d.score >= 40 && <Chip className={cx(scoreLabel(d.score).cls, "px-1.5 text-[10px]")}>{scoreLabel(d.score).text}</Chip>}
                  </div>
                  <div className="text-xs text-muted">{[d.project, d.unit].filter(Boolean).join(" · ") || "No project"}</div>
                  <div className="mt-1 flex items-center justify-between text-xs">
                    <b>{d.value ? fmtINRShort(d.value) : <span className="font-normal text-muted">No value</span>}</b>
                    <span className={cx(d.stuck ? "font-semibold text-red-700" : "text-muted")}>
                      {d.booking_date ? new Date(d.booking_date).toLocaleDateString("en-IN", { day: "numeric", month: "short" }) : `${d.days_in_stage} d in stage`}
                    </span>
                  </div>
                  {d.stuck && <div className="mt-1 text-xs text-red-700">{d.stuck}</div>}
                  {d.next_visit_at && col.key === "visit_scheduled" && <div className="mt-1 text-xs text-indigo-700">Visit {fmtDateTime(d.next_visit_at)}</div>}
                  <div className="mt-1 truncate text-[11px] text-muted">{[d.sales_owner, d.owner].filter(Boolean).join(" · ")}</div>
                </div>
              ))}
              {col.cards.length === 0 && <div className="px-1 py-4 text-center text-xs text-muted">No deals</div>}
            </div>
          </div>
        ))}
      </div>

      <Card title="Why deals are lost" className="mt-2 max-w-xl">
        {data && data.lost_reasons.length === 0 && <p className="text-sm text-muted">No lost leads in the last 6 months.</p>}
        <div className="flex flex-col gap-2">
          {data?.lost_reasons.map((r) => (
            <div key={r.reason}>
              <div className="flex justify-between text-sm">
                <span>{r.reason}</span>
                <span>
                  <b>{r.count}</b> <span className="text-xs text-muted">{Math.round((100 * r.count) / totalLost)}%</span>
                </span>
              </div>
              <div className="mt-1 h-1.5 rounded bg-slate-100">
                <div className="h-1.5 rounded bg-red-400" style={{ width: `${(100 * r.count) / totalLost}%` }} />
              </div>
            </div>
          ))}
        </div>
        <p className="mt-3 text-xs text-muted">Last 6 months, from leads moved to Lost.</p>
      </Card>

      {move && (
        <StageModal
          leadId={move.deal.id}
          current={move.deal.stage}
          target={move.to}
          allowed={meta.allowed_stages}
          hasOpenVisit={!!move.deal.next_visit_at}
          unit={move.deal.unit}
          dealValue={move.deal.value}
          onClose={() => setMove(null)}
          onSaved={() => (setMove(null), reload())}
        />
      )}
    </>
  );
}

function Tile({ label, value, sub, warn }: { label: string; value: string; sub?: string; warn?: boolean }) {
  return (
    <div className="rounded-xl border border-line bg-white px-4 py-3">
      <div className="text-xs font-medium text-muted">{label}</div>
      <div className={cx("mt-1 text-2xl font-bold", warn && "text-red-700")}>{value}</div>
      {sub && <div className="text-xs text-muted">{sub}</div>}
    </div>
  );
}
