export interface ToolCallRecord {
  tool_name: string;
  arguments: Record<string, unknown>;
  output?: string | null;
  error?: string | null;
  duration_ms: number;
  approved: boolean;
}

export interface NodeState {
  node_id: string;
  role: string;
  status: "pending" | "running" | "waiting_approval" | "completed" | "failed" | "skipped";
  output?: string | null;
  error?: string | null;
  steps_used: number;
  tool_calls: ToolCallRecord[];
  latency_ms: number;
}

export interface ApprovalRequest {
  approval_id: string;
  run_id: string;
  node_id: string;
  tool_name: string;
  arguments: Record<string, unknown>;
  status: string;
  created_at: string;
}

export interface RunState {
  run_id: string;
  goal: string;
  status: "pending" | "running" | "waiting_approval" | "completed" | "failed" | "rejected";
  node_states: Record<string, NodeState>;
  pending_approval?: ApprovalRequest | null;
  final_output?: string | null;
  created_at: string;
  updated_at: string;
}

export interface TraceEvent {
  event_type: string;
  run_id: string;
  node_id?: string | null;
  message: string;
  timestamp: string;
}

export interface ToolMetadata {
  name: string;
  description: string;
  requires_approval: boolean;
  input_schema: Record<string, unknown>;
}
