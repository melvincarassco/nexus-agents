import { FormEvent, useEffect, useState } from "react";
import {
  Activity,
  Check,
  Network,
  Play,
  RefreshCw,
  ShieldAlert,
  Wrench,
  X,
} from "lucide-react";
import { approveRun, fetchEvents, fetchTools, listRuns, rejectRun, startRun } from "./api";
import type { RunState, ToolMetadata, TraceEvent } from "./types";

type Tab = "runs" | "trace" | "tools";

export default function App() {
  const [tab, setTab] = useState<Tab>("runs");
  const [goal, setGoal] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [activeRun, setActiveRun] = useState<RunState | null>(null);
  const [runs, setRuns] = useState<RunState[]>([]);
  const [events, setEvents] = useState<TraceEvent[]>([]);
  const [tools, setTools] = useState<ToolMetadata[]>([]);

  async function refreshAll(selectedRunId?: string) {
    try {
      const [rList, tList] = await Promise.all([listRuns(), fetchTools()]);
      setRuns(rList);
      setTools(tList);
      const targetId = selectedRunId ?? activeRun?.run_id ?? rList[0]?.run_id;
      if (targetId) {
        const found = rList.find((r) => r.run_id === targetId);
        if (found) setActiveRun(found);
        setEvents(await fetchEvents(targetId));
      }
    } catch {
      // Backend might not be running yet
    }
  }

  useEffect(() => {
    void refreshAll();
  }, []);

  async function handleStart(e: FormEvent) {
    e.preventDefault();
    if (!goal.trim() || loading) return;
    setLoading(true);
    setError(null);
    try {
      const created = await startRun(goal);
      setActiveRun(created);
      setGoal("");
      await refreshAll(created.run_id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to start run");
    } finally {
      setLoading(false);
    }
  }

  async function handleApprove(runId: string) {
    setLoading(true);
    try {
      const updated = await approveRun(runId);
      setActiveRun(updated);
      await refreshAll(runId);
    } finally {
      setLoading(false);
    }
  }

  async function handleReject(runId: string) {
    setLoading(true);
    try {
      const updated = await rejectRun(runId);
      setActiveRun(updated);
      await refreshAll(runId);
    } finally {
      setLoading(false);
    }
  }

  function statusPill(status: string) {
    if (status === "completed") return "pill pill-ok";
    if (status === "waiting_approval" || status === "running") return "pill pill-warn";
    if (status === "failed" || status === "rejected") return "pill pill-err";
    return "pill";
  }

  return (
    <div className="shell">
      <header className="topbar">
        <div className="brand">
          <Network size={20} color="#0ea5e9" />
          <span>NexusAgents</span>
          <span className="pill">DAG + HITL + Checkpoints</span>
        </div>
        <button className="btn-ghost" onClick={() => void refreshAll()}>
          <RefreshCw size={14} />
        </button>
      </header>

      <nav className="tabs">
        <button
          className={`tab ${tab === "runs" ? "active" : ""}`}
          onClick={() => setTab("runs")}
        >
          <Play size={15} /> Runs & Approvals
        </button>
        <button
          className={`tab ${tab === "trace" ? "active" : ""}`}
          onClick={() => setTab("trace")}
        >
          <Activity size={15} /> DAG & Trace
        </button>
        <button
          className={`tab ${tab === "tools" ? "active" : ""}`}
          onClick={() => setTab("tools")}
        >
          <Wrench size={15} /> Tool Registry ({tools.length})
        </button>
      </nav>

      {tab === "runs" && (
        <section className="card">
          <form onSubmit={handleStart} style={{ display: "flex", gap: 10 }}>
            <input
              className="input"
              style={{ flex: 1 }}
              placeholder="Enter an operational goal (e.g. Triage SEV-1 Qdrant latency spike)..."
              value={goal}
              onChange={(e) => setGoal(e.target.value)}
            />
            <button className="btn" type="submit" disabled={loading}>
              <Play size={15} /> {loading ? "Running..." : "Launch DAG"}
            </button>
          </form>

          {error && <div className="output-box">{error}</div>}

          {activeRun && (
            <div style={{ marginTop: 16 }}>
              <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
                <strong>{activeRun.run_id}</strong>
                <span className={statusPill(activeRun.status)}>
                  {activeRun.status.toUpperCase()}
                </span>
                <span className="muted">{activeRun.goal}</span>
              </div>

              {activeRun.pending_approval && (
                <div className="hitl-box">
                  <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                    <ShieldAlert size={18} color="#f59e0b" />
                    <strong>
                      Human Approval Required: {activeRun.pending_approval.tool_name}
                    </strong>
                  </div>
                  <pre className="muted" style={{ margin: "8px 0" }}>
                    {JSON.stringify(activeRun.pending_approval.arguments, null, 2)}
                  </pre>
                  <div style={{ display: "flex", gap: 10 }}>
                    <button
                      className="btn btn-ok"
                      disabled={loading}
                      onClick={() => void handleApprove(activeRun.run_id)}
                    >
                      <Check size={15} /> Approve & Resume
                    </button>
                    <button
                      className="btn btn-err"
                      disabled={loading}
                      onClick={() => void handleReject(activeRun.run_id)}
                    >
                      <X size={15} /> Reject
                    </button>
                  </div>
                </div>
              )}

              {activeRun.final_output && (
                <div className="output-box">{activeRun.final_output}</div>
              )}
            </div>
          )}

          <h3 style={{ marginTop: 22 }}>Recent Runs</h3>
          <table className="table">
            <thead>
              <tr>
                <th>Run ID</th>
                <th>Status</th>
                <th>Goal</th>
              </tr>
            </thead>
            <tbody>
              {runs.map((r) => (
                <tr
                  key={r.run_id}
                  style={{ cursor: "pointer" }}
                  onClick={() => void refreshAll(r.run_id)}
                >
                  <td>{r.run_id}</td>
                  <td>
                    <span className={statusPill(r.status)}>{r.status}</span>
                  </td>
                  <td className="muted">{r.goal}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}

      {tab === "trace" && (
        <section className="card">
          <h3 style={{ marginTop: 0 }}>DAG Node States</h3>
          {!activeRun ? (
            <p className="muted">Launch or select a run to inspect node execution.</p>
          ) : (
            <>
              <table className="table">
                <thead>
                  <tr>
                    <th>Node</th>
                    <th>Role</th>
                    <th>Status</th>
                    <th>Steps</th>
                    <th>Latency</th>
                    <th>Output / Error</th>
                  </tr>
                </thead>
                <tbody>
                  {Object.values(activeRun.node_states).map((ns) => (
                    <tr key={ns.node_id}>
                      <td>{ns.node_id}</td>
                      <td>{ns.role}</td>
                      <td>
                        <span className={statusPill(ns.status)}>{ns.status}</span>
                      </td>
                      <td>{ns.steps_used}</td>
                      <td>{ns.latency_ms}ms</td>
                      <td className="muted">{ns.error ?? ns.output ?? "-"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>

              <h3 style={{ marginTop: 20 }}>Checkpoint Trace Events</h3>
              <table className="table">
                <thead>
                  <tr>
                    <th>Event</th>
                    <th>Node</th>
                    <th>Message</th>
                  </tr>
                </thead>
                <tbody>
                  {events.map((ev, idx) => (
                    <tr key={`${ev.timestamp}-${idx}`}>
                      <td>{ev.event_type}</td>
                      <td className="muted">{ev.node_id ?? "-"}</td>
                      <td className="muted">{ev.message}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </>
          )}
        </section>
      )}

      {tab === "tools" && (
        <section className="card">
          <h3 style={{ marginTop: 0 }}>Registered Tools & HITL Policies</h3>
          <table className="table">
            <thead>
              <tr>
                <th>Tool Name</th>
                <th>HITL Gate</th>
                <th>Description</th>
              </tr>
            </thead>
            <tbody>
              {tools.map((t) => (
                <tr key={t.name}>
                  <td>{t.name}</td>
                  <td>
                    <span className={t.requires_approval ? "pill pill-warn" : "pill pill-ok"}>
                      {t.requires_approval ? "APPROVAL REQUIRED" : "AUTO"}
                    </span>
                  </td>
                  <td className="muted">{t.description}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
    </div>
  );
}
