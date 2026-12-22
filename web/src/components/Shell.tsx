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
  { href: "/overview", label: "Overview", soon: "Phase 3" },
  { href: "/leads", label: "Leads", roles: ["telecaller", "sales", "team_leader", "manager"] },
  { href: "/pipeline", label: "Pipeline", soon: "Phase 4" },
  { href: "/calls", label: "Calls", roles: ["telecaller", "sales", "team_leader", "manager"] },
  { href: "/follow-ups", label: "Follow-ups", roles: ["telecaller", "sales", "team_leader", "manager"] },
  { href: "/site-visits", label: "Site visits", soon: "Phase 4" },
  { href: "/team", label: "Team", soon: "Phase 3" },
  { href: "/reports", label: "Reports", soon: "Phase 4" },
];

const SETTINGS: NavItem[] = [
  { href: "/settings/users", label: "Users and roles", roles: ["admin"] },
  { href: "/settings/projects", label: "Projects", roles: ["admin", "manager"] },
  { href: "/settings/phones", label: "Phones", roles: ["admin", "manager"] },
  { href: "/settings/pipeline", label: "Stages and outcomes", roles: ["admin"] },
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
