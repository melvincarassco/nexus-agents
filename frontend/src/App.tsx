import { FormEvent, useEffect, useState } from "react";
import {
  Activity,
  ArrowRight,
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

const DEMO_TOOLS: ToolMetadata[] = [
  {
    name: "calculator",
    description: "Evaluate arithmetic expressions safely using AST traversal.",
    requires_approval: false,
    input_schema: { type: "object", properties: { expression: { type: "string" } } },
  },
  {
    name: "knowledge_lookup",
    description: "Search internal operations runbooks by keyword.",
    requires_approval: false,
    input_schema: { type: "object", properties: { query: { type: "string" } } },
  },
  {
    name: "create_incident_ticket",
    description: "Create an external incident ticket (requires human approval).",
    requires_approval: true,
    input_schema: { type: "object", properties: { title: { type: "string" }, severity: { type: "string" } } },
  },
];

function createDemoPausedRun(goalText: string): { run: RunState; events: TraceEvent[] } {
  const runId = `run-demo-${Math.floor(1000 + Math.random() * 9000)}`;
  const now = new Date().toISOString();
  return {
    run: {
      run_id: runId,
      goal: goalText,
      status: "waiting_approval",
      node_states: {
        triage_runbook: {
          node_id: "triage_runbook",
          role: "runbook_researcher",
          status: "completed",
          output: "[latency] If p99 latency > 1500ms, inspect /metrics and disable heavy reranker.",
          steps_used: 2,
          tool_calls: [],
          latency_ms: 142.3,
        },
        impact_calc: {
          node_id: "impact_calc",
          role: "slo_calculator",
          status: "completed",
          output: "Error budget burn = 4.2x threshold",
          steps_used: 2,
          tool_calls: [],
          latency_ms: 98.7,
        },
        escalate_ticket: {
          node_id: "escalate_ticket",
          role: "incident_commander",
          status: "waiting_approval",
          steps_used: 1,
          tool_calls: [],
          latency_ms: 110.4,
        },
      },
      pending_approval: {
        approval_id: "apr-demo-01",
        run_id: runId,
        node_id: "escalate_ticket",
        tool_name: "create_incident_ticket",
        arguments: {
          title: goalText,
          severity: "SEV-1",
          summary: "Wave 1 completed in parallel; awaiting HITL approval to open external ticket.",
        },
        status: "pending",
        created_at: now,
      },
      created_at: now,
      updated_at: now,
    },
    events: [
      { event_type: "run_started", run_id: runId, message: `Started run for goal: ${goalText}`, timestamp: now },
      { event_type: "node_completed", run_id: runId, node_id: "triage_runbook", message: "Wave 1 completed (parallel)", timestamp: now },
      { event_type: "node_completed", run_id: runId, node_id: "impact_calc", message: "Wave 1 completed (parallel)", timestamp: now },
      { event_type: "approval_required", run_id: runId, node_id: "escalate_ticket", message: "Paused at HITL gate for create_incident_ticket", timestamp: now },
    ],
  };
}

export default function App() {
  const [tab, setTab] = useState<Tab>("runs");
  const [goal, setGoal] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [demoMode, setDemoMode] = useState(false);
  const [activeRun, setActiveRun] = useState<RunState | null>(null);
  const [runs, setRuns] = useState<RunState[]>([]);
  const [events, setEvents] = useState<TraceEvent[]>([]);
  const [tools, setTools] = useState<ToolMetadata[]>([]);

  async function refreshAll(selectedRunId?: string) {
    try {
      const [rList, tList] = await Promise.all([listRuns(), fetchTools()]);
      setRuns(rList);
      setTools(tList);
      setDemoMode(false);
      const targetId = selectedRunId ?? activeRun?.run_id ?? rList[0]?.run_id;
      if (targetId) {
        const found = rList.find((r) => r.run_id === targetId);
        if (found) setActiveRun(found);
        setEvents(await fetchEvents(targetId));
      }
    } catch {
      setDemoMode(true);
      setTools(DEMO_TOOLS);
    }
  }

  useEffect(() => {
    void refreshAll();
  }, []);

  function launchDemo(goalText: string) {
    const { run, events: evs } = createDemoPausedRun(goalText);
    setActiveRun(run);
    setRuns((prev) => [run, ...prev]);
    setEvents(evs);
  }

  async function handleStart(e: FormEvent) {
    e.preventDefault();
    if (!goal.trim() || loading) return;
    if (demoMode) {
      launchDemo(goal);
      setGoal("");
      return;
    }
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
    if (demoMode && activeRun) {
      const now = new Date().toISOString();
      const completed: RunState = {
        ...activeRun,
        status: "completed",
        pending_approval: null,
        final_output: `Created ticket [SEV-1] '${activeRun.goal}': Wave 1 completed in parallel; resumed from SQLite checkpoint after HITL approval.`,
        node_states: {
          ...activeRun.node_states,
          escalate_ticket: {
            ...activeRun.node_states.escalate_ticket,
            status: "completed",
            output: "Ticket created via HITL approval.",
          },
        },
      };
      setActiveRun(completed);
      setRuns((prev) => prev.map((r) => (r.run_id === runId ? completed : r)));
      setEvents((prev) => [
        ...prev,
        { event_type: "approval_granted", run_id: runId, node_id: "escalate_ticket", message: "Human approved create_incident_ticket", timestamp: now },
        { event_type: "run_completed", run_id: runId, message: "Workflow completed successfully.", timestamp: now },
      ]);
      return;
    }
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
    if (demoMode && activeRun) {
      const now = new Date().toISOString();
      const rejected: RunState = {
        ...activeRun,
        status: "rejected",
        pending_approval: null,
        node_states: {
          ...activeRun.node_states,
          escalate_ticket: {
            ...activeRun.node_states.escalate_ticket,
            status: "skipped",
          },
        },
      };
      setActiveRun(rejected);
      setRuns((prev) => prev.map((r) => (r.run_id === runId ? rejected : r)));
      setEvents((prev) => [
        ...prev,
        { event_type: "run_rejected", run_id: runId, node_id: "escalate_ticket", message: "Human rejected create_incident_ticket", timestamp: now },
      ]);
      return;
    }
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
          <Network size={20} color="#0f766e" />
          <span>NexusAgents</span>
          <span className="pill">DAG + HITL + Checkpoints</span>
          {demoMode && <span className="pill">Interactive Demo Mode</span>}
        </div>
        <button className="btn-ghost" onClick={() => void refreshAll()}>
          <RefreshCw size={14} />
        </button>
      </header>

      <div className="flow-strip">
        <span className="flow-node">1. DAG Validation (Kahn)</span>
        <ArrowRight size={14} className="muted" />
        <span className="flow-node">2. Wave 1 (Parallel Fan-Out)</span>
        <ArrowRight size={14} className="muted" />
        <span className="flow-node">3. SQLite Checkpoint</span>
        <ArrowRight size={14} className="muted" />
        <span className="flow-node">4. HITL Approval Gate</span>
        <ArrowRight size={14} className="muted" />
        <span className="flow-node">5. Resume & Synthesize</span>
      </div>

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

          <div className="preset-row">
            <button
              type="button"
              className="preset-btn"
              onClick={() => launchDemo("Triage SEV-1 Qdrant p99 latency spike")}
            >
              Example: Incident Triage DAG (Wave 1 Parallel + HITL Pause)
            </button>
          </div>

          {error && <div className="output-box">{error}</div>}

          {activeRun && (
            <div style={{ marginTop: 16 }}>
              <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
                <strong className="mono">{activeRun.run_id}</strong>
                <span className={statusPill(activeRun.status)}>
                  {activeRun.status.toUpperCase()}
                </span>
                <span className="muted">{activeRun.goal}</span>
              </div>

              {activeRun.pending_approval && (
                <div className="hitl-box">
                  <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                    <ShieldAlert size={18} color="#b45309" />
                    <strong>
                      Human Approval Required: <span className="mono">{activeRun.pending_approval.tool_name}</span>
                    </strong>
                  </div>
                  <pre className="muted mono" style={{ margin: "8px 0", fontSize: "0.8rem" }}>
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
                  <td className="mono">{r.run_id}</td>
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
                      <td className="mono">{ns.node_id}</td>
                      <td className="mono">{ns.role}</td>
                      <td>
                        <span className={statusPill(ns.status)}>{ns.status}</span>
                      </td>
                      <td>{ns.steps_used}</td>
                      <td className="mono">{ns.latency_ms}ms</td>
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
                      <td className="mono">{ev.event_type}</td>
                      <td className="muted mono">{ev.node_id ?? "-"}</td>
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
                  <td className="mono">{t.name}</td>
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
