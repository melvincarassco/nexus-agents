import pytest

from backend.app.core.schemas import TaskNode, WorkflowDAG


def test_topological_waves_parallel_fan_out_and_fan_in() -> None:
    dag = WorkflowDAG(
        nodes=[
            TaskNode(node_id="research_a", role="researcher", instruction="Fetch A"),
            TaskNode(node_id="research_b", role="researcher", instruction="Fetch B"),
            TaskNode(
                node_id="synthesize",
                role="writer",
                instruction="Combine A and B",
                depends_on=["research_a", "research_b"],
            ),
        ]
    )
    waves = dag.topological_waves()
    assert len(waves) == 2
    assert {n.node_id for n in waves[0]} == {"research_a", "research_b"}
    assert [n.node_id for n in waves[1]] == ["synthesize"]


def test_cycle_detection_rejects_invalid_dag() -> None:
    with pytest.raises(ValueError, match="Cycle detected"):
        WorkflowDAG(
            nodes=[
                TaskNode(node_id="a", role="r", instruction="step a", depends_on=["b"]),
                TaskNode(node_id="b", role="r", instruction="step b", depends_on=["a"]),
            ]
        )


def test_unknown_dependency_raises_validation_error() -> None:
    with pytest.raises(ValueError, match="unknown node"):
        WorkflowDAG(
            nodes=[
                TaskNode(node_id="a", role="r", instruction="step a", depends_on=["missing"]),
            ]
        )
