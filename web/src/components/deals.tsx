"use client";

import { useState } from "react";
import { useApp } from "./Shell";
import { Button, ErrorText, Input, Label, Modal, Select, Textarea } from "./ui";
import { api, ApiError, type LeadDetail, type Visit } from "@/lib/api";
import { defaultFollowUpTime, fmtINR, fromLocalInput, todayIST, toLocalInput } from "@/lib/format";

/** Rupees typed as "27,50,000" or "2750000" → 2750000. */
function rupees(v: string): number | null {
  const n = Number(v.replace(/[,\s₹]/g, ""));
  return Number.isFinite(n) && n > 0 ? Math.round(n) : null;
}

type StageModalProps = {
  leadId: string;
  current: string;
  /** Pre-chosen target (from dragging on the pipeline board). */
  target?: string;
  allowed: string[];
  hasOpenVisit: boolean;
  unit?: string | null;
  dealValue?: number | null;
  onClose: () => void;
  onSaved: (l: LeadDetail) => void;
};

/** Changes a lead's stage, asking for what that stage needs: visit time, visit feedback, quote or booking. */
export function StageModal({ leadId, current, target, allowed, hasOpenVisit, unit, dealValue, onClose, onSaved }: StageModalProps) {
  const { meta } = useApp();
  const [stage, setStage] = useState(target ?? current);
  const [reason, setReason] = useState(meta.lost_reasons[0] ?? "");
  const [visitAt, setVisitAt] = useState(defaultFollowUpTime(48));
  const [salesId, setSalesId] = useState("");
  const [feedback, setFeedback] = useState("");
  const [unitText, setUnit] = useState(unit ?? "");
  const [value, setValue] = useState(dealValue ? String(dealValue) : "");
  const [bookedOn, setBookedOn] = useState(todayIST());
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const kind = meta.stages.find((s) => s.key === stage)?.kind;
  const sales = meta.users.filter((u) => u.active && u.roles.includes("sales"));
  const needsVisit = stage === "visit_scheduled" && !hasOpenVisit;
  const needsQuote = stage === "negotiation" || kind === "won";
  const amount = rupees(value);

  async function save() {
    setError("");
    const body: Record<string, unknown> = { stage };
    if (kind === "lost") body.lost_reason = reason;
    if (needsVisit) Object.assign(body, { visit_at: fromLocalInput(visitAt), sales_owner_id: salesId || null });
    if (stage === "visit_done") body.visit_feedback = feedback;
    if (needsQuote) {
      if (!unitText.trim() || !amount) return setError(kind === "won" ? "Enter the unit and the deal value." : "Enter the unit and the quoted price.");
      Object.assign(body, { unit: unitText.trim(), deal_value: amount });
    }
    if (kind === "won") body.booking_date = bookedOn;
    setBusy(true);
    try {
      onSaved(await api<LeadDetail>(`/leads/${leadId}/stage`, { body }));
    } catch (e) {
      setError((e as ApiError).message);
    }
    setBusy(false);
  }

  return (
    <Modal title={target ? `Move to ${meta.stages.find((s) => s.key === target)?.name}` : "Change stage"} onClose={onClose}>
      <div className="flex flex-col gap-4">
        {!target && (
          <label>
            <Label>Stage</Label>
            <Select value={stage} onChange={(e) => setStage(e.target.value)}>
              {meta.stages
                .filter((s) => allowed.includes(s.key) || s.key === current)
                .map((s) => (
                  <option key={s.key} value={s.key}>
                    {s.name}
                  </option>
                ))}
            </Select>
          </label>
        )}
        {kind === "lost" && (
          <label>
            <Label>Lost reason</Label>
            <Select value={reason} onChange={(e) => setReason(e.target.value)}>
              {meta.lost_reasons.map((r) => (
                <option key={r}>{r}</option>
              ))}
            </Select>
          </label>
        )}
        {needsVisit && (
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
        {stage === "visit_done" && (
          <label>
            <Label>How did the visit go?</Label>
            <Textarea rows={3} value={feedback} onChange={(e) => setFeedback(e.target.value)} placeholder="What they liked, which unit, what holds them back" />
          </label>
        )}
        {needsQuote && (
          <div className="grid grid-cols-2 gap-3">
            <label>
              <Label>Unit or plot</Label>
              <Input value={unitText} onChange={(e) => setUnit(e.target.value)} placeholder="e.g. Plot 14" />
            </label>
            <label>
              <Label hint={amount ? fmtINR(amount) : undefined}>{kind === "won" ? "Deal value (₹)" : "Quoted price (₹)"}</Label>
              <Input inputMode="numeric" value={value} onChange={(e) => setValue(e.target.value)} placeholder="e.g. 2750000" />
            </label>
          </div>
        )}
        {kind === "won" && (
          <label>
            <Label>Booking date</Label>
            <Input type="date" value={bookedOn} max={todayIST()} onChange={(e) => setBookedOn(e.target.value)} className="w-48" />
          </label>
        )}
        <ErrorText>{error}</ErrorText>
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" onClick={save} disabled={busy || stage === current}>
            Save
          </Button>
        </div>
      </div>
    </Modal>
  );
}

type Act = "done" | "reschedule" | "cancel" | null;

/** Buttons for one site visit: confirm, done, no-show, reschedule, cancel. */
export function VisitActions({ visit, onChanged }: { visit: Visit; onChanged: (l: LeadDetail) => void }) {
  const { can } = useApp();
  const [act, setAct] = useState<Act>(null);
  const [text, setText] = useState("");
  const [at, setAt] = useState(toLocalInput(new Date(new Date(visit.scheduled_at).getTime() + 86400000)));
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const open = visit.status === "scheduled" || visit.status === "confirmed";
  const salesSide = can("sales", "team_leader", "manager");
  if (!open) return null;

  async function run(action: string, body?: Record<string, unknown>) {
    setBusy(true);
    setError("");
    try {
      onChanged(await api<LeadDetail>(`/visits/${visit.id}/${action}`, { body: body ?? {} }));
      setAct(null);
      setText("");
    } catch (e) {
      setError((e as ApiError).message);
    }
    setBusy(false);
  }

  const small = "h-8 px-2.5 text-xs";
  return (
    <>
      <div className="flex flex-wrap gap-1.5">
        {visit.status === "scheduled" && (
          <Button className={small} onClick={() => run("confirm")} disabled={busy} title="The customer confirmed they will come">
            Confirmed
          </Button>
        )}
        {salesSide && (
          <>
            <Button className={small} variant="green" onClick={() => setAct("done")} disabled={busy}>
              Visit done
            </Button>
            <Button
              className={small}
              variant="danger"
              disabled={busy}
              onClick={() => confirm(`Mark ${visit.lead_name} as a no-show? The lead goes back to the telecaller to book again.`) && run("no-show")}
            >
              No-show
            </Button>
          </>
        )}
        <Button className={small} onClick={() => setAct("reschedule")} disabled={busy}>
          Reschedule
        </Button>
        <Button className={small} onClick={() => setAct("cancel")} disabled={busy}>
          Cancel
        </Button>
      </div>
      {!act && error && <p className="mt-1 text-xs text-red-700">{error}</p>}
      {act && (
        <Modal title={act === "done" ? `Visit with ${visit.lead_name}` : act === "reschedule" ? "New visit time" : "Cancel visit"} onClose={() => setAct(null)}>
          <div className="flex flex-col gap-3">
            {act === "done" && (
              <label>
                <Label>How did the visit go?</Label>
                <Textarea rows={3} value={text} onChange={(e) => setText(e.target.value)} placeholder="What they liked, which unit, what holds them back" />
              </label>
            )}
            {act === "reschedule" && (
              <label>
                <Label>Date and time</Label>
                <Input type="datetime-local" value={at} onChange={(e) => setAt(e.target.value)} />
              </label>
            )}
            {act === "cancel" && (
              <label>
                <Label>Reason</Label>
                <Input value={text} onChange={(e) => setText(e.target.value)} placeholder="e.g. Customer travelling" />
              </label>
            )}
            <ErrorText>{error}</ErrorText>
            <div className="flex justify-end gap-2">
              <Button onClick={() => setAct(null)}>Back</Button>
              <Button
                variant="primary"
                disabled={busy}
                onClick={() =>
                  act === "done" ? run("done", { feedback: text }) : act === "reschedule" ? run("reschedule", { at: fromLocalInput(at) }) : run("cancel", { reason: text })
                }
              >
                Save
              </Button>
            </div>
          </div>
        </Modal>
      )}
    </>
  );
}

/** Book a new site visit from the lead page. */
export function NewVisitModal({ leadId, salesOwnerId, onClose, onSaved }: { leadId: string; salesOwnerId: string | null; onClose: () => void; onSaved: (l: LeadDetail) => void }) {
  const { meta } = useApp();
  const [at, setAt] = useState(defaultFollowUpTime(48));
  const [salesId, setSalesId] = useState(salesOwnerId ?? "");
  const [error, setError] = useState("");
  const sales = meta.users.filter((u) => u.active && u.roles.includes("sales"));
  async function save() {
    try {
      onSaved(await api<LeadDetail>(`/leads/${leadId}/visits`, { body: { at: fromLocalInput(at), sales_owner_id: salesId || null } }));
    } catch (e) {
      setError((e as ApiError).message);
    }
  }
  return (
    <Modal title="Book a site visit" onClose={onClose}>
      <div className="flex flex-col gap-3">
        <label>
          <Label>Date and time</Label>
          <Input type="datetime-local" value={at} onChange={(e) => setAt(e.target.value)} />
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
        <ErrorText>{error}</ErrorText>
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" onClick={save} disabled={!salesId}>
            Book visit
          </Button>
        </div>
      </div>
    </Modal>
  );
}
