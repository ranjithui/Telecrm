"use client";

import { useState } from "react";
import { useApp } from "@/components/Shell";
import { Button, Card, Chip, ErrorText, Input, PageHead, cx, td, th } from "@/components/ui";
import { api, ApiError, type Project } from "@/lib/api";
import { useLoad } from "@/lib/useLoad";

export default function ProjectsView() {
  const { can, reloadMeta } = useApp();
  const { data, error: loadError, reload: load } = useLoad<Project[]>("/projects");
  const projects = data ?? [];
  const [name, setName] = useState("");
  const [location, setLocation] = useState("");
  const [edit, setEdit] = useState<Project | null>(null);
  const [error, setError] = useState("");

  if (!can("admin", "manager")) return <ErrorText>Only admins and managers can manage projects.</ErrorText>;

  async function save(body: { name: string; location: string | null; active: boolean }, id?: string) {
    setError("");
    try {
      await api(id ? `/projects/${id}` : "/projects", { method: id ? "PATCH" : "POST", body });
      setName("");
      setLocation("");
      setEdit(null);
      load();
      await reloadMeta();
    } catch (e) {
      setError((e as ApiError).message);
    }
  }

  return (
    <>
      <PageHead title="Projects" sub="Leads are linked to a project. Import matches the project column by name." />
      <Card className="mb-4 max-w-3xl" title="Add project">
        <div className="flex gap-2">
          <Input placeholder="Project name" value={name} onChange={(e) => setName(e.target.value)} />
          <Input placeholder="Location (optional)" value={location} onChange={(e) => setLocation(e.target.value)} />
          <Button variant="primary" disabled={!name.trim()} onClick={() => save({ name, location: location || null, active: true })}>
            Add
          </Button>
        </div>
      </Card>
      <ErrorText>{error || loadError}</ErrorText>
      <div className="max-w-3xl overflow-hidden rounded-xl border border-line bg-white">
        <table className="w-full border-collapse">
          <thead>
            <tr>
              <th className={th}>Name</th>
              <th className={th}>Location</th>
              <th className={th}>Status</th>
              <th className={th}></th>
            </tr>
          </thead>
          <tbody>
            {projects.map((p) =>
              edit?.id === p.id ? (
                <tr key={p.id}>
                  <td className={td}>
                    <Input value={edit.name} onChange={(e) => setEdit({ ...edit, name: e.target.value })} />
                  </td>
                  <td className={td}>
                    <Input value={edit.location ?? ""} onChange={(e) => setEdit({ ...edit, location: e.target.value })} />
                  </td>
                  <td className={td}>
                    <label className="flex items-center gap-1.5 text-sm">
                      <input type="checkbox" checked={edit.active} onChange={(e) => setEdit({ ...edit, active: e.target.checked })} /> Active
                    </label>
                  </td>
                  <td className={cx(td, "text-right whitespace-nowrap")}>
                    <Button variant="primary" onClick={() => save({ name: edit.name, location: edit.location || null, active: edit.active }, p.id)}>
                      Save
                    </Button>{" "}
                    <Button onClick={() => setEdit(null)}>Cancel</Button>
                  </td>
                </tr>
              ) : (
                <tr key={p.id}>
                  <td className={cx(td, "font-semibold")}>{p.name}</td>
                  <td className={td}>{p.location ?? "—"}</td>
                  <td className={td}>{p.active ? <Chip className="bg-green-100 text-green-800">Active</Chip> : <Chip>Hidden</Chip>}</td>
                  <td className={cx(td, "text-right")}>
                    <Button onClick={() => setEdit(p)}>Edit</Button>
                  </td>
                </tr>
              ),
            )}
          </tbody>
        </table>
      </div>
    </>
  );
}
