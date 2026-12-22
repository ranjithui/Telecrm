"use client";

import { useState } from "react";
import { useApp } from "@/components/Shell";
import { Button, Chip, ErrorText, Input, Label, Modal, PageHead, Select, cx, td, th } from "@/components/ui";
import { api, ApiError, type Role, type UserFull } from "@/lib/api";
import { useLoad } from "@/lib/useLoad";
import { fmtDateTime, ROLE_NAMES } from "@/lib/format";

const ROLES: Role[] = ["telecaller", "sales", "team_leader", "manager", "admin"];

export default function UsersView() {
  const { can, reloadMeta, me } = useApp();
  const { data, error: loadError, reload: load } = useLoad<UserFull[]>(can("admin") ? "/users" : null);
  const users = data ?? [];
  const [error, setError] = useState("");
  const [editing, setEditing] = useState<UserFull | "new" | null>(null);

  if (!can("admin")) return <ErrorText>Only admins can manage users.</ErrorText>;
  const name = (id: string | null) => users.find((u) => u.id === id)?.name ?? "—";

  async function forceLogout(u: UserFull) {
    if (!confirm(`Sign ${u.name} out on every device?`)) return;
    try {
      await api(`/users/${u.id}/logout`, { method: "POST" });
    } catch (e) {
      setError((e as ApiError).message);
    }
  }

  return (
    <>
      <PageHead title="Users and roles" sub="One person can hold more than one role." actions={<Button variant="primary" onClick={() => setEditing("new")}>+ Add user</Button>} />
      <ErrorText>{error || loadError}</ErrorText>
      <div className="overflow-x-auto rounded-xl border border-line bg-white">
        <table className="w-full min-w-[900px] border-collapse">
          <thead>
            <tr>
              <th className={th}>Name</th>
              <th className={th}>Login</th>
              <th className={th}>Roles</th>
              <th className={th}>Team leader</th>
              <th className={th}>Last sign-in</th>
              <th className={th}>Status</th>
              <th className={th}></th>
            </tr>
          </thead>
          <tbody>
            {users.map((u) => (
              <tr key={u.id} className={cx(!u.active && "opacity-60")}>
                <td className={cx(td, "font-semibold")}>{u.name}</td>
                <td className={td}>{u.login}</td>
                <td className={td}>
                  <div className="flex flex-wrap gap-1">
                    {u.roles.map((r) => (
                      <Chip key={r} className="bg-blue-50 text-blue-800">
                        {ROLE_NAMES[r]}
                      </Chip>
                    ))}
                  </div>
                </td>
                <td className={td}>{name(u.team_leader_id)}</td>
                <td className={cx(td, "text-muted")}>{u.last_login_at ? fmtDateTime(u.last_login_at) : "Never"}</td>
                <td className={td}>{u.active ? <Chip className="bg-green-100 text-green-800">Active</Chip> : <Chip>Inactive</Chip>}</td>
                <td className={cx(td, "text-right whitespace-nowrap")}>
                  <Button onClick={() => setEditing(u)}>Edit</Button>{" "}
                  {u.id !== me.id && u.active && <Button onClick={() => forceLogout(u)}>Sign out</Button>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {editing && (
        <UserModal
          user={editing === "new" ? null : editing}
          leaders={users.filter((u) => u.active && u.roles.includes("team_leader"))}
          onClose={() => setEditing(null)}
          onSaved={() => {
            setEditing(null);
            load();
            reloadMeta();
          }}
        />
      )}
    </>
  );
}

function UserModal({ user, leaders, onClose, onSaved }: { user: UserFull | null; leaders: UserFull[]; onClose: () => void; onSaved: () => void }) {
  const [name, setName] = useState(user?.name ?? "");
  const [login, setLogin] = useState(user?.login ?? "");
  const [phone, setPhone] = useState(user?.phone ?? "");
  const [password, setPassword] = useState("");
  const [roles, setRoles] = useState<Role[]>(user?.roles ?? ["telecaller"]);
  const [leader, setLeader] = useState(user?.team_leader_id ?? "");
  const [active, setActive] = useState(user?.active ?? true);
  const [error, setError] = useState("");

  async function save() {
    setError("");
    try {
      if (!user) {
        await api("/users", { body: { name, login, phone: phone || null, password, roles, team_leader_id: leader || null } });
      } else {
        await api(`/users/${user.id}`, {
          method: "PATCH",
          body: { name, phone: phone || null, roles, active, ...(leader ? { team_leader_id: leader } : { clear_team_leader: true }) },
        });
        if (password) await api(`/users/${user.id}/password`, { body: { password } });
      }
      onSaved();
    } catch (e) {
      setError((e as ApiError).message);
    }
  }

  return (
    <Modal title={user ? `Edit ${user.name}` : "Add user"} onClose={onClose}>
      <div className="flex flex-col gap-4">
        <label>
          <Label>Full name</Label>
          <Input value={name} onChange={(e) => setName(e.target.value)} autoFocus />
        </label>
        <label>
          <Label>Login (email or mobile)</Label>
          <Input value={login} onChange={(e) => setLogin(e.target.value)} disabled={!!user} />
        </label>
        <label>
          <Label hint="(optional)">Phone</Label>
          <Input value={phone} onChange={(e) => setPhone(e.target.value)} />
        </label>
        <label>
          <Label hint={user ? "(leave empty to keep)" : "(8+ characters; share it with the user privately)"}>{user ? "New password" : "Password"}</Label>
          <Input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="new-password" />
        </label>
        <div>
          <Label>Roles</Label>
          <div className="flex flex-wrap gap-2">
            {ROLES.map((r) => (
              <label key={r} className="flex items-center gap-1.5 text-sm">
                <input type="checkbox" checked={roles.includes(r)} onChange={(e) => setRoles(e.target.checked ? [...roles, r] : roles.filter((x) => x !== r))} />
                {ROLE_NAMES[r]}
              </label>
            ))}
          </div>
        </div>
        <label>
          <Label>Team leader</Label>
          <Select value={leader} onChange={(e) => setLeader(e.target.value)}>
            <option value="">None</option>
            {leaders
              .filter((l) => l.id !== user?.id)
              .map((l) => (
                <option key={l.id} value={l.id}>
                  {l.name}
                </option>
              ))}
          </Select>
        </label>
        {user && (
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={active} onChange={(e) => setActive(e.target.checked)} />
            Active (unticking signs the user out and blocks sign-in)
          </label>
        )}
        <ErrorText>{error}</ErrorText>
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" onClick={save} disabled={!name || !login || roles.length === 0 || (!user && password.length < 8)}>
            Save
          </Button>
        </div>
      </div>
    </Modal>
  );
}
