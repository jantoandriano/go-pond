export type Source = "synthetic" | "replay" | "device";

export const METRICS = [
  { key: "dissolved_oxygen_mg_l", label: "Oxygen", unit: "mg/L", digits: 1 },
  { key: "temperature_c", label: "Temperature", unit: "°C", digits: 1 },
  { key: "ph", label: "pH", unit: "", digits: 1 },
  { key: "ammonia_mg_l", label: "Ammonia", unit: "mg/L", digits: 2 },
  { key: "turbidity_ntu", label: "Turbidity", unit: "NTU", digits: 0 },
] as const;

export type Metric = (typeof METRICS)[number];
type Values<T> = Record<Metric["key"], T | null>;

export type Reading = Values<number> & {
  recorded_at: string;
  original_recorded_at: string | null;
  source: Source;
};

export type Pond = { id: number; name: string; species: string; latest: Reading | null };

export type Explanation = {
  label: string;
  summary: string;
  causes: { name: string; confidence: "low" | "medium" | "high"; evidence: string[] }[];
  steps: { name: string; reason: string }[];
  questions: string[];
};

export type Alert = {
  id: number;
  pond_id: number;
  pond_name: string;
  title: string;
  detail: string;
  level: "warning" | "critical";
  source: Source;
  opened_at: string;
  resolved_at: string | null;
  acknowledged_by: string | null;
  explanation: Explanation | null;
};

export type DeviceKind = "aerator" | "feeder";

export type Action = {
  id: number;
  trigger: "alert" | "emergency" | "schedule";
  status:
    | "asked"
    | "refused"
    | "expired"
    | "blocked"
    | "by_hand"
    | "approved"
    | "running"
    | "done"
    | "failed";
  reason: string | null;
  grams: number | null;
  created_at: string;
  decided_by: string | null;
  started_at: string | null;
  ends_at: string | null;
  finished_at: string | null;
};

export type LogEntry = Action & { pond_id: number; pond_name: string; device: DeviceKind };

export type Device = {
  pond_id: number;
  kind: DeviceKind;
  last_seen_at: string | null;
  active: Action | null;
  by_hand_at: string | null;
};

export type HistoryPoint = Values<{ avg: number; min: number; max: number }> & { at: string };

export type History = {
  start: string;
  end: string;
  slot_seconds: number;
  series: { source: Source; points: HistoryPoint[] }[];
};

export const SOURCES: Record<Source, string> = {
  synthetic: "Simulated data",
  replay: "Replayed data",
  device: "Live sensor",
};

/** Returns null when the backend can't be reached or answers with an error. */
export async function getJson<T>(path: string): Promise<T | null> {
  try {
    const res = await fetch(`${process.env.API_URL ?? "http://localhost:8000"}${path}`, {
      cache: "no-store",
      signal: AbortSignal.timeout(5000),
    });
    return res.ok ? await res.json() : null;
  } catch {
    return null;
  }
}
