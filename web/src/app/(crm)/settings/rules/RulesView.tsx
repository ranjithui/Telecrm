"use client";

import { useState } from "react";
import { useApp } from "@/components/Shell";
import { Button, Card, ErrorText, Input, Label, PageHead, cx, td, th } from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { useLoad } from "@/lib/useLoad";

type Rules = {
  speed_remind_min: number;
  speed_escalate_min: number;
  speed_reassign_min: number;
  retry_hours: number[];
  max_tries: number;
  stale_qualified_days: number;
  stale_negotiation_days: number;
  work_start: string;
  work_end: string;
  work_days: number[];
};
type Targets = { dials: number; connected: number; visits: number };
type Settings = {
  rules: Rules;
  default_rules: Rules;
  points: Record<string, number>;
  default_points: Record<string, number>;
  point_names: Record<string, string>;
  targets: Targets;
  user_targets: Record<string, Targets>;
};

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

export default function RulesView() {
  const { can } = useApp();
  const { data, error: loadError, setData } = useLoad<Settings>(can("admin", "manager") ? "/settings/rules" : null);
  if (!can("admin", "manager")) return <ErrorText>Only admins and managers can see the rules.</ErrorText>;
  return (
    <>
      <PageHead title="Rules and targets" sub="The times and counts behind alerts, retries and the intent score. Only admins can change them." />
      <ErrorText>{loadError}</ErrorText>
      {data && <Editor key={JSON.stringify(data)} data={data} onSaved={setData} readOnly={!can("admin")} />}
    </>
  );
}

function Editor({ data, onSaved, readOnly }: { data: Settings; onSaved: (s: Settings) => void; readOnly: boolean }) {
  const { meta } = useApp();
  const [rules, setRules] = useState<Rules>(data.rules);
  const [retry, setRetry] = useState(data.rules.retry_hours.join(", "));
  const [points, setPoints] = useState(data.points);
  const [targets, setTargets] = useState(data.targets);
  const [userTargets, setUserTargets] = useState<Record<string, Targets | null>>(data.user_targets);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState("");
  const callers = meta.users.filter((u) => u.active && u.roles.includes("telecaller"));

  const num = (k: keyof Rules) => (
    <Input
      type="number"
      min={1}
      value={String(rules[k])}
      disabled={readOnly}
      onChange={(e) => setRules({ ...rules, [k]: Number(e.target.value) })}
      className="w-24"
    />
  );

  async function save() {
    setError("");
    setSaved("");
    const hours = retry
      .split(/[ ,]+/)
      .filter(Boolean)
      .map(Number);
    if (hours.some((h) => !Number.isFinite(h) || h <= 0)) return setError("Retry times must be whole hours, separated by commas.");
    try {
      const r = await api<Settings>("/settings/rules", {
        method: "PATCH",
        body: { rules: { ...rules, retry_hours: hours }, points, targets, user_targets: userTargets },
      });
      onSaved(r);
      setSaved("Saved. New times apply from the next check, within a minute.");
    } catch (e) {
      setError((e as ApiError).message);
    }
  }

  return (
    <div className="flex max-w-4xl flex-col gap-4">
      <Card title="Speed to call">
        <div className="flex flex-wrap items-center gap-x-6 gap-y-3 text-sm">
          <span className="flex items-center gap-2">Remind the telecaller after {num("speed_remind_min")} min</span>
          <span className="flex items-center gap-2">alert the team leader after {num("speed_escalate_min")} min</span>
          <span className="flex items-center gap-2">reassign after {num("speed_reassign_min")} min</span>
        </div>
        <p className="mt-2 text-xs text-muted">Counted in working minutes from when the lead was given to the telecaller. Only leads given out in the last 3 days are moved.</p>
      </Card>

      <Card title="Retries when not answered">
        <div className="flex flex-wrap items-end gap-6 text-sm">
          <label>
            <Label hint="(hours after each unanswered call)">Retry after</Label>
            <Input value={retry} disabled={readOnly} onChange={(e) => setRetry(e.target.value)} className="w-64" />
          </label>
          <label>
            <Label hint="(then the lead moves to Nurture)">Most tries</Label>
            {num("max_tries")}
          </label>
        </div>
        <p className="mt-2 text-xs text-muted">Default 2, 24, 72, 120, 168: after 2 hours, next day, day 3, day 5 and day 7. A retry that falls outside working hours moves to the next working morning.</p>
      </Card>

      <Card title="Stale deals and working hours">
        <div className="flex flex-wrap items-end gap-6 text-sm">
          <label>
            <Label hint="(days without activity)">Qualified</Label>
            {num("stale_qualified_days")}
          </label>
          <label>
            <Label hint="(days without activity)">Negotiation</Label>
            {num("stale_negotiation_days")}
          </label>
          <label>
            <Label>Work starts</Label>
            <Input type="time" value={rules.work_start} disabled={readOnly} onChange={(e) => setRules({ ...rules, work_start: e.target.value })} className="w-32" />
          </label>
          <label>
            <Label>Work ends</Label>
            <Input type="time" value={rules.work_end} disabled={readOnly} onChange={(e) => setRules({ ...rules, work_end: e.target.value })} className="w-32" />
          </label>
        </div>
        <div className="mt-3 flex flex-wrap gap-2">
          {DAYS.map((d, i) => {
            const on = rules.work_days.includes(i);
            return (
              <button
                key={d}
                disabled={readOnly}
                onClick={() => setRules({ ...rules, work_days: on ? rules.work_days.filter((x) => x !== i) : [...rules.work_days, i] })}
                className={cx("rounded-full border px-3 py-1 text-sm", on ? "border-brand bg-brand text-white" : "border-slate-300 bg-white")}
              >
                {d}
              </button>
            );
          })}
        </div>
        <p className="mt-2 text-xs text-muted">India time. Alerts are only sent during working hours.</p>
      </Card>

      <Card title="Buying intent score points">
        <table className="w-full border-collapse">
          <thead>
            <tr>
              <th className={th}>Signal</th>
              <th className={th}>Points</th>
              <th className={th}>Default</th>
            </tr>
          </thead>
          <tbody>
            {Object.keys(data.default_points).map((k) => (
              <tr key={k}>
                <td className={td}>{data.point_names[k] ?? k}</td>
                <td className={td}>
                  <Input type="number" value={String(points[k])} disabled={readOnly} onChange={(e) => setPoints({ ...points, [k]: Number(e.target.value) })} className="w-24" />
                </td>
                <td className={cx(td, "text-muted")}>{data.default_points[k]}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="mt-2 text-xs text-muted">Hot is 70 and above, Warm 40–69, Cold below 40. “Not interested” always sets the score to 0.</p>
      </Card>

      <Card title="Daily targets">
        <table className="w-full border-collapse">
          <thead>
            <tr>
              <th className={th}>Who</th>
              <th className={th}>Dials</th>
              <th className={th}>Connected</th>
              <th className={th}>Site visits</th>
              <th className={th}></th>
            </tr>
          </thead>
          <tbody>
            <TargetRow name="Everyone (default)" t={targets} readOnly={readOnly} onChange={setTargets} />
            {callers.map((u) => {
              const own = userTargets[u.id];
              return own ? (
                <TargetRow
                  key={u.id}
                  name={u.name}
                  t={own}
                  readOnly={readOnly}
                  onChange={(t) => setUserTargets({ ...userTargets, [u.id]: t })}
                  onReset={() => setUserTargets({ ...userTargets, [u.id]: null })}
                />
              ) : (
                <tr key={u.id}>
                  <td className={td}>{u.name}</td>
                  <td className={cx(td, "text-muted")} colSpan={3}>
                    Uses the default
                  </td>
                  <td className={td}>
                    {!readOnly && (
                      <button className="text-sm text-brand" onClick={() => setUserTargets({ ...userTargets, [u.id]: { ...targets } })}>
                        Set own targets
                      </button>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </Card>

      {!readOnly && (
        <div className="flex items-center gap-3">
          <Button variant="primary" onClick={save}>
            Save rules and targets
          </Button>
          {saved && <span className="text-sm text-green-700">{saved}</span>}
        </div>
      )}
      <ErrorText>{error}</ErrorText>
    </div>
  );
}

function TargetRow({ name, t, readOnly, onChange, onReset }: { name: string; t: Targets; readOnly: boolean; onChange: (t: Targets) => void; onReset?: () => void }) {
  const cell = (k: keyof Targets) => (
    <td className={td}>
      <Input type="number" min={0} value={String(t[k])} disabled={readOnly} onChange={(e) => onChange({ ...t, [k]: Number(e.target.value) })} className="w-24" />
    </td>
  );
  return (
    <tr>
      <td className={cx(td, "font-medium")}>{name}</td>
      {cell("dials")}
      {cell("connected")}
      {cell("visits")}
      <td className={td}>
        {onReset && !readOnly && (
          <button className="text-sm text-muted hover:text-ink" onClick={onReset}>
            Use default
          </button>
        )}
      </td>
    </tr>
  );
}
