import type {
  ApprovalAccepted,
  Decision,
  HealthInfo,
  IncidentSnapshot,
  MemoryHit,
  TriageAccepted,
  TriageInput,
  TraceEvent,
} from "../types/incident";

export const API_BASE = (import.meta.env.VITE_API_BASE ?? "/api").replace(/\/+$/, "");

/** Resolve an API path (the backend returns `/api/...` URLs) against API_BASE. */
export function apiUrl(path: string): string {
  if (/^https?:\/\//i.test(path)) return path;
  if (API_BASE.endsWith("/api") && path.startsWith("/api")) {
    return `${API_BASE.slice(0, -4)}${path}`;
  }
  return `${API_BASE}${path.startsWith("/") ? path : `/${path}`}`;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(apiUrl(path), {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
  });
  if (!response.ok) {
    let detail = `${response.status} ${response.statusText}`;
    try {
      const body = (await response.json()) as { detail?: unknown };
      if (typeof body.detail === "string") detail = body.detail;
      else if (Array.isArray(body.detail)) detail = body.detail.map((item) => item?.msg ?? "").join("; ");
    } catch {
      /* keep the status text */
    }
    throw new Error(detail);
  }
  return (await response.json()) as T;
}

export function startTriage(input: TriageInput): Promise<TriageAccepted> {
  return request<TriageAccepted>("/triage", {
    method: "POST",
    body: JSON.stringify({
      log_text: input.log_text,
      repo: input.repo?.trim() ? input.repo.trim() : null,
      service: input.service?.trim() ? input.service.trim() : null,
    }),
  });
}

export function submitDecision(
  incidentId: string,
  decision: Decision,
  feedback?: string,
): Promise<ApprovalAccepted> {
  return request<ApprovalAccepted>(`/triage/${incidentId}/approve`, {
    method: "POST",
    body: JSON.stringify({ decision, feedback: feedback?.trim() ? feedback.trim() : null }),
  });
}

export function fetchSnapshot(incidentId: string): Promise<IncidentSnapshot> {
  return request<IncidentSnapshot>(`/triage/${incidentId}`);
}

export function fetchHealth(): Promise<HealthInfo> {
  return request<HealthInfo>("/health");
}

export function fetchMemory(limit = 20): Promise<{ count: number; incidents: MemoryHit[] }> {
  return request<{ count: number; incidents: MemoryHit[] }>(`/memory?limit=${limit}`);
}

export type TraceStatus = "connecting" | "open" | "reconnecting" | "closed";

export interface TraceHandlers {
  onEvent: (event: TraceEvent) => void;
  onStatus?: (status: TraceStatus) => void;
}

/**
 * Subscribe to the SSE trace stream.
 *
 * The backend sends `event: trace` frames whose data is a JSON `TraceEvent`.
 * EventSource reconnects automatically; because the hub replays history on
 * connect, the caller must de-duplicate on `event.seq`.
 */
export function subscribeToTrace(streamUrl: string, handlers: TraceHandlers): () => void {
  const source = new EventSource(apiUrl(streamUrl));
  handlers.onStatus?.("connecting");

  source.onopen = () => handlers.onStatus?.("open");
  source.onerror = () => handlers.onStatus?.("reconnecting");

  const listener = (raw: MessageEvent<string>) => {
    try {
      handlers.onEvent(JSON.parse(raw.data) as TraceEvent);
    } catch {
      /* ignore malformed frame */
    }
  };
  source.addEventListener("trace", listener as EventListener);

  return () => {
    source.removeEventListener("trace", listener as EventListener);
    source.close();
    handlers.onStatus?.("closed");
  };
}
