export type Role = "telecaller" | "sales" | "team_leader" | "manager" | "admin";

export type Me = {
  id: string;
  name: string;
  login: string;
  phone: string | null;
  roles: Role[];
  team_leader_id: string | null;
  active: boolean;
  company_name: string;
};

export type Stage = {
  key: string;
  name: string;
  position: number;
  kind: "open" | "won" | "lost" | "nurture" | "invalid";
  probability: number;
  sales_only: boolean;
};
export type Outcome = { key: string; name: string; needs_followup: boolean; active: boolean };
export type Project = { id: string; name: string; location: string | null; active: boolean };
export type UserBrief = { id: string; name: string; roles: Role[]; active: boolean; team_leader_id: string | null };
export type UserFull = UserBrief & { login: string; phone: string | null; last_login_at: string | null };

export type Meta = {
  stages: Stage[];
  outcomes: Outcome[];
  projects: Project[];
  users: UserBrief[];
  lost_reasons: string[];
  allowed_stages: string[];
  mask_phones_for_telecallers: boolean;
};

export type LeadRow = {
  id: string;
  name: string;
  phone: string;
  project: string | null;
  source: string | null;
  stage: string;
  owner: string | null;
  sales_owner: string | null;
  attempt_count: number;
  next_followup_at: string | null;
  last_activity_at: string;
  created_at: string;
  score: number;
};

export type LeadList = {
  items: LeadRow[];
  total: number;
  page: number;
  page_size: number;
  counts: Record<string, number>;
};

export type LeadEvent = { id: string; at: string; kind: string; actor: string | null; data: Record<string, unknown> };

export type FollowUp = {
  id: string;
  lead_id: string;
  lead_name: string;
  lead_stage: string;
  assignee: string | null;
  due_at: string;
  action: string;
  status: string;
};

export type LeadDetail = {
  id: string;
  name: string;
  phone: string;
  phone_masked: boolean;
  alt_phone: string | null;
  email: string | null;
  city: string | null;
  budget: string | null;
  project_id: string | null;
  project: string | null;
  source: string | null;
  campaign: string | null;
  remarks: string | null;
  stage: string;
  lost_reason: string | null;
  owner_id: string | null;
  owner: string | null;
  sales_owner_id: string | null;
  sales_owner: string | null;
  attempt_count: number;
  next_followup_at: string | null;
  last_activity_at: string;
  stage_changed_at: string;
  created_at: string;
  events: LeadEvent[];
  followups: FollowUp[];
  can_reassign: boolean;
  allowed_stages: string[];
  score: number;
  score_reasons: string[];
  buying_timeline: Timeline | null;
  decision_maker: boolean | null;
  assigned_at: string | null;
  first_called_at: string | null;
  unit: string | null;
  deal_value: number | null;
  visits: Visit[];
  booking: Booking | null;
};

export type VisitStatus = "scheduled" | "confirmed" | "done" | "no_show" | "cancelled";
export type Visit = {
  id: string;
  lead_id: string;
  lead_name: string;
  lead_phone: string;
  lead_stage: string;
  project: string | null;
  scheduled_at: string;
  status: VisitStatus;
  sales_owner_id: string | null;
  sales_owner: string | null;
  booked_by: string | null;
  feedback: string | null;
  cancel_reason: string | null;
};
export type Booking = {
  id: string;
  unit: string;
  deal_value: number;
  booking_date: string;
  sales_owner: string | null;
  telecaller: string | null;
  status: string;
  cancel_reason: string | null;
};

export type Timeline = "0-3m" | "3-6m" | "6m+" | "unsure";
export const TIMELINES: { key: Timeline; label: string }[] = [
  { key: "0-3m", label: "0–3 months" },
  { key: "3-6m", label: "3–6 months" },
  { key: "6m+", label: "6+ months" },
  { key: "unsure", label: "Not sure" },
];

export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
  ) {
    super(message);
  }
}

type Opts = { method?: string; body?: unknown; form?: FormData };

function errorText(data: unknown): string {
  if (data && typeof data === "object" && "detail" in data) {
    const d = (data as { detail: unknown }).detail;
    if (typeof d === "string") return d;
    if (Array.isArray(d)) return d.map((x) => (x as { msg?: string }).msg ?? "Invalid value").join(". ");
  }
  return "Something went wrong. Please try again.";
}

export async function api<T>(path: string, opts: Opts = {}): Promise<T> {
  const init: RequestInit = { method: opts.method ?? (opts.body || opts.form ? "POST" : "GET"), cache: "no-store" };
  if (opts.form) init.body = opts.form;
  else if (opts.body !== undefined) {
    init.body = JSON.stringify(opts.body);
    init.headers = { "Content-Type": "application/json" };
  }
  let res: Response;
  try {
    res = await fetch(`/api${path}`, init);
  } catch {
    throw new ApiError("Cannot reach the server. Check your internet connection.", 0);
  }
  const isJson = res.headers.get("content-type")?.includes("json");
  const data = isJson ? await res.json() : await res.text();
  if (res.status === 401 && !path.startsWith("/auth/")) {
    window.dispatchEvent(new Event("cugcrm:signed-out"));
    throw new ApiError(errorText(data), 401);
  }
  if (!res.ok) throw new ApiError(errorText(data), res.status);
  return data as T;
}

export function qs(params: Record<string, string | number | null | undefined>): string {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== null && v !== undefined && v !== "") p.set(k, String(v));
  const s = p.toString();
  return s ? `?${s}` : "";
}
