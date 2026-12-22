"use client";

import Link from "next/link";
import { useState } from "react";
import { useApp } from "@/components/Shell";
import { Button, Card, Chip, ErrorText, Input, Label, PageHead, Select, cx, td, th } from "@/components/ui";
import { api, ApiError } from "@/lib/api";

type Preview = {
  id: string;
  filename: string;
  row_count: number;
  headers: string[];
  sample: string[][];
  mapping: Record<string, number | null>;
  fields: { key: string; label: string; required: boolean }[];
};
type Check = {
  total_rows: number;
  ready: number;
  existing_updated: number;
  returning: number;
  duplicates_in_file: number;
  invalid: number;
  invalid_rows: { row: number; phone: string; name: string }[];
  unknown_projects: string[];
};
type Result = Check & { created: number; assigned: Record<string, number> };

const STEPS = ["Upload file", "Match columns", "Check and assign", "Done"];

export default function ImportView() {
  const { meta, can } = useApp();
  const [step, setStep] = useState(0);
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [mapping, setMapping] = useState<Record<string, number | null>>({});
  const [projectId, setProjectId] = useState("");
  const [source, setSource] = useState("");
  const [check, setCheck] = useState<Check | null>(null);
  const [mode, setMode] = useState("round_robin");
  const telecallers = meta.users.filter((u) => u.active && u.roles.includes("telecaller"));
  const [picked, setPicked] = useState<string[]>(telecallers.map((u) => u.id));
  const [one, setOne] = useState(telecallers[0]?.id ?? "");
  const [result, setResult] = useState<Result | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  if (!can("manager")) return <ErrorText>Only managers can import leads.</ErrorText>;

  async function run<T>(fn: () => Promise<T>): Promise<T | undefined> {
    setBusy(true);
    setError("");
    try {
      return await fn();
    } catch (e) {
      setError((e as ApiError).message);
    } finally {
      setBusy(false);
    }
  }

  async function upload() {
    if (!file) return;
    const form = new FormData();
    form.append("file", file);
    const p = await run(() => api<Preview>("/imports", { form }));
    if (p) {
      setPreview(p);
      setMapping(p.mapping);
      setStep(1);
    }
  }

  const options = () => ({
    mapping,
    project_id: projectId || null,
    source: source || null,
    assign_mode: mode,
    user_ids: mode === "one_person" ? [one] : mode === "round_robin" ? picked : [],
  });

  async function doCheck() {
    const c = await run(() => api<Check>(`/imports/${preview!.id}/check`, { body: options() }));
    if (c) {
      setCheck(c);
      setStep(2);
    }
  }

  async function commit() {
    const r = await run(() => api<Result>(`/imports/${preview!.id}/commit`, { body: options() }));
    if (r) {
      setResult(r);
      setStep(3);
    }
  }

  const toImport = check ? check.ready + check.returning : 0;

  return (
    <>
      <div className="mb-1 text-sm text-muted">
        <Link href="/leads" className="hover:text-brand">
          Leads
        </Link>{" "}
        › Import
      </div>
      <PageHead title="Import leads" sub={preview ? `File: ${preview.filename} · ${preview.row_count} rows` : "Excel (.xlsx) or CSV, up to 20,000 rows"} />

      <div className="mb-5 flex items-center gap-3 rounded-xl border border-line bg-white px-5 py-4">
        {STEPS.map((s, i) => (
          <div key={s} className="flex flex-1 items-center gap-3 last:flex-none">
            <span
              className={cx(
                "flex h-7 w-7 items-center justify-center rounded-full text-sm font-bold",
                i < step ? "bg-green-600 text-white" : i === step ? "bg-brand text-white" : "bg-slate-100 text-muted",
              )}
            >
              {i < step ? "✓" : i + 1}
            </span>
            <span className={cx("text-sm font-medium whitespace-nowrap", i === step ? "text-ink" : "text-muted")}>{s}</span>
            {i < STEPS.length - 1 && <span className="h-px flex-1 bg-line" />}
          </div>
        ))}
      </div>

      <ErrorText>{error}</ErrorText>

      {step === 0 && (
        <Card title="Choose a file" className="mt-4 max-w-xl">
          <p className="mb-4 text-sm text-muted">The first row must have column names. A phone number column is required.</p>
          <label
            onDragOver={(e) => e.preventDefault()}
            onDrop={(e) => {
              e.preventDefault();
              const f = e.dataTransfer.files?.[0];
              if (f) setFile(f);
            }}
            className="mb-4 flex cursor-pointer flex-col items-center gap-2 rounded-lg border-2 border-dashed border-line px-4 py-8 text-center hover:border-blue-400 hover:bg-blue-50/40"
          >
            <span className="rounded-md bg-blue-600 px-4 py-2 text-sm font-medium text-white">Choose file</span>
            <span className="text-sm text-muted">{file ? `Selected: ${file.name}` : "or drop a .csv or .xlsx file here"}</span>
            <input
              type="file"
              accept=".xlsx,.csv,text/csv,application/vnd.ms-excel,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
              onChange={(e) => setFile(e.target.files?.[0] ?? null)}
              className="sr-only"
            />
          </label>
          <Button variant="primary" disabled={!file || busy} onClick={upload}>
            {busy ? "Reading…" : "Upload"}
          </Button>
        </Card>
      )}

      {step === 1 && preview && (
        <div className="mt-4 grid grid-cols-1 gap-4 xl:grid-cols-[1fr_340px]">
          <Card title="Match your columns to CRM fields">
            <table className="w-full border-collapse">
              <thead>
                <tr>
                  <th className={th}>CRM field</th>
                  <th className={th}>Column in your file</th>
                  <th className={th}>Sample value</th>
                </tr>
              </thead>
              <tbody>
                {preview.fields.map((f) => {
                  const col = mapping[f.key];
                  return (
                    <tr key={f.key}>
                      <td className={cx(td, "font-semibold")}>
                        {f.label}
                        {f.required && <span className="text-red-600"> *</span>}
                      </td>
                      <td className={td}>
                        <Select
                          value={col ?? ""}
                          onChange={(e) => setMapping({ ...mapping, [f.key]: e.target.value === "" ? null : Number(e.target.value) })}
                          className="w-56"
                        >
                          <option value="">Don&apos;t import</option>
                          {preview.headers.map((h, i) => (
                            <option key={i} value={i}>
                              {h}
                            </option>
                          ))}
                        </Select>
                      </td>
                      <td className={cx(td, "text-muted")}>{col != null ? preview.sample[0]?.[col] || "—" : "—"}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </Card>
          <Card title="For all rows">
            <label className="mb-4 block">
              <Label hint="(when the file has no project column)">Project</Label>
              <Select value={projectId} onChange={(e) => setProjectId(e.target.value)}>
                <option value="">—</option>
                {meta.projects.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </Select>
            </label>
            <label className="mb-5 block">
              <Label hint="(when the file has no source column)">Source</Label>
              <Input value={source} onChange={(e) => setSource(e.target.value)} placeholder="Facebook ads, 99acres, Expo…" />
            </label>
            <div className="flex gap-2">
              <Button onClick={() => setStep(0)}>Back</Button>
              <Button variant="primary" onClick={doCheck} disabled={busy || mapping.phone == null}>
                Check file
              </Button>
            </div>
          </Card>
        </div>
      )}

      {step === 2 && check && (
        <div className="mt-4 grid grid-cols-1 gap-4 xl:grid-cols-2">
          <Card title="File check">
            <div className="flex flex-col gap-2 text-sm">
              <Stat tone="green" label="New leads ready to import" n={check.ready} />
              <Stat tone="amber" label="Returning leads (lost or nurture, reopened as New)" n={check.returning} />
              <Stat tone="blue" label="Already open leads (marked as enquired again)" n={check.existing_updated} />
              <Stat tone="slate" label="Repeated numbers in the file (skipped)" n={check.duplicates_in_file} />
              <Stat tone="red" label="Invalid phone numbers (skipped)" n={check.invalid} />
            </div>
            {check.invalid_rows.length > 0 && (
              <details className="mt-3 text-sm">
                <summary className="cursor-pointer text-brand">See invalid rows</summary>
                <ul className="mt-2 max-h-48 overflow-y-auto text-muted">
                  {check.invalid_rows.map((r) => (
                    <li key={r.row}>
                      Row {r.row}: {r.name || "—"} · “{r.phone || "empty"}”
                    </li>
                  ))}
                </ul>
              </details>
            )}
            {check.unknown_projects.length > 0 && (
              <p className="mt-3 rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-900">
                Unknown project names (default project used): {check.unknown_projects.join(", ")}. Add them under Settings › Projects to match next time.
              </p>
            )}
          </Card>
          <Card title="Assign to telecallers">
            <div className="mb-3 flex flex-wrap gap-2">
              {[
                ["round_robin", "Round-robin"],
                ["one_person", "One person"],
                ["unassigned", "Leave unassigned"],
              ].map(([k, l]) => (
                <button key={k} onClick={() => setMode(k)} className={cx("rounded-full border px-3 py-1.5 text-sm font-medium", mode === k ? "border-brand bg-brand text-white" : "border-slate-300")}>
                  {l}
                </button>
              ))}
            </div>
            {mode === "round_robin" && (
              <div className="mb-4 flex flex-col gap-1.5 text-sm">
                {telecallers.map((u) => (
                  <label key={u.id} className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      checked={picked.includes(u.id)}
                      onChange={(e) => setPicked(e.target.checked ? [...picked, u.id] : picked.filter((x) => x !== u.id))}
                    />
                    {u.name}
                  </label>
                ))}
                <span className="text-xs text-muted">Leads are shared in turn, carrying on from the last import. Returning leads go back to their earlier telecaller.</span>
              </div>
            )}
            {mode === "one_person" && (
              <Select value={one} onChange={(e) => setOne(e.target.value)} className="mb-4">
                {telecallers.map((u) => (
                  <option key={u.id} value={u.id}>
                    {u.name}
                  </option>
                ))}
              </Select>
            )}
            {telecallers.length === 0 && mode !== "unassigned" && <ErrorText>Add telecallers under Settings › Users first.</ErrorText>}
            <div className="flex gap-2">
              <Button onClick={() => setStep(1)}>Back</Button>
              <Button variant="primary" onClick={commit} disabled={busy || (toImport === 0 && check.existing_updated === 0) || (mode === "round_robin" && picked.length === 0)}>
                {busy ? "Importing…" : `Import ${toImport} lead${toImport === 1 ? "" : "s"}`}
              </Button>
            </div>
          </Card>
        </div>
      )}

      {step === 3 && result && (
        <Card title="Import finished" className="mt-4 max-w-xl">
          <p className="mb-3 text-sm">
            {result.created} new leads created, {result.returning} returning leads reopened, {result.existing_updated} existing leads updated.
          </p>
          {Object.keys(result.assigned).length > 0 && (
            <div className="mb-4 flex flex-wrap gap-2">
              {Object.entries(result.assigned).map(([name, n]) => (
                <Chip key={name} className="bg-blue-100 text-blue-800">
                  {name}: {n}
                </Chip>
              ))}
            </div>
          )}
          <Link href="/leads" className="inline-flex h-9 items-center rounded-lg bg-brand px-3.5 text-sm font-semibold text-white">
            Go to leads
          </Link>
        </Card>
      )}
    </>
  );
}

function Stat({ label, n, tone }: { label: string; n: number; tone: string }) {
  const tones: Record<string, string> = {
    green: "bg-green-50 text-green-900",
    amber: "bg-amber-50 text-amber-900",
    blue: "bg-blue-50 text-blue-900",
    slate: "bg-slate-50 text-slate-700",
    red: "bg-red-50 text-red-900",
  };
  return (
    <div className={cx("flex justify-between rounded-lg px-3 py-2", tones[tone])}>
      <span>{label}</span>
      <b>{n}</b>
    </div>
  );
}
