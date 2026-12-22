import type { Stage } from "./api";

const TZ = "Asia/Kolkata";

const dateTime = new Intl.DateTimeFormat("en-IN", {
  timeZone: TZ,
  day: "numeric",
  month: "short",
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
});
const timeOnly = new Intl.DateTimeFormat("en-IN", { timeZone: TZ, hour: "2-digit", minute: "2-digit", hour12: false });
const dayKey = new Intl.DateTimeFormat("en-CA", { timeZone: TZ, year: "numeric", month: "2-digit", day: "2-digit" });

/** The server keeps times in UTC; a time without a zone is read as UTC. */
export function parseTime(iso: string): Date {
  return new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(iso) ? iso : iso + "Z");
}

export function fmtDateTime(iso: string | null | undefined): string {
  return iso ? dateTime.format(parseTime(iso)) : "—";
}

/** "3 days late", "Today 12:00", "Tomorrow 15:00" or a date. */
export function fmtDue(iso: string | null | undefined): { text: string; late: boolean } {
  if (!iso) return { text: "—", late: false };
  const d = parseTime(iso);
  const now = new Date();
  const ms = now.getTime() - d.getTime();
  if (ms > 0) {
    const h = Math.floor(ms / 3600000);
    if (h < 1) return { text: `${Math.max(1, Math.floor(ms / 60000))} min late`, late: true };
    if (h < 24) return { text: `${h} hour${h > 1 ? "s" : ""} late`, late: true };
    const days = Math.floor(h / 24);
    return { text: `${days} day${days > 1 ? "s" : ""} late`, late: true };
  }
  const today = dayKey.format(now);
  const tomorrow = dayKey.format(new Date(now.getTime() + 86400000));
  const k = dayKey.format(d);
  if (k === today) return { text: `Today ${timeOnly.format(d)}`, late: false };
  if (k === tomorrow) return { text: `Tomorrow ${timeOnly.format(d)}`, late: false };
  return { text: dateTime.format(d), late: false };
}

/** Value for <input type="datetime-local"> from a Date, in the browser's local time. */
export function toLocalInput(d: Date): string {
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
}

export function fromLocalInput(v: string): string | null {
  if (!v) return null;
  const d = new Date(v);
  return isNaN(d.getTime()) ? null : d.toISOString();
}

export function defaultFollowUpTime(hours = 24): string {
  const d = new Date(Date.now() + hours * 3600000);
  d.setMinutes(0, 0, 0);
  if (d.getHours() < 9) d.setHours(10);
  if (d.getHours() >= 19) d.setHours(11);
  return toLocalInput(d);
}

const STAGE_COLORS: Record<string, string> = {
  new: "bg-blue-100 text-blue-800",
  attempting: "bg-slate-100 text-slate-700",
  connected: "bg-sky-100 text-sky-800",
  qualified: "bg-violet-100 text-violet-800",
  visit_scheduled: "bg-violet-100 text-violet-800",
  visit_done: "bg-amber-100 text-amber-800",
  negotiation: "bg-orange-100 text-orange-800",
};
const KIND_COLORS: Record<string, string> = {
  won: "bg-green-100 text-green-800",
  lost: "bg-red-100 text-red-800",
  invalid: "bg-slate-100 text-slate-500",
  nurture: "bg-teal-100 text-teal-800",
};

export function stageColor(key: string, stages: Stage[]): string {
  const s = stages.find((x) => x.key === key);
  if (s && s.kind !== "open") return KIND_COLORS[s.kind];
  return STAGE_COLORS[key] ?? "bg-slate-100 text-slate-700";
}

export function stageName(key: string, stages: Stage[]): string {
  return stages.find((x) => x.key === key)?.name ?? key;
}

export const ROLE_NAMES: Record<string, string> = {
  telecaller: "Telecaller",
  sales: "Sales executive",
  team_leader: "Team leader",
  manager: "Manager",
  admin: "Admin",
};

/** 95 -> "1 min 35 s", 3720 -> "1 h 2 min" */
export function fmtDuration(seconds: number): string {
  const s = Math.max(0, Math.round(seconds));
  if (s < 60) return `${s} s`;
  const m = Math.floor(s / 60);
  if (m < 60) return s % 60 ? `${m} min ${s % 60} s` : `${m} min`;
  const h = Math.floor(m / 60);
  return m % 60 ? `${h} h ${m % 60} min` : `${h} h`;
}

/** Today's date in India as YYYY-MM-DD, for date inputs. */
export function todayIST(): string {
  return dayKey.format(new Date());
}

/** Buying intent label: Hot 70+, Warm 40-69, Cold below 40. */
export function scoreLabel(score: number): { text: string; cls: string } {
  if (score >= 70) return { text: `Hot ${score}`, cls: "bg-red-100 text-red-800" };
  if (score >= 40) return { text: `Warm ${score}`, cls: "bg-amber-100 text-amber-900" };
  return { text: `Cold ${score}`, cls: "bg-sky-100 text-sky-800" };
}

/** Rupees in the Indian way: ₹27,50,000. */
export function fmtINR(v: number | null | undefined): string {
  if (v == null) return "—";
  return "₹" + Math.round(v).toLocaleString("en-IN");
}

/** Short rupees for cards and tiles: ₹27.5 L, ₹1.2 Cr. */
export function fmtINRShort(v: number | null | undefined): string {
  if (!v) return "₹0";
  if (v >= 1e7) return `₹${+(v / 1e7).toFixed(2)} Cr`;
  if (v >= 1e5) return `₹${+(v / 1e5).toFixed(1)} L`;
  return "₹" + Math.round(v).toLocaleString("en-IN");
}

export const VISIT_STATUS: Record<string, { text: string; cls: string }> = {
  scheduled: { text: "Scheduled", cls: "bg-blue-100 text-blue-800" },
  confirmed: { text: "Confirmed", cls: "bg-green-100 text-green-800" },
  done: { text: "Done", cls: "bg-violet-100 text-violet-800" },
  no_show: { text: "No-show", cls: "bg-red-100 text-red-800" },
  cancelled: { text: "Cancelled", cls: "bg-slate-100 text-slate-600" },
};
