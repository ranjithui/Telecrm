"use client";

import { useState } from "react";
import { useApp } from "@/components/Shell";
import { Button, Card, Chip, Empty, ErrorText, Input, Label, Modal, PageHead, Select, cx, td, th } from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { fmtDateTime } from "@/lib/format";
import { sheetScript } from "@/lib/sheetScript";
import { useLoad } from "@/lib/useLoad";

type Source = {
  id: string;
  name: string;
  key_hint: string;
  source_label: string;
  project_id: string | null;
  assign_mode: "round_robin" | "unassigned";
  user_ids: string[];
  active: boolean;
  created_at: string;
  last_used_at: string | null;
  created_count: number;
  repeat_count: number;
  invalid_count: number;
  key: string | null;
};

type Assign = "all" | "chosen" | "unassigned";

export default function SheetsView() {
  const { can, meta } = useApp();
  const { data, error: loadError, reload } = useLoad<Source[]>("/lead-sources");
  const sources = data ?? [];
  const telecallers = meta.users.filter((u) => u.active && u.roles.includes("telecaller"));
  const projectName = (id: string | null) => meta.projects.find((p) => p.id === id)?.name;

  const [name, setName] = useState("");
  const [label, setLabel] = useState("Facebook");
  const [projectId, setProjectId] = useState("");
  const [assign, setAssign] = useState<Assign>("all");
  const [chosen, setChosen] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [setup, setSetup] = useState<Source | null>(null);

  if (!can("admin", "manager")) return <ErrorText>Only admins and managers can connect Google Sheets.</ErrorText>;

  async function create() {
    setError("");
    setBusy(true);
    try {
      const s = await api<Source>("/lead-sources", {
        method: "POST",
        body: {
          name: name.trim(),
          source_label: label.trim(),
          project_id: projectId || null,
          assign_mode: assign === "unassigned" ? "unassigned" : "round_robin",
          user_ids: assign === "chosen" ? chosen : [],
        },
      });
      setName("");
      setChosen([]);
      setSetup(s);
      reload();
    } catch (e) {
      setError((e as ApiError).message);
    }
    setBusy(false);
  }

  async function act(s: Source, what: "pause" | "resume" | "key" | "delete") {
    setError("");
    try {
      if (what === "key") {
        if (!confirm(`Make a new key for "${s.name}"? The script in the sheet stops working until you paste the new script.`)) return;
        setSetup(await api<Source>(`/lead-sources/${s.id}/new-key`, { method: "POST" }));
      } else if (what === "delete") {
        if (!confirm(`Remove "${s.name}"? Leads already added stay in the CRM; the sheet stops sending.`)) return;
        await api(`/lead-sources/${s.id}`, { method: "DELETE" });
      } else {
        await api(`/lead-sources/${s.id}`, { method: "PATCH", body: { active: what === "resume" } });
      }
      reload();
    } catch (e) {
      setError((e as ApiError).message);
    }
  }

  function assignText(s: Source) {
    if (s.assign_mode === "unassigned") return "Not assigned";
    if (!s.user_ids.length) return "All telecallers in turn";
    return meta.users.filter((u) => s.user_ids.includes(u.id)).map((u) => u.name).join(", ") || "Chosen telecallers";
  }

  const ready = name.trim() && label.trim() && (assign !== "chosen" || chosen.length > 0);

  return (
    <>
      <PageHead title="Google Sheets" sub="New rows in a connected Google Sheet become leads in the CRM within about a minute, and are assigned straight away." />

      <Card className="mb-4 max-w-3xl" title="Connect a sheet">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div>
            <Label hint="So you can tell connections apart">Connection name</Label>
            <Input placeholder="e.g. Facebook leads – Green Valley" value={name} onChange={(e) => setName(e.target.value)} />
          </div>
          <div>
            <Label hint="Used when the sheet has no Source column">Lead source</Label>
            <Input value={label} onChange={(e) => setLabel(e.target.value)} />
          </div>
          <div>
            <Label hint="Used when the sheet has no Project column">Project</Label>
            <Select value={projectId} onChange={(e) => setProjectId(e.target.value)}>
              <option value="">—</option>
              {meta.projects.filter((p) => p.active).map((p) => (
                <option key={p.id} value={p.id}>{p.name}</option>
              ))}
            </Select>
          </div>
          <div>
            <Label>Assign new leads to</Label>
            <Select value={assign} onChange={(e) => setAssign(e.target.value as Assign)}>
              <option value="all">All telecallers, in turn</option>
              <option value="chosen">Chosen telecallers, in turn</option>
              <option value="unassigned">Nobody (assign by hand)</option>
            </Select>
          </div>
        </div>
        {assign === "chosen" && (
          <div className="mt-3 flex flex-wrap gap-2">
            {telecallers.map((u) => (
              <label key={u.id} className={cx("flex cursor-pointer items-center gap-1.5 rounded-lg border px-3 py-1.5 text-sm", chosen.includes(u.id) ? "border-blue-400 bg-blue-50" : "border-line")}>
                <input type="checkbox" checked={chosen.includes(u.id)} onChange={(e) => setChosen(e.target.checked ? [...chosen, u.id] : chosen.filter((x) => x !== u.id))} />
                {u.name}
              </label>
            ))}
          </div>
        )}
        <div className="mt-4">
          <Button variant="primary" disabled={!ready || busy} onClick={create}>
            {busy ? "Creating…" : "Create and get the script"}
          </Button>
        </div>
      </Card>

      <ErrorText>{error || loadError}</ErrorText>

      {sources.length === 0 ? (
        data && <Empty>No sheets connected yet.</Empty>
      ) : (
        <div className="overflow-x-auto rounded-xl border border-line bg-white">
          <table className="w-full border-collapse">
            <thead>
              <tr>
                <th className={th}>Connection</th>
                <th className={th}>Source · project</th>
                <th className={th}>Assigns to</th>
                <th className={th}>Leads added</th>
                <th className={th}>Last row received</th>
                <th className={th}>Status</th>
                <th className={th}></th>
              </tr>
            </thead>
            <tbody>
              {sources.map((s) => (
                <tr key={s.id}>
                  <td className={td}>
                    <div className="font-semibold">{s.name}</div>
                    <div className="text-xs text-muted">Key {s.key_hint}</div>
                  </td>
                  <td className={td}>{[s.source_label, projectName(s.project_id)].filter(Boolean).join(" · ")}</td>
                  <td className={td}>{assignText(s)}</td>
                  <td className={td}>
                    <span className="font-semibold">{s.created_count}</span>
                    <div className="text-xs text-muted">
                      {s.repeat_count} repeat · {s.invalid_count} bad number
                    </div>
                  </td>
                  <td className={td}>{s.last_used_at ? fmtDateTime(s.last_used_at) : <span className="text-muted">Nothing yet</span>}</td>
                  <td className={td}>{s.active ? <Chip className="bg-green-100 text-green-800">On</Chip> : <Chip>Paused</Chip>}</td>
                  <td className={cx(td, "text-right whitespace-nowrap")}>
                    <Button onClick={() => act(s, s.active ? "pause" : "resume")}>{s.active ? "Pause" : "Resume"}</Button>{" "}
                    <Button onClick={() => act(s, "key")}>New key</Button>{" "}
                    <Button variant="danger" onClick={() => act(s, "delete")}>Remove</Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {setup?.key && <SetupModal source={setup} onClose={() => setSetup(null)} />}
    </>
  );
}

function SetupModal({ source, onClose }: { source: Source; onClose: () => void }) {
  const url = `${window.location.origin}/api/intake/sheet`;
  const code = sheetScript(source.name, url, source.key!);
  const [copied, setCopied] = useState(false);

  async function copy() {
    await navigator.clipboard.writeText(code);
    setCopied(true);
  }

  return (
    <Modal title={`Set up "${source.name}"`} onClose={onClose} wide>
      <p className="mb-3 rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-800">
        This script holds a secret key and is shown only now. Copy it before you close this window. If you lose it, use <b>New key</b>.
      </p>
      <ol className="mb-4 list-decimal space-y-1.5 pl-5 text-sm">
        <li>Open your Google Sheet. Row 1 must have column names, and one column must be called <b>Phone</b> or <b>Mobile</b> (Facebook&apos;s <i>phone_number</i> also works).</li>
        <li>Click <b>Extensions › Apps Script</b>.</li>
        <li>Delete everything in the editor, paste the script, and click <b>Save</b> (the disk icon).</li>
        <li>Go back to the sheet and reload the page. A <b>CUG CRM</b> menu appears next to Help.</li>
        <li>If the sheet already has old rows you don&apos;t want sent, click <b>CUG CRM › Skip rows already in the sheet</b>.</li>
        <li>
          Click <b>CUG CRM › Turn on automatic sending</b>. The first time, Google asks for permission: choose your account, click <b>Advanced › Go to … (unsafe)</b>, then <b>Allow</b>. This is normal for your own script.
        </li>
        <li>A <b>CRM status</b> column fills in for each row: ✓ added and to whom, or ✗ and why. To send a row again, clear its status cell.</li>
      </ol>
      <div className="mb-2 flex items-center justify-between">
        <span className="text-sm font-semibold">Script</span>
        <Button variant="primary" onClick={copy}>{copied ? "Copied ✓" : "Copy script"}</Button>
      </div>
      <pre className="max-h-72 overflow-auto rounded-lg bg-slate-900 p-3 text-xs leading-relaxed text-slate-100">{code}</pre>
      <div className="mt-4 text-right">
        <Button onClick={onClose}>Done</Button>
      </div>
    </Modal>
  );
}
