"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { createContext, use, useContext, useEffect, useState, type ReactNode } from "react";
import { browser } from "react-dom";
import { api, ApiError, type Me, type Meta, type Role } from "@/lib/api";
import { ROLE_NAMES } from "@/lib/format";
import { cx } from "./ui";

type Ctx = { me: Me; meta: Meta; reloadMeta: () => Promise<void>; can: (...roles: Role[]) => boolean };
const AppCtx = createContext<Ctx | null>(null);

export function useApp(): Ctx {
  const c = useContext(AppCtx);
  if (!c) throw new Error("useApp outside Shell");
  return c;
}

type NavItem = { href: string; label: string; roles?: Role[]; soon?: string };

const NAV: NavItem[] = [
  { href: "/overview", label: "Overview", roles: ["team_leader", "manager"] },
  { href: "/leads", label: "Leads", roles: ["telecaller", "sales", "team_leader", "manager"] },
  { href: "/pipeline", label: "Pipeline", roles: ["telecaller", "sales", "team_leader", "manager"] },
  { href: "/calls", label: "Calls", roles: ["telecaller", "sales", "team_leader", "manager"] },
  { href: "/follow-ups", label: "Follow-ups", roles: ["telecaller", "sales", "team_leader", "manager"] },
  { href: "/site-visits", label: "Site visits", roles: ["telecaller", "sales", "team_leader", "manager"] },
  { href: "/team", label: "Team", roles: ["telecaller", "sales", "team_leader", "manager"] },
  { href: "/reports", label: "Reports", roles: ["team_leader", "manager"] },
];

const SETTINGS: NavItem[] = [
  { href: "/settings/users", label: "Users and roles", roles: ["admin"] },
  { href: "/settings/projects", label: "Projects", roles: ["admin", "manager"] },
  { href: "/settings/phones", label: "Phones", roles: ["admin", "manager"] },
  { href: "/settings/sheets", label: "Google Sheets", roles: ["admin", "manager"] },
  { href: "/settings/pipeline", label: "Stages and outcomes", roles: ["admin"] },
  { href: "/settings/rules", label: "Rules and targets", roles: ["admin", "manager"] },
];

export default function Shell({ children }: { children: ReactNode }) {
  use(browser("The CRM loads your data after you sign in."));
  const router = useRouter();
  const [state, setState] = useState<{ me: Me; meta: Meta } | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let alive = true;
    Promise.all([api<Me>("/auth/me"), api<Meta>("/meta")]).then(
      ([me, meta]) => alive && setState({ me, meta }),
      (e: ApiError) => {
        if (!alive) return;
        if (e.status === 401) router.replace("/login");
        else setError(e.message);
      },
    );
    return () => {
      alive = false;
    };
  }, [router]);

  useEffect(() => {
    const signedOut = () => router.replace("/login");
    window.addEventListener("cugcrm:signed-out", signedOut);
    return () => window.removeEventListener("cugcrm:signed-out", signedOut);
  }, [router]);

  if (error) return <div className="p-10 text-red-800">{error}</div>;
  if (!state) return <Loading />;

  const can = (...roles: Role[]) => state.me.roles.some((r) => roles.includes(r));
  const ctx: Ctx = {
    ...state,
    can,
    reloadMeta: async () => {
      const meta = await api<Meta>("/meta");
      setState((s) => (s ? { ...s, meta } : s));
    },
  };
  return (
    <AppCtx.Provider value={ctx}>
      <div className="flex min-h-screen">
        <Sidebar me={state.me} can={can} />
        <main className="min-w-0 flex-1 px-8 py-7">{children}</main>
      </div>
    </AppCtx.Provider>
  );
}

type AlertItem = { id: string; kind: string; message: string; lead_id: string | null; created_at: string; read: boolean };

/** Alerts from the rules (speed-to-call, reassignments, stale deals), checked every minute. */
function Alerts() {
  const router = useRouter();
  const [data, setData] = useState<{ unread: number; items: AlertItem[] } | null>(null);
  const [open, setOpen] = useState(false);
  useEffect(() => {
    let alive = true;
    const load = () => api<{ unread: number; items: AlertItem[] }>("/alerts").then((d) => alive && setData(d), () => {});
    load();
    const t = setInterval(load, 60_000);
    return () => {
      alive = false;
      clearInterval(t);
    };
  }, []);
  async function markAll() {
    await api("/alerts/read", { body: { all: true } });
    setData((d) => (d ? { unread: 0, items: d.items.map((a) => ({ ...a, read: true })) } : d));
  }
  async function go(a: AlertItem) {
    if (!a.read) {
      await api("/alerts/read", { body: { ids: [a.id] } });
      setData((d) => (d ? { unread: Math.max(0, d.unread - 1), items: d.items.map((x) => (x.id === a.id ? { ...x, read: true } : x)) } : d));
    }
    setOpen(false);
    if (a.lead_id) router.push(`/leads/${a.lead_id}`);
  }
  const unread = data?.unread ?? 0;
  return (
    <div className="relative mb-4 px-1">
      <button
        onClick={() => setOpen(!open)}
        className={cx("flex w-full items-center justify-between rounded-lg px-3 py-2 text-sm font-medium", unread ? "bg-red-600 text-white" : "bg-white/5 text-slate-300 hover:bg-white/10")}
      >
        Alerts
        <span className="rounded-full bg-white/20 px-2 text-xs">{unread}</span>
      </button>
      {open && (
        <div className="absolute top-11 left-1 z-50 w-96 rounded-xl border border-line bg-white p-3 text-ink shadow-xl">
          <div className="mb-2 flex items-center justify-between">
            <b className="text-sm">Alerts</b>
            {unread > 0 && (
              <button className="text-xs text-brand" onClick={markAll}>
                Mark all read
              </button>
            )}
          </div>
          <ul className="flex max-h-96 flex-col gap-1 overflow-y-auto">
            {data?.items.map((a) => (
              <li key={a.id}>
                <button onClick={() => go(a)} className={cx("w-full rounded-lg px-2 py-1.5 text-left text-sm hover:bg-slate-50", !a.read && "bg-red-50 font-medium")}>
                  {a.message}
                  <div className="text-xs font-normal text-muted">{new Date(a.created_at).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" })}</div>
                </button>
              </li>
            ))}
            {data && data.items.length === 0 && <li className="px-2 py-4 text-center text-sm text-muted">No alerts yet.</li>}
          </ul>
        </div>
      )}
    </div>
  );
}

export function Loading() {
  return <div className="flex min-h-screen items-center justify-center text-sm text-muted">Loading…</div>;
}

function Sidebar({ me, can }: { me: Me; can: (...r: Role[]) => boolean }) {
  const path = usePathname();
  const router = useRouter();
  const item = (n: NavItem) => {
    if (n.roles && !can(...n.roles)) return null;
    const active = path === n.href || path.startsWith(n.href + "/");
    if (n.soon)
      return (
        <span key={n.href} className="flex items-center justify-between rounded-lg px-3 py-2 text-sm text-slate-500" title={`Coming in ${n.soon}`}>
          {n.label}
          <span className="text-[10px] tracking-wide uppercase">{n.soon}</span>
        </span>
      );
    return (
      <Link
        key={n.href}
        href={n.href}
        className={cx("block rounded-lg px-3 py-2 text-sm font-medium", active ? "bg-brand text-white" : "text-slate-300 hover:bg-white/10 hover:text-white")}
      >
        {n.label}
      </Link>
    );
  };
  const settings = SETTINGS.map(item).filter(Boolean);

  async function logout() {
    await api("/auth/logout", { method: "POST" });
    router.replace("/login");
  }

  return (
    <aside className="sticky top-0 flex h-screen w-60 shrink-0 flex-col bg-nav px-3 py-5 text-white">
      <div className="mb-6 flex items-center gap-2.5 px-2">
        <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-brand text-sm font-bold">CC</span>
        <div className="min-w-0">
          <div className="font-bold">CUG CRM</div>
          <div className="truncate text-xs text-slate-400">{me.company_name}</div>
        </div>
      </div>
      <Alerts />
      <nav className="flex flex-col gap-0.5">{NAV.map(item)}</nav>
      {settings.length > 0 && (
        <>
          <div className="mt-5 mb-1 px-3 text-[11px] font-semibold tracking-wide text-slate-500 uppercase">Settings</div>
          <nav className="flex flex-col gap-0.5">{settings}</nav>
        </>
      )}
      <div className="mt-auto border-t border-white/10 px-2 pt-4">
        <div className="text-sm font-medium">{me.name}</div>
        <div className="text-xs text-slate-400">{me.roles.map((r) => ROLE_NAMES[r]).join(", ")}</div>
        <button onClick={logout} className="mt-2 text-xs text-slate-300 hover:text-white">
          Sign out
        </button>
      </div>
    </aside>
  );
}
