"use client";

import Link from "next/link";
import { useState } from "react";
import { useApp } from "@/components/Shell";
import { Button, Chip, Empty, ErrorText, PageHead, Select, Tabs, cx, td, th } from "@/components/ui";
import { api, ApiError, qs, type FollowUp } from "@/lib/api";
import { useLoad } from "@/lib/useLoad";
import { fmtDue, stageColor, stageName } from "@/lib/format";

const BUCKETS: Record<string, string> = { overdue: "Overdue", today: "Today", tomorrow: "Tomorrow", week: "Next 7 days" };

export default function FollowUpsView() {
  const { meta, can } = useApp();
  const [bucket, setBucket] = useState("overdue");
  const [assignee, setAssignee] = useState("");
  const { data, error: loadError, reload: load } = useLoad<{ items: FollowUp[]; counts: Record<string, number> }>(
    `/followups${qs({ bucket, assignee_id: assignee })}`,
  );
  const [error, setError] = useState("");

  async function done(id: string) {
    try {
      await api(`/followups/${id}/done`, { method: "POST" });
      load();
    } catch (e) {
      setError((e as ApiError).message);
    }
  }

  const people = meta.users.filter((u) => u.active && u.roles.some((r) => r === "telecaller" || r === "sales"));

  return (
    <>
      <PageHead
        title="Follow-ups"
        sub="Every open lead needs a next step. Overdue items come first."
        actions={
          can("manager", "team_leader") && (
            <Select value={assignee} onChange={(e) => setAssignee(e.target.value)} className="w-52">
              <option value="">Everyone</option>
              {people.map((u) => (
                <option key={u.id} value={u.id}>
                  {u.name}
                </option>
              ))}
            </Select>
          )
        }
      />
      <Tabs value={bucket} onChange={setBucket} tabs={Object.entries(BUCKETS).map(([k, l]) => ({ key: k, label: `${l} ${data?.counts[k] ?? ""}` }))} />
      <ErrorText>{error || loadError}</ErrorText>
      <div className="overflow-x-auto rounded-xl border border-line bg-white">
        <table className="w-full min-w-[800px] border-collapse">
          <thead>
            <tr>
              <th className={th}>Due</th>
              <th className={th}>Lead</th>
              <th className={th}>Stage</th>
              <th className={th}>Assigned to</th>
              <th className={th}>Planned action</th>
              <th className={th}></th>
            </tr>
          </thead>
          <tbody>
            {data?.items.map((f) => {
              const due = fmtDue(f.due_at);
              return (
                <tr key={f.id} className="hover:bg-slate-50">
                  <td className={td}>
                    <Chip className={due.late ? "bg-red-100 text-red-800" : "bg-amber-100 text-amber-900"}>{due.text}</Chip>
                  </td>
                  <td className={td}>
                    <Link href={`/leads/${f.lead_id}`} className="font-semibold hover:text-brand">
                      {f.lead_name}
                    </Link>
                  </td>
                  <td className={td}>
                    <Chip className={stageColor(f.lead_stage, meta.stages)}>{stageName(f.lead_stage, meta.stages)}</Chip>
                  </td>
                  <td className={td}>{f.assignee ?? "—"}</td>
                  <td className={cx(td, "max-w-xs")}>{f.action}</td>
                  <td className={cx(td, "text-right")}>
                    <Button onClick={() => done(f.id)}>Mark done</Button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
        {data && data.items.length === 0 && <Empty>Nothing here. Well done.</Empty>}
      </div>
    </>
  );
}
