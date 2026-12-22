"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useState } from "react";
import { useApp } from "@/components/Shell";
import { Button, Card, Chip, ErrorText, Input, Label, Select, Textarea, cx } from "@/components/ui";
import { api, ApiError, TIMELINES, type LeadDetail, type LeadEvent, type Stage, type Timeline } from "@/lib/api";
import { useLoad } from "@/lib/useLoad";
import { VISIT_STATUS, defaultFollowUpTime, fmtDateTime, fmtDue, fmtDuration, fmtINR, fromLocalInput, scoreLabel, stageColor, stageName } from "@/lib/format";
import { ReassignModal } from "../LeadsView";
import { NewVisitModal, StageModal, VisitActions } from "@/components/deals";

export default function LeadView() {
  const { id } = useParams<{ id: string }>();
  const { meta, can } = useApp();
  const router = useRouter();
  const { data: lead, error: loadError, reload: load, setData: setLead } = useLoad<LeadDetail>(`/leads/${id}`);
  const [error, setError] = useState("");
  const [editing, setEditing] = useState(false);
  const [stageModal, setStageModal] = useState(false);
  const [reassign, setReassign] = useState(false);

  if (loadError && !lead) return <ErrorText>{loadError}</ErrorText>;
  if (!lead) return <div className="text-sm text-muted">Loading…</div>;

  async function remove() {
    if (!lead || !confirm(`Delete ${lead.name}'s personal details? This cannot be undone. Use this only when the customer asks for deletion.`)) return;
    try {
      await api(`/leads/${lead.id}`, { method: "DELETE" });
      router.replace("/leads");
    } catch (e) {
      setError((e as ApiError).message);
    }
  }

  return (
    <>
      <div className="mb-1 text-sm text-muted">
        <Link href="/leads" className="hover:text-brand">
          Leads
        </Link>{" "}
        › {lead.name}
      </div>
      <div className="mb-5 flex flex-wrap items-start justify-between gap-4">
        <div>
          <div className="flex items-center gap-3">
            <h1 className="text-2xl font-bold tracking-tight">{lead.name}</h1>
            <Chip className={stageColor(lead.stage, meta.stages)}>{stageName(lead.stage, meta.stages)}</Chip>
          </div>
          <div className="mt-1 text-sm text-muted">
            {lead.phone}
            {lead.project && ` · ${lead.project}`} · Telecaller: {lead.owner ?? "unassigned"}
            {lead.sales_owner && ` · Sales: ${lead.sales_owner}`}
          </div>
        </div>
        <div className="flex gap-2">
          {lead.can_reassign && <Button onClick={() => setReassign(true)}>Reassign</Button>}
          <Button onClick={() => setStageModal(true)}>Change stage</Button>
          {can("manager") && (
            <Button variant="danger" onClick={remove}>
              Delete
            </Button>
          )}
        </div>
      </div>

      <StageSteps stages={meta.stages} current={lead.stage} lostReason={lead.lost_reason} />
      <ErrorText>{error}</ErrorText>

      <div className="mt-4 grid grid-cols-1 gap-4 xl:grid-cols-[300px_1fr_300px]">
        <div className="flex flex-col gap-4">
          <ScoreCard lead={lead} />
          {editing ? (
            <EditDetails lead={lead} onDone={(l) => (l && setLead(l), setEditing(false))} />
          ) : (
            <Card title="Details" actions={<button className="text-sm text-brand" onClick={() => setEditing(true)}>Edit</button>}>
              <dl className="grid grid-cols-[110px_1fr] gap-y-2 text-sm">
                <Row k="Phone" v={lead.phone} />
                <Row k="Alt. phone" v={lead.alt_phone} />
                <Row k="Email" v={lead.email} />
                <Row k="City" v={lead.city} />
                <Row k="Budget" v={lead.budget} />
                <Row k="Buying in" v={TIMELINES.find((t) => t.key === lead.buying_timeline)?.label ?? null} />
                <Row k="Decision maker" v={lead.decision_maker == null ? null : lead.decision_maker ? "Yes" : "No"} />
                <Row k="Project" v={lead.project} />
                <Row k="Unit" v={lead.unit} />
                <Row k={lead.booking ? "Deal value" : "Quoted / expected"} v={lead.deal_value ? fmtINR(lead.deal_value) : null} />
                <Row k="Source" v={lead.source} />
                <Row k="Campaign" v={lead.campaign} />
                <Row k="Attempts" v={String(lead.attempt_count)} />
                <Row k="Created" v={fmtDateTime(lead.created_at)} />
              </dl>
              {lead.remarks && <p className="mt-3 rounded-lg bg-slate-50 p-3 text-sm whitespace-pre-wrap">{lead.remarks}</p>}
            </Card>
          )}
        </div>

        <div className="flex min-w-0 flex-col gap-4">
          <OutcomeForm lead={lead} onSaved={setLead} />
          <Card title="Timeline">
            <NoteBox leadId={lead.id} onSaved={setLead} />
            <Timeline events={lead.events} stages={meta.stages} />
          </Card>
        </div>

        <div className="flex flex-col gap-4">
          {lead.booking && <BookingCard lead={lead} />}
          <VisitsCard lead={lead} onChange={setLead} />
          <NextSteps lead={lead} onChange={setLead} reload={load} />
        </div>
      </div>

      {stageModal && (
        <StageModal
          leadId={lead.id}
          current={lead.stage}
          allowed={lead.allowed_stages}
          hasOpenVisit={lead.visits.some((v) => v.status === "scheduled" || v.status === "confirmed")}
          unit={lead.unit}
          dealValue={lead.deal_value}
          onClose={() => setStageModal(false)}
          onSaved={(l) => (setLead(l), setStageModal(false))}
        />
      )}
      {reassign && <ReassignModal ids={[lead.id]} onClose={() => setReassign(false)} onDone={() => (setReassign(false), load())} />}
    </>
  );
}

function Row({ k, v }: { k: string; v: string | null }) {
  return (
    <>
      <dt className="text-muted">{k}</dt>
      <dd className="font-medium break-words">{v || "—"}</dd>
    </>
  );
}

function StageSteps({ stages, current, lostReason }: { stages: Stage[]; current: string; lostReason: string | null }) {
  const path = stages.filter((s) => s.kind === "open" || s.kind === "won");
  const cur = stages.find((s) => s.key === current);
  const idx = path.findIndex((s) => s.key === current);
  return (
    <div className="flex flex-wrap items-center gap-1.5 rounded-xl border border-line bg-white px-4 py-3">
      {path.map((s, i) => (
        <span key={s.key} className="flex items-center gap-1.5">
          <span
            className={cx(
              "rounded-full px-2.5 py-0.5 text-xs font-semibold",
              s.key === current ? "bg-violet-100 text-violet-800 ring-2 ring-violet-500" : idx >= 0 && i < idx ? "bg-green-100 text-green-800" : "bg-slate-100 text-slate-600",
            )}
          >
            {s.name}
          </span>
          {i < path.length - 1 && <span className="text-slate-400">›</span>}
        </span>
      ))}
      {cur && cur.kind !== "open" && cur.kind !== "won" && (
        <Chip className={cx("ml-auto", stageColor(current, stages))}>
          {cur.name}
          {lostReason ? `: ${lostReason}` : ""}
        </Chip>
      )}
    </div>
  );
}

function OutcomeForm({ lead, onSaved }: { lead: LeadDetail; onSaved: (l: LeadDetail) => void }) {
  const { meta } = useApp();
  const [outcome, setOutcome] = useState("");
  const [note, setNote] = useState("");
  const [followAt, setFollowAt] = useState(defaultFollowUpTime());
  const [followAction, setFollowAction] = useState("");
  const [visitAt, setVisitAt] = useState(defaultFollowUpTime(48));
  const [salesId, setSalesId] = useState(lead.sales_owner_id ?? "");
  const [lostReason, setLostReason] = useState("");
  const [budget, setBudget] = useState(lead.budget ?? "");
  const [timeline, setTimeline] = useState<Timeline | "">(lead.buying_timeline ?? "");
  const [decision, setDecision] = useState<"" | "yes" | "no">(lead.decision_maker == null ? "" : lead.decision_maker ? "yes" : "no");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const chosen = meta.outcomes.find((o) => o.key === outcome);
  const talked = ["interested", "call_back_later", "site_visit_booked"].includes(outcome);
  const sales = meta.users.filter((u) => u.active && u.roles.includes("sales"));

  async function save() {
    setBusy(true);
    setError("");
    try {
      const body: Record<string, unknown> = { outcome, note };
      if (chosen?.needs_followup) Object.assign(body, { followup_at: fromLocalInput(followAt), followup_action: followAction || chosen.name });
      if (outcome === "site_visit_booked") Object.assign(body, { visit_at: fromLocalInput(visitAt), sales_owner_id: salesId || null });
      if (outcome === "not_interested") body.lost_reason = lostReason || "Not interested";
      if (talked) {
        if (budget.trim()) body.budget = budget.trim();
        if (timeline) body.buying_timeline = timeline;
        if (decision) body.decision_maker = decision === "yes";
      }
      onSaved(await api<LeadDetail>(`/leads/${lead.id}/outcome`, { body }));
      setOutcome("");
      setNote("");
      setFollowAction("");
    } catch (e) {
      setError((e as ApiError).message);
    }
    setBusy(false);
  }

  return (
    <Card title="Log a conversation">
      <div className="mb-3 flex flex-wrap gap-2">
        {meta.outcomes.map((o) => (
          <button
            key={o.key}
            onClick={() => setOutcome(o.key === outcome ? "" : o.key)}
            className={cx("rounded-full border px-3 py-1.5 text-sm font-medium", o.key === outcome ? "border-brand bg-brand text-white" : "border-slate-300 bg-white hover:bg-slate-50")}
          >
            {o.name}
          </button>
        ))}
      </div>
      {outcome && (
        <div className="flex flex-col gap-3">
          {chosen?.needs_followup && (
            <div className="grid grid-cols-2 gap-3">
              <label>
                <Label>Next follow-up</Label>
                <Input type="datetime-local" value={followAt} onChange={(e) => setFollowAt(e.target.value)} />
              </label>
              <label>
                <Label>Planned action</Label>
                <Input value={followAction} onChange={(e) => setFollowAction(e.target.value)} placeholder={chosen.name} />
              </label>
            </div>
          )}
          {outcome === "site_visit_booked" && (
            <div className="grid grid-cols-2 gap-3">
              <label>
                <Label>Site visit</Label>
                <Input type="datetime-local" value={visitAt} onChange={(e) => setVisitAt(e.target.value)} />
              </label>
              <label>
                <Label>Sales executive</Label>
                <Select value={salesId} onChange={(e) => setSalesId(e.target.value)}>
                  <option value="">Choose…</option>
                  {sales.map((u) => (
                    <option key={u.id} value={u.id}>
                      {u.name}
                    </option>
                  ))}
                </Select>
              </label>
            </div>
          )}
          {outcome === "not_interested" && (
            <label>
              <Label>Reason</Label>
              <Select value={lostReason} onChange={(e) => setLostReason(e.target.value)}>
                <option value="">Not interested</option>
                {meta.lost_reasons.map((r) => (
                  <option key={r}>{r}</option>
                ))}
              </Select>
            </label>
          )}
          {talked && (
            <div className="grid grid-cols-3 gap-3">
              <label>
                <Label hint="(if they said)">Budget</Label>
                <Input value={budget} onChange={(e) => setBudget(e.target.value)} placeholder="e.g. 40–50 lakh" />
              </label>
              <label>
                <Label>Buying in</Label>
                <Select value={timeline} onChange={(e) => setTimeline(e.target.value as Timeline | "")}>
                  <option value="">Not asked</option>
                  {TIMELINES.map((t) => (
                    <option key={t.key} value={t.key}>
                      {t.label}
                    </option>
                  ))}
                </Select>
              </label>
              <label>
                <Label>Decision maker on call</Label>
                <Select value={decision} onChange={(e) => setDecision(e.target.value as "" | "yes" | "no")}>
                  <option value="">Not asked</option>
                  <option value="yes">Yes</option>
                  <option value="no">No</option>
                </Select>
              </label>
            </div>
          )}
          <label>
            <Label hint="(optional)">Note</Label>
            <Textarea rows={2} value={note} onChange={(e) => setNote(e.target.value)} placeholder="What did the customer say?" />
          </label>
          <ErrorText>{error}</ErrorText>
          <div>
            <Button variant="primary" onClick={save} disabled={busy}>
              Save outcome
            </Button>
          </div>
        </div>
      )}
    </Card>
  );
}

function ScoreCard({ lead }: { lead: LeadDetail }) {
  const s = scoreLabel(lead.score);
  return (
    <Card title="Buying intent" actions={<Chip className={s.cls}>{s.text}</Chip>}>
      {lead.score_reasons.length ? (
        <ul className="flex flex-col gap-1 text-sm">
          {lead.score_reasons.map((r) => (
            <li key={r}>{r}</li>
          ))}
        </ul>
      ) : (
        <p className="text-sm text-muted">No signals yet. The score grows with calls, visits and what the customer tells you.</p>
      )}
      <p className="mt-3 text-xs text-muted">An estimate to help decide who to call first, not a guarantee.</p>
    </Card>
  );
}

function NoteBox({ leadId, onSaved }: { leadId: string; onSaved: (l: LeadDetail) => void }) {
  const [text, setText] = useState("");
  const [error, setError] = useState("");
  async function save() {
    try {
      onSaved(await api<LeadDetail>(`/leads/${leadId}/notes`, { body: { text } }));
      setText("");
      setError("");
    } catch (e) {
      setError((e as ApiError).message);
    }
  }
  return (
    <div className="mb-4 flex gap-2">
      <Input value={text} onChange={(e) => setText(e.target.value)} placeholder="Add a note…" onKeyDown={(e) => e.key === "Enter" && text.trim() && save()} />
      <Button onClick={save} disabled={!text.trim()}>
        Add
      </Button>
      {error && <span className="text-sm text-red-700">{error}</span>}
    </div>
  );
}

function eventText(e: LeadEvent, stages: Stage[]): { title: string; body?: string; tone: string } {
  const d = e.data as Record<string, string | boolean | string[] | undefined>;
  switch (e.kind) {
    case "created":
      return { title: d.via === "import" ? `Lead imported from ${d.file}` : d.via === "sheet" ? `Lead added from Google Sheet ${d.sheet}` : "Lead created", body: d.source ? `Source: ${d.source}` : undefined, tone: "bg-slate-100 text-slate-600" };
    case "assigned":
      return {
        title: d.role === "sales" ? `Handed to sales executive ${d.to_name}` : d.to_name ? `Assigned to ${d.to_name}` : "Unassigned",
        body: d.reason ? `Reason: ${d.reason}` : undefined,
        tone: "bg-slate-100 text-slate-600",
      };
    case "stage_changed":
      return {
        title: `Stage: ${stageName(String(d.from), stages)} → ${stageName(String(d.to), stages)}`,
        body: d.reason ? `Reason: ${d.reason}` : undefined,
        tone: "bg-violet-100 text-violet-700",
      };
    case "outcome":
      return { title: `Outcome: ${d.name}`, body: d.note as string | undefined, tone: "bg-green-100 text-green-700" };
    case "note":
      return { title: "Note", body: d.text as string, tone: "bg-amber-100 text-amber-700" };
    case "followup_set":
      return { title: `Follow-up set for ${fmtDateTime(d.due_at as string)}`, body: d.action as string, tone: "bg-blue-100 text-blue-700" };
    case "followup_done":
      return { title: "Follow-up done", body: d.action as string, tone: "bg-blue-100 text-blue-700" };
    case "reenquiry":
      return {
        title: d.returning ? "Enquired again — lead reopened" : "Enquired again",
        body: [d.source, d.campaign, d.sheet].filter(Boolean).join(" · ") || undefined,
        tone: "bg-orange-100 text-orange-700",
      };
    case "call": {
      const dir = String(d.direction);
      const mins = fmtDuration(Number(d.duration_s ?? 0));
      const title =
        dir === "out" ? (d.answered ? `Called · ${mins}` : "Called · not answered")
        : dir === "in" ? `Customer called · ${mins}`
        : "Missed call from customer";
      return { title, body: d.sim ? String(d.sim) : undefined, tone: dir === "missed" || dir === "rejected" ? "bg-red-100 text-red-700" : "bg-sky-100 text-sky-700" };
    }
    case "visit_scheduled":
      return { title: `Site visit booked for ${fmtDateTime(d.at as string)}`, body: d.sales ? `With ${d.sales}` : undefined, tone: "bg-indigo-100 text-indigo-700" };
    case "visit_confirmed":
      return { title: "Customer confirmed the site visit", tone: "bg-indigo-100 text-indigo-700" };
    case "visit_rescheduled":
      return { title: `Site visit moved to ${fmtDateTime(d.at as string)}`, tone: "bg-indigo-100 text-indigo-700" };
    case "visit_done":
      return { title: "Site visit done", body: d.feedback as string, tone: "bg-indigo-100 text-indigo-700" };
    case "visit_no_show":
      return { title: "Did not come for the site visit", body: "Back to the telecaller to book again", tone: "bg-red-100 text-red-700" };
    case "visit_cancelled":
      return { title: "Site visit cancelled", body: d.reason as string, tone: "bg-slate-100 text-slate-600" };
    case "quoted":
      return { title: `Quoted ${fmtINR(Number(d.deal_value))}`, body: d.unit as string, tone: "bg-emerald-100 text-emerald-700" };
    case "booked":
      return { title: `Booked at ${fmtINR(Number(d.deal_value))}`, body: `${d.unit} · ${d.booking_date}`, tone: "bg-emerald-100 text-emerald-800" };
    case "booking_cancelled":
      return { title: "Booking cancelled", body: d.reason as string, tone: "bg-red-100 text-red-700" };
    case "edited":
      return { title: "Details edited", body: Array.isArray(d.fields) ? d.fields.join(", ") : undefined, tone: "bg-slate-100 text-slate-600" };
    default:
      return { title: e.kind, tone: "bg-slate-100 text-slate-600" };
  }
}

function Timeline({ events, stages }: { events: LeadEvent[]; stages: Stage[] }) {
  return (
    <ol className="flex flex-col">
      {events.map((e) => {
        const t = eventText(e, stages);
        return (
          <li key={e.id} className="flex gap-3 border-t border-slate-100 py-3 first:border-0">
            <span className={cx("mt-0.5 h-6 w-6 shrink-0 rounded-full", t.tone)} />
            <div className="min-w-0">
              <div className="text-sm font-semibold">{t.title}</div>
              <div className="text-xs text-muted">
                {fmtDateTime(e.at)}
                {e.actor && ` · ${e.actor}`}
              </div>
              {t.body && <div className="mt-1 text-sm whitespace-pre-wrap">{t.body}</div>}
            </div>
          </li>
        );
      })}
    </ol>
  );
}

function BookingCard({ lead }: { lead: LeadDetail }) {
  const b = lead.booking!;
  return (
    <Card title="Booking" actions={<Chip className="bg-emerald-100 text-emerald-800">{fmtINR(b.deal_value)}</Chip>}>
      <dl className="grid grid-cols-[100px_1fr] gap-y-1.5 text-sm">
        <Row k="Unit" v={b.unit} />
        <Row k="Booked on" v={new Date(b.booking_date).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" })} />
        <Row k="Sales" v={b.sales_owner} />
        <Row k="Telecaller" v={b.telecaller} />
      </dl>
      <p className="mt-2 text-xs text-muted">If the deal falls through, move the lead to Lost; the booking then stops counting.</p>
    </Card>
  );
}

function VisitsCard({ lead, onChange }: { lead: LeadDetail; onChange: (l: LeadDetail) => void }) {
  const [adding, setAdding] = useState(false);
  const open = lead.visits.some((v) => v.status === "scheduled" || v.status === "confirmed");
  const closed = ["won", "lost", "invalid"];
  return (
    <Card
      title="Site visits"
      actions={
        !open && (
          <button className="text-sm text-brand" onClick={() => setAdding(true)}>
            Book a visit
          </button>
        )
      }
    >
      {lead.visits.length === 0 && <p className="text-sm text-muted">No site visit yet.</p>}
      <div className="flex flex-col gap-3">
        {lead.visits.map((v) => (
          <div key={v.id} className="rounded-lg border border-slate-200 p-3 text-sm">
            <div className="flex items-center justify-between gap-2">
              <b>{fmtDateTime(v.scheduled_at)}</b>
              <Chip className={VISIT_STATUS[v.status].cls}>{VISIT_STATUS[v.status].text}</Chip>
            </div>
            <div className="text-xs text-muted">
              {v.sales_owner ? `With ${v.sales_owner}` : "No sales executive"}
              {v.booked_by ? ` · booked by ${v.booked_by}` : ""}
            </div>
            {(v.feedback || v.cancel_reason) && <p className="mt-1">{v.feedback ?? v.cancel_reason}</p>}
            <div className="mt-2">
              <VisitActions visit={v} onChanged={onChange} />
            </div>
          </div>
        ))}
      </div>
      {adding && !closed.includes(lead.stage) && (
        <NewVisitModal leadId={lead.id} salesOwnerId={lead.sales_owner_id} onClose={() => setAdding(false)} onSaved={(l) => (onChange(l), setAdding(false))} />
      )}
    </Card>
  );
}

function NextSteps({ lead, onChange, reload }: { lead: LeadDetail; onChange: (l: LeadDetail) => void; reload: () => void }) {
  const [at, setAt] = useState(defaultFollowUpTime());
  const [action, setAction] = useState("");
  const [error, setError] = useState("");

  async function add() {
    try {
      onChange(await api<LeadDetail>(`/leads/${lead.id}/followups`, { body: { due_at: fromLocalInput(at), action: action || "Follow up" } }));
      setAction("");
      setError("");
    } catch (e) {
      setError((e as ApiError).message);
    }
  }

  async function done(id: string) {
    try {
      await api(`/followups/${id}/done`, { method: "POST" });
      reload();
    } catch (e) {
      setError((e as ApiError).message);
    }
  }

  return (
    <Card title="Next step">
      {lead.followups.length === 0 && <p className="mb-3 rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-900">No follow-up planned.</p>}
      <div className="mb-4 flex flex-col gap-2">
        {lead.followups.map((f) => {
          const due = fmtDue(f.due_at);
          return (
            <div key={f.id} className={cx("rounded-lg px-3 py-2 text-sm", due.late ? "bg-red-50 text-red-900" : "bg-amber-50 text-amber-900")}>
              <div className="flex items-center justify-between gap-2">
                <b>{due.text}</b>
                {f.action === "Site visit" ? (
                  <span className="text-xs opacity-75">Record it under Site visits</span>
                ) : (
                  <button className="text-xs font-semibold text-brand" onClick={() => done(f.id)}>
                    Mark done
                  </button>
                )}
              </div>
              <div>{f.action}</div>
              {f.assignee && <div className="text-xs opacity-75">{f.assignee}</div>}
            </div>
          );
        })}
      </div>
      <Label>Add follow-up</Label>
      <div className="flex flex-col gap-2">
        <Input type="datetime-local" value={at} onChange={(e) => setAt(e.target.value)} />
        <Input value={action} onChange={(e) => setAction(e.target.value)} placeholder="What to do (e.g. share price sheet)" />
        <Button onClick={add}>Add follow-up</Button>
        <ErrorText>{error}</ErrorText>
      </div>
    </Card>
  );
}

function EditDetails({ lead, onDone }: { lead: LeadDetail; onDone: (l?: LeadDetail) => void }) {
  const { meta } = useApp();
  const [f, setF] = useState({
    name: lead.name,
    phone: lead.phone,
    alt_phone: lead.alt_phone ?? "",
    email: lead.email ?? "",
    city: lead.city ?? "",
    budget: lead.budget ?? "",
    project_id: lead.project_id ?? "",
    source: lead.source ?? "",
    campaign: lead.campaign ?? "",
    remarks: lead.remarks ?? "",
    unit: lead.unit ?? "",
    deal_value: lead.deal_value ? String(lead.deal_value) : "",
  });
  const [error, setError] = useState("");
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });

  async function save() {
    const body: Record<string, string | null> = {};
    for (const [k, v] of Object.entries(f)) {
      if (k === "phone" && (lead.phone_masked || v === lead.phone)) continue;
      body[k] = v === "" ? null : v;
    }
    if (!body.name) return setError("Name is required.");
    if (body.deal_value) {
      const n = Number(String(body.deal_value).replace(/[,\s₹]/g, ""));
      if (!Number.isFinite(n) || n < 0) return setError("Enter the deal value as a number of rupees.");
      body.deal_value = String(Math.round(n));
    }
    try {
      onDone(await api<LeadDetail>(`/leads/${lead.id}`, { method: "PATCH", body }));
    } catch (e) {
      setError((e as ApiError).message);
    }
  }

  const field = (k: keyof typeof f, label: string, disabled = false) => (
    <label key={k}>
      <Label>{label}</Label>
      <Input value={f[k]} onChange={set(k)} disabled={disabled} />
    </label>
  );

  return (
    <Card title="Edit details">
      <div className="flex flex-col gap-3">
        {field("name", "Name")}
        {field("phone", "Phone", lead.phone_masked)}
        {field("alt_phone", "Alternate phone")}
        {field("email", "Email")}
        {field("city", "City")}
        {field("budget", "Budget")}
        <label>
          <Label>Project</Label>
          <Select value={f.project_id} onChange={set("project_id")}>
            <option value="">—</option>
            {meta.projects.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </Select>
        </label>
        {field("unit", "Unit or plot")}
        {field("deal_value", "Quoted or expected value (₹)")}
        {field("source", "Source")}
        {field("campaign", "Campaign")}
        <label>
          <Label>Notes</Label>
          <Textarea rows={3} value={f.remarks} onChange={set("remarks")} />
        </label>
        <ErrorText>{error}</ErrorText>
        <div className="flex gap-2">
          <Button variant="primary" onClick={save}>
            Save
          </Button>
          <Button onClick={() => onDone()}>Cancel</Button>
        </div>
      </div>
    </Card>
  );
}
