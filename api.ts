export type Status = "ok" | "runout_soon" | "low" | "out";

export interface Item {
  id: number;
  name: string;
  category: string;
  unit: string;
  qty: number;
  min_threshold: number;
  target_qty: number;
  updated_at: string | null;
  status: Status;
  burn_rate_per_day: number | null;
  predicted_runout_at: string | null;
  forecast_confidence: number | null;
}

export interface Alert {
  id: number;
  item_id: number;
  item_name: string;
  type: string;
  message: string;
  created_at: string;
  resolved_at: string | null;
}

export interface Need {
  id: number;
  name: string;
  category: string;
  unit: string;
  needed: number;
  status: Status;
  urgency: number;
}

export interface LiveEvent {
  type: string;
  ts: string;
  payload: Record<string, unknown>;
}

// crypto.randomUUID only exists in secure contexts (https / localhost)
function newId(): string {
  if (typeof globalThis.crypto?.randomUUID === "function" && isSecureContext) return crypto.randomUUID().replace(/-/g, "");
  return Array.from({ length: 32 }, () => Math.floor(Math.random() * 16).toString(16)).join("");
}

async function json<T>(res: Response): Promise<T> {
  if (!res.ok) throw new Error(`${res.status} ${await res.text()}`);
  return res.json() as Promise<T>;
}

export const api = {
  items: () => fetch("/api/items").then(json<Item[]>),
  alerts: () => fetch("/api/alerts").then(json<Alert[]>),
  needs: () => fetch("/api/needs").then(json<Need[]>),
  weekly: () => fetch("/api/insights/weekly").then(json<{ text: string; generated_by: string }>),
  appeal: () => fetch("/api/insights/donor-appeal").then(json<{ text: string; generated_by: string }>),
  adjust: (item_id: number, delta: number, note?: string) =>
    fetch("/ingest/adjust", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      // client-generated id makes retries safe (server dedupes on event_id)
      body: JSON.stringify({ item_id, delta, note, event_id: newId() }),
    }).then(json),
};

export function relTime(iso: string | null): string {
  if (!iso) return "—";
  const diffH = (new Date(iso).getTime() - Date.now()) / 36e5;
  if (diffH <= 0) return "now";
  if (diffH < 1) return `${Math.round(diffH * 60)} min`;
  if (diffH < 48) return `${diffH.toFixed(diffH < 10 ? 1 : 0)} h`;
  return `${(diffH / 24).toFixed(1)} days`;
}

export const STATUS_LABEL: Record<Status, string> = {
  ok: "In stock",
  runout_soon: "Runs out soon",
  low: "Low",
  out: "Out",
};
