from prometheus_client import Counter, Histogram

RUNS_TOTAL = Counter(
    "nexus_runs_total",
    "Total workflow runs by terminal or paused status",
    labelnames=("status",),
)

NODE_DURATION_SECONDS = Histogram(
    "nexus_node_duration_seconds",
    "Execution duration of individual DAG nodes in seconds",
    labelnames=("role", "status"),
    buckets=(0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 15.0, 30.0),
)

TOOL_CALLS_TOTAL = Counter(
    "nexus_tool_calls_total",
    "Total tool invocations by tool name and outcome",
    labelnames=("tool_name", "status"),
)
