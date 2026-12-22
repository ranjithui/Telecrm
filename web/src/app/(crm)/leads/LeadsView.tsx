"use client";

import { useSearchParams } from "next/navigation";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { useApp } from "@/components/Shell";
import { Button, Chip, Empty, ErrorText, Input, Label, Modal, PageHead, Select, Tabs, Textarea, cx, td, th } from "@/components/ui";
import { api, ApiError, qs, type LeadDetail, type LeadList } from "@/lib/api";
import { useLoad } from "@/lib/useLoad";
import { fmtDateTime, fmtDue, scoreLabel, stageColor, stageName } from "@/lib/format";

const TAB_LABELS: Record<string, string> = {
  all: "All",
  new: "New",
  followup_due: "Follow-up due",
  no_next_step: "No next step",
  unassigned: "Unassigned",
};

export default function LeadsView() {
  const { meta, can } = useApp();
  // Dashboards link here with ?stage= or ?source= to show the leads behind a number.
  const params = useSearchParams();
  const [q, setQ] = useState("");
  const [search, setSearch] = useState("");
  const [stage, setStage] = useState(params.get("stage") ?? "");
  const [source, setSource] = useState(params.get("source") ?? "");
  const [project, setProject] = useState("");
  const [owner, setOwner] = useState("");
  const [tab, setTab] = useState("all");
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [showAdd, setShowAdd] = useState(false);
  const [showReassign, setShowReassign] = useState(false);

  const filters = { q: search, stage, project_id: project, owner_id: owner, source };
  const { data, error, reload } = useLoad<LeadList>(`/leads${qs({ ...filters, tab, page, page_size: 50 })}`);

  useEffect(() => {
    const t = setTimeout(() => {
      setSearch(q);
      setPage(1);
    }, 300);
    return () => clearTimeout(t);
  }, [q]);

  const reassign = can("manager", "team_leader");
  const people = meta.users.filter((u) => u.active && u.roles.includes("telecaller"));
  const pages = data ? Math.max(1, Math.ceil(data.total / data.page_size)) : 1;
  const allOnPage = data?.items.length ? data.items.every((l) => selected.has(l.id)) : false;

  function toggle(id: string) {
    const s = new Set(selected);
    if (s.has(id)) s.delete(id);
    else s.add(id);
    setSelected(s);
  }

  function toggleAll() {
    const s = new Set(selected);
    data?.items.forEach((l) => (allOnPage ? s.delete(l.id) : s.add(l.id)));
    setSelected(s);
  }

  return (
    <>
      <PageHead
        title="Leads"
        sub={data ? `${data.counts.all.toLocaleString("en-IN")} leads · ${data.counts.followup_due} with a follow-up due or late` : " "}
        actions={
          <>
            {can("manager") && (
              <a className="inline-flex h-9 items-center rounded-lg border border-slate-300 bg-white px-3.5 text-sm font-semibold hover:bg-slate-50" href={`/api/leads/export${qs(filters)}`}>
                Export
              </a>
            )}
            {can("manager") && (
              <Link className="inline-flex h-9 items-center rounded-lg border border-slate-300 bg-white px-3.5 text-sm font-semibold hover:bg-slate-50" href="/leads/import">
                Import Excel/CSV
              </Link>
            )}
            {can("manager", "team_leader", "telecaller") && (
              <Button variant="primary" onClick={() => setShowAdd(true)}>
                + Add lead
              </Button>
            )}
          </>
        }
      />

      <div className="mb-4 flex flex-wrap gap-2">
        <Input placeholder="Search name or phone…" value={q} onChange={(e) => setQ(e.target.value)} className="w-64" />
        {source && (
          <button onClick={() => (setSource(""), setPage(1))} className="rounded-full bg-slate-100 px-3 py-1.5 text-sm" title="Remove this filter">
            Source: {source} ×
          </button>
        )}
        <Select value={stage} onChange={(e) => (setStage(e.target.value), setPage(1))} className="w-48">
          <option value="">Stage: all</option>
          {meta.stages.map((s) => (
            <option key={s.key} value={s.key}>
              {s.name}
            </option>
          ))}
        </Select>
        <Select value={project} onChange={(e) => (setProject(e.target.value), setPage(1))} className="w-52">
          <option value="">Project: all</option>
          {meta.projects.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </Select>
        {can("manager", "team_leader") && (
          <Select value={owner} onChange={(e) => (setOwner(e.target.value), setPage(1))} className="w-52">
            <option value="">Telecaller: all</option>
            <option value="none">Unassigned</option>
            {people.map((u) => (
              <option key={u.id} value={u.id}>
                {u.name}
              </option>
            ))}
          </Select>
        )}
      </div>

      <Tabs
        value={tab}
        onChange={(k) => (setTab(k), setPage(1))}
        tabs={Object.keys(TAB_LABELS)
          .filter((k) => k !== "unassigned" || can("manager", "team_leader"))
          .map((k) => ({ key: k, label: `${TAB_LABELS[k]} ${data?.counts[k] ?? ""}` }))}
      />

      <ErrorText>{error}</ErrorText>

      {reassign && selected.size > 0 && (
        <div className="mb-3 flex items-center gap-3 rounded-lg bg-blue-50 px-4 py-2 text-sm text-blue-900">
          {selected.size} selected
          <Button onClick={() => setShowReassign(true)}>Reassign</Button>
          <button className="text-blue-700 underline" onClick={() => setSelected(new Set())}>
            Clear
          </button>
        </div>
      )}

      <div className="overflow-x-auto rounded-xl border border-line bg-white">
        <table className="w-full min-w-[900px] border-collapse">
          <thead>
            <tr>
              {reassign && (
                <th className={cx(th, "w-10")}>
                  <input type="checkbox" checked={allOnPage} onChange={toggleAll} aria-label="Select all on this page" />
                </th>
              )}
              <th className={th}>Lead</th>
              <th className={th}>Project</th>
              <th className={th}>Source</th>
              <th className={th}>Stage</th>
              <th className={th}>Intent</th>
              <th className={th}>Telecaller</th>
              <th className={th}>Last activity</th>
              <th className={th}>Next follow-up</th>
            </tr>
          </thead>
          <tbody>
            {data?.items.map((l) => {
              const due = fmtDue(l.next_followup_at);
              return (
                <tr key={l.id} className="hover:bg-slate-50">
                  {reassign && (
                    <td className={td}>
                      <input type="checkbox" checked={selected.has(l.id)} onChange={() => toggle(l.id)} aria-label={`Select ${l.name}`} />
                    </td>
                  )}
                  <td className={td}>
                    <Link href={`/leads/${l.id}`} className="font-semibold hover:text-brand">
                      {l.name}
                    </Link>
                    <div className="text-xs text-muted">{l.phone}</div>
                  </td>
                  <td className={td}>{l.project ?? "—"}</td>
                  <td className={td}>{l.source ?? "—"}</td>
                  <td className={td}>
                    <Chip className={stageColor(l.stage, meta.stages)}>{stageName(l.stage, meta.stages)}</Chip>
                  </td>
                  <td className={td}>
                    <Chip className={scoreLabel(l.score).cls}>{scoreLabel(l.score).text}</Chip>
                  </td>
                  <td className={td}>
                    {l.owner ?? <span className="text-muted">Unassigned</span>}
                    {l.sales_owner && <div className="text-xs text-muted">Sales: {l.sales_owner}</div>}
                  </td>
                  <td className={cx(td, "text-muted")}>{fmtDateTime(l.last_activity_at)}</td>
                  <td className={td}>
                    {l.next_followup_at ? <Chip className={due.late ? "bg-red-100 text-red-800" : "bg-slate-100 text-slate-700"}>{due.text}</Chip> : <span className="text-muted">—</span>}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
        {data && data.items.length === 0 && <Empty>No leads match these filters.</Empty>}
        {!data && !error && <Empty>Loading…</Empty>}
      </div>

      {data && data.total > data.page_size && (
        <div className="mt-3 flex items-center justify-between text-sm text-muted">
          <span>
            Showing {(page - 1) * data.page_size + 1}–{Math.min(page * data.page_size, data.total)} of {data.total.toLocaleString("en-IN")}
          </span>
          <div className="flex gap-2">
            <Button disabled={page <= 1} onClick={() => setPage(page - 1)}>
              ‹ Previous
            </Button>
            <span className="self-center">
              Page {page} of {pages}
            </span>
            <Button disabled={page >= pages} onClick={() => setPage(page + 1)}>
              Next ›
            </Button>
          </div>
        </div>
      )}

      {showAdd && <AddLead onClose={() => setShowAdd(false)} />}
      {showReassign && (
        <ReassignModal
          ids={[...selected]}
          onClose={() => setShowReassign(false)}
          onDone={() => {
            setShowReassign(false);
            setSelected(new Set());
            reload();
          }}
        />
      )}
    </>
  );
}

function AddLead({ onClose }: { onClose: () => void }) {
  const { meta, can, me } = useApp();
  const router = useRouter();
  const [f, setF] = useState({ name: "", phone: "", email: "", city: "", budget: "", project_id: "", source: "", remarks: "", owner_id: "" });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  const telecallers = meta.users.filter((u) => u.active && u.roles.includes("telecaller"));

  async function save(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      const body = Object.fromEntries(Object.entries(f).filter(([, v]) => v !== ""));
      const lead = await api<LeadDetail>("/leads", { body });
      router.push(`/leads/${lead.id}`);
    } catch (err) {
      setError((err as ApiError).message);
      setBusy(false);
    }
  }

  return (
    <Modal title="Add lead" onClose={onClose} wide>
      <form onSubmit={save} className="grid grid-cols-2 gap-4">
        <label>
          <Label>Name</Label>
          <Input value={f.name} onChange={set("name")} required autoFocus />
        </label>
        <label>
          <Label>Mobile number</Label>
          <Input value={f.phone} onChange={set("phone")} required inputMode="tel" placeholder="98765 43210" />
        </label>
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
        <label>
          <Label>Source</Label>
          <Input value={f.source} onChange={set("source")} placeholder="Walk-in, referral…" />
        </label>
        <label>
          <Label>Email</Label>
          <Input type="email" value={f.email} onChange={set("email")} />
        </label>
        <label>
          <Label>City / location</Label>
          <Input value={f.city} onChange={set("city")} />
        </label>
        <label>
          <Label>Budget</Label>
          <Input value={f.budget} onChange={set("budget")} placeholder="₹25–30 lakh" />
        </label>
        {can("manager", "team_leader") ? (
          <label>
            <Label>Telecaller</Label>
            <Select value={f.owner_id} onChange={set("owner_id")}>
              <option value="">Unassigned</option>
              {telecallers.map((u) => (
                <option key={u.id} value={u.id}>
                  {u.name}
                </option>
              ))}
            </Select>
          </label>
        ) : (
          <div className="self-end pb-2 text-sm text-muted">Assigned to you ({me.name})</div>
        )}
        <label className="col-span-2">
          <Label>Notes</Label>
          <Textarea rows={2} value={f.remarks} onChange={set("remarks")} />
        </label>
        <div className="col-span-2">
          <ErrorText>{error}</ErrorText>
        </div>
        <div className="col-span-2 flex justify-end gap-2">
          <Button type="button" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" disabled={busy}>
            Add lead
          </Button>
        </div>
      </form>
    </Modal>
  );
}

export function ReassignModal({ ids, onClose, onDone }: { ids: string[]; onClose: () => void; onDone: () => void }) {
  const { meta, can, me } = useApp();
  const [owner, setOwner] = useState("");
  const [sales, setSales] = useState("");
  const [error, setError] = useState("");
  const team = (id: string) => can("manager") || id === me.id || meta.users.find((u) => u.id === id)?.team_leader_id === me.id;
  const telecallers = meta.users.filter((u) => u.active && u.roles.includes("telecaller") && team(u.id));
  const salesPeople = meta.users.filter((u) => u.active && u.roles.includes("sales"));

  async function save() {
    try {
      await api("/leads/reassign", {
        body: { lead_ids: ids, owner_id: owner && owner !== "none" ? owner : null, sales_owner_id: sales || null, unassign: owner === "none" },
      });
      onDone();
    } catch (e) {
      setError((e as ApiError).message);
    }
  }

  return (
    <Modal title={`Reassign ${ids.length} lead${ids.length > 1 ? "s" : ""}`} onClose={onClose}>
      <label className="mb-4 block">
        <Label>Telecaller</Label>
        <Select value={owner} onChange={(e) => setOwner(e.target.value)}>
          <option value="">No change</option>
          {can("manager") && <option value="none">Unassigned</option>}
          {telecallers.map((u) => (
            <option key={u.id} value={u.id}>
              {u.name}
            </option>
          ))}
        </Select>
      </label>
      <label className="mb-4 block">
        <Label>Sales executive</Label>
        <Select value={sales} onChange={(e) => setSales(e.target.value)}>
          <option value="">No change</option>
          {salesPeople.map((u) => (
            <option key={u.id} value={u.id}>
              {u.name}
            </option>
          ))}
        </Select>
      </label>
      <p className="mb-4 text-xs text-muted">Open follow-ups move with the lead to the new telecaller.</p>
      <ErrorText>{error}</ErrorText>
      <div className="mt-4 flex justify-end gap-2">
        <Button onClick={onClose}>Cancel</Button>
        <Button variant="primary" onClick={save} disabled={!owner && !sales}>
          Reassign
        </Button>
      </div>
    </Modal>
  );
}
