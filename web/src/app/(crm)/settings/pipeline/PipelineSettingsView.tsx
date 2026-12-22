"use client";

import { useState } from "react";
import { useApp } from "@/components/Shell";
import { Button, Card, Chip, ErrorText, Input, PageHead, Textarea, td, th } from "@/components/ui";
import { api, ApiError, type Outcome, type Stage } from "@/lib/api";
import { useLoad } from "@/lib/useLoad";

export default function PipelineSettingsView() {
  const { can, meta, reloadMeta, me } = useApp();
  const [companyName, setCompanyName] = useState(me.company_name);
  const { data, error: loadError, reload: load } = useLoad<Outcome[]>(can("admin") ? "/settings/outcomes" : null);
  const outcomes = data ?? [];
  const [newOutcome, setNewOutcome] = useState("");
  const [reasons, setReasons] = useState(meta.lost_reasons.join("\n"));
  const [mask, setMask] = useState(meta.mask_phones_for_telecallers);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState("");

  if (!can("admin")) return <ErrorText>Only admins can change stages and outcomes.</ErrorText>;

  async function call(fn: () => Promise<unknown>, msg: string) {
    setError("");
    setSaved("");
    try {
      await fn();
      load();
      await reloadMeta();
      setSaved(msg);
    } catch (e) {
      setError((e as ApiError).message);
    }
  }

  const patchStage = (s: Stage, body: Partial<Stage>) => call(() => api(`/settings/stages/${s.key}`, { method: "PATCH", body }), `Saved ${s.name}.`);
  const patchOutcome = (o: Outcome, body: Partial<Outcome>) => call(() => api(`/settings/outcomes/${o.key}`, { method: "PATCH", body }), `Saved ${o.name}.`);

  return (
    <>
      <PageHead title="Stages and outcomes" sub="Names can change; the meaning of each stage stays fixed so rules keep working." />
      {(error || loadError) && <div className="mb-4"><ErrorText>{error || loadError}</ErrorText></div>}
      {saved && <p className="mb-4 rounded-lg bg-green-50 px-3 py-2 text-sm text-green-900">{saved}</p>}
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
        <Card title="Pipeline stages">
          <table className="w-full border-collapse">
            <thead>
              <tr>
                <th className={th}>Name</th>
                <th className={th}>Type</th>
                <th className={th}>Win chance %</th>
              </tr>
            </thead>
            <tbody>
              {meta.stages.map((s) => (
                <tr key={s.key}>
                  <td className={td}>
                    <Input defaultValue={s.name} onBlur={(e) => e.target.value.trim() && e.target.value !== s.name && patchStage(s, { name: e.target.value.trim() })} />
                  </td>
                  <td className={td}>
                    <Chip>{s.kind === "open" ? (s.sales_only ? "Open · sales team" : "Open") : s.kind}</Chip>
                  </td>
                  <td className={td}>
                    <Input
                      type="number"
                      min={0}
                      max={100}
                      defaultValue={s.probability}
                      className="w-24"
                      onBlur={(e) => Number(e.target.value) !== s.probability && patchStage(s, { probability: Number(e.target.value) })}
                    />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>

        <div className="flex flex-col gap-4">
          <Card title="Call outcomes">
            <table className="w-full border-collapse">
              <thead>
                <tr>
                  <th className={th}>Name</th>
                  <th className={th}>Needs follow-up</th>
                  <th className={th}>In use</th>
                </tr>
              </thead>
              <tbody>
                {outcomes.map((o) => (
                  <tr key={o.key}>
                    <td className={td}>
                      <Input defaultValue={o.name} onBlur={(e) => e.target.value.trim() && e.target.value !== o.name && patchOutcome(o, { name: e.target.value.trim() })} />
                    </td>
                    <td className={td}>
                      <input type="checkbox" checked={o.needs_followup} onChange={(e) => patchOutcome(o, { needs_followup: e.target.checked })} />
                    </td>
                    <td className={td}>
                      <input type="checkbox" checked={o.active} onChange={(e) => patchOutcome(o, { active: e.target.checked })} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <div className="mt-3 flex gap-2">
              <Input placeholder="New outcome, e.g. Asked for brochure" value={newOutcome} onChange={(e) => setNewOutcome(e.target.value)} />
              <Button
                disabled={!newOutcome.trim()}
                onClick={() => call(() => api("/settings/outcomes", { body: { name: newOutcome } }), "Outcome added.").then(() => setNewOutcome(""))}
              >
                Add
              </Button>
            </div>
          </Card>

          <Card title="Company name">
            <div className="flex gap-2">
              <Input value={companyName} onChange={(e) => setCompanyName(e.target.value)} />
              <Button
                disabled={!companyName.trim() || companyName === me.company_name}
                onClick={() => call(() => api("/settings/company", { method: "PATCH", body: { name: companyName } }), "Company name saved. It shows in the sidebar after a reload.")}
              >
                Save
              </Button>
            </div>
          </Card>

          <Card title="Lost reasons">
            <Textarea rows={7} value={reasons} onChange={(e) => setReasons(e.target.value)} />
            <p className="mt-1 mb-3 text-xs text-muted">One reason per line.</p>
            <Button onClick={() => call(() => api("/settings/company", { method: "PATCH", body: { lost_reasons: reasons.split("\n") } }), "Lost reasons saved.")}>
              Save lost reasons
            </Button>
          </Card>

          <Card title="Privacy">
            <label className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={mask}
                onChange={(e) => {
                  setMask(e.target.checked);
                  call(() => api("/settings/company", { method: "PATCH", body: { mask_phones_for_telecallers: e.target.checked } }), "Privacy setting saved.");
                }}
              />
              Hide full phone numbers from telecallers (shown as 98xxx xx210)
            </label>
          </Card>
        </div>
      </div>
    </>
  );
}
