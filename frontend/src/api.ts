import type { RunState, ToolMetadata, TraceEvent } from "./types";

export async function startRun(goal: string): Promise<RunState> {
  const res = await fetch("/api/v1/runs", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ goal }),
  });
  if (!res.ok) throw new Error(`HTTP ${res.status}: ${await res.text()}`);
  return res.json() as Promise<RunState>;
}

export async function listRuns(): Promise<RunState[]> {
  const res = await fetch("/api/v1/runs");
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json() as Promise<RunState[]>;
}

export async function approveRun(runId: string): Promise<RunState> {
  const res = await fetch(`/api/v1/runs/${encodeURIComponent(runId)}/approve`, {
    method: "POST",
  });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json() as Promise<RunState>;
}

export async function rejectRun(runId: string): Promise<RunState> {
  const res = await fetch(`/api/v1/runs/${encodeURIComponent(runId)}/reject`, {
    method: "POST",
  });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json() as Promise<RunState>;
}

export async function fetchEvents(runId: string): Promise<TraceEvent[]> {
  const res = await fetch(`/api/v1/runs/${encodeURIComponent(runId)}/events`);
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json() as Promise<TraceEvent[]>;
}

export async function fetchTools(): Promise<ToolMetadata[]> {
  const res = await fetch("/api/v1/tools");
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json() as Promise<ToolMetadata[]>;
}
