"use client";

import { useState } from "react";
import { useApp } from "@/components/Shell";
import { Button, Chip, ErrorText, PageHead, Select, cx, td, th } from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { fmtDateTime } from "@/lib/format";
import { useLoad } from "@/lib/useLoad";

type Device = {
  id: string;
  user: string;
  model: string | null;
  android: string | null;
  app_version: string | null;
  status: "pending" | "approved" | "revoked";
  sim_type: "cug" | "normal";
  ownership: "company" | "personal";
  work_sim_label: string | null;
  health_at: string | null;
  health_problem: string | null;
  last_seen_at: string | null;
  created_at: string;
  calls_today: number;
};

const STATUS: Record<string, { label: string; cls: string }> = {
  pending: { label: "Waiting for approval", cls: "bg-amber-100 text-amber-900" },
  approved: { label: "Approved", cls: "bg-green-100 text-green-800" },
  revoked: { label: "Removed", cls: "bg-slate-100 text-slate-600" },
};

export default function PhonesView() {
  const { can } = useApp();
  const { data, error: loadError, reload } = useLoad<Device[]>(can("admin", "manager") ? "/devices" : null);
  const [error, setError] = useState("");
  const admin = can("admin");

  if (!can("admin", "manager")) return <ErrorText>Only admins and managers can see phones.</ErrorText>;

  async function patch(d: Device, body: Partial<Pick<Device, "status" | "sim_type" | "ownership">>, confirmText?: string) {
    if (confirmText && !confirm(confirmText)) return;
    try {
      await api(`/devices/${d.id}`, { method: "PATCH", body });
      setError("");
      reload();
    } catch (e) {
      setError((e as ApiError).message);
    }
  }

  const pending = data?.filter((d) => d.status === "pending").length ?? 0;
  const problems = data?.filter((d) => d.health_problem).length ?? 0;

  return (
    <>
      <PageHead
        title="Phones"
        sub={
          <>
            Telecallers sign in on the app once; the phone then waits here until an admin approves it. A removed phone can no longer send calls or see leads.
            {pending > 0 && <b className="ml-1 text-amber-800">{pending} waiting for approval.</b>}
            {problems > 0 && <b className="ml-1 text-red-700">{problems} with a logging problem.</b>}
          </>
        }
      />
      <ErrorText>{error || loadError}</ErrorText>
      <div className="overflow-x-auto rounded-xl border border-line bg-white">
        <table className="w-full min-w-[1050px] border-collapse">
          <thead>
            <tr>
              <th className={th}>Person and phone</th>
              <th className={th}>Status</th>
              <th className={th}>Work SIM</th>
              <th className={th}>SIM type</th>
              <th className={th}>Phone owned by</th>
              <th className={th}>Call logging</th>
              <th className={th}>Calls today</th>
              <th className={th}></th>
            </tr>
          </thead>
          <tbody>
            {data?.map((d) => (
              <tr key={d.id} className={cx(d.status === "revoked" && "opacity-60")}>
                <td className={td}>
                  <div className="font-semibold">{d.user}</div>
                  <div className="text-xs text-muted">
                    {d.model ?? "Unknown phone"}
                    {d.android && ` · Android ${d.android}`}
                    {d.app_version && ` · app ${d.app_version}`}
                  </div>
                  <div className="text-xs text-muted">Last seen {d.last_seen_at ? fmtDateTime(d.last_seen_at) : "never"}</div>
                </td>
                <td className={td}>
                  <Chip className={STATUS[d.status].cls}>{STATUS[d.status].label}</Chip>
                </td>
                <td className={td}>{d.work_sim_label ?? <span className="text-amber-700">Not chosen yet</span>}</td>
                <td className={td}>
                  {admin ? (
                    <Select value={d.sim_type} onChange={(e) => patch(d, { sim_type: e.target.value as Device["sim_type"] })} className="w-28">
                      <option value="cug">CUG</option>
                      <option value="normal">Normal</option>
                    </Select>
                  ) : d.sim_type === "cug" ? "CUG" : "Normal"}
                </td>
                <td className={td}>
                  {admin ? (
                    <Select value={d.ownership} onChange={(e) => patch(d, { ownership: e.target.value as Device["ownership"] })} className="w-32">
                      <option value="company">Company</option>
                      <option value="personal">Personal</option>
                    </Select>
                  ) : d.ownership === "company" ? "Company" : "Personal"}
                </td>
                <td className={cx(td, "max-w-xs")}>
                  {d.status !== "approved" ? (
                    <span className="text-muted">—</span>
                  ) : d.health_problem ? (
                    <span className="font-medium text-red-700">{d.health_problem}</span>
                  ) : (
                    <span className="text-green-700">Working · checked {fmtDateTime(d.health_at)}</span>
                  )}
                </td>
                <td className={td}>{d.calls_today}</td>
                <td className={cx(td, "text-right whitespace-nowrap")}>
                  {admin && d.status !== "approved" && (
                    <Button variant="primary" onClick={() => patch(d, { status: "approved" })}>
                      Approve
                    </Button>
                  )}
                  {admin && d.status === "approved" && (
                    <Button variant="danger" onClick={() => patch(d, { status: "revoked" }, `Remove ${d.user}'s phone? It will stop sending calls and showing leads at once.`)}>
                      Remove
                    </Button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {data && data.length === 0 && (
          <div className="px-4 py-10 text-center text-sm text-muted">No phones yet. They appear here when a telecaller signs in on the app.</div>
        )}
      </div>
    </>
  );
}
