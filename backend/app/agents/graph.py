"""
The control flow of a run.

Transitions are decided by `next_step`, a plain function, and LangGraph
executes them. Keeping the routing separate makes it easy to test.
"""

from collections.abc import Callable
from typing import Any, TypedDict

from app.agents.nodes import Nodes
from app.agents.state import RunState

END_STEP = "end"

STEPS = (
    "requirements",
    "research",
    "analyze_code",
    "plan",
    "baseline",
    "code",
    "write_tests",
    "run_tests",
    "analyze_failure",
    "review",
    "finalize",
)

LINEAR = {
    "requirements": "research",
    "research": "analyze_code",
    "analyze_code": "plan",
    "plan": "baseline",
    "baseline": "code",
    "write_tests": "run_tests",
    "finalize": END_STEP,
}


def next_step(current: str, state: RunState, max_iterations: int) -> str:
    retries_left = state.iteration < max_iterations

    if current == "code":
        # Tests are generated once; later attempts go straight to running them.
        return "run_tests" if state.test_files else "write_tests"

    if current == "run_tests":
        if state.tests_passed:
            return "review"
        return "analyze_failure" if retries_left else "finalize"

    if current == "analyze_failure":
        if (state.failure or {}).get("fault_in") == "generated_test" and state.test_files:
            # Counts as an attempt, so this cannot loop forever.
            state.iteration += 1
            return "write_tests"
        return "code"

    if current == "review":
        rejected = (state.review or {}).get("decision") == "REJECT"
        return "code" if rejected and retries_left else "finalize"

    return LINEAR[current]


def run_step(nodes: Nodes, name: str, state: RunState) -> None:
    getattr(nodes, name)(state)
    state.usage = {**vars(nodes.usage), "estimated_cost": nodes.usage.cost()}


class GraphState(TypedDict):
    run: RunState
    next: str


def build_graph(nodes: Nodes) -> Any:
    """Compile the LangGraph workflow."""

    from langgraph.graph import END, START, StateGraph

    graph = StateGraph(GraphState)
    destinations = {name: name for name in STEPS} | {END_STEP: END}

    def wrap(name: str) -> Callable[[GraphState], GraphState]:
        def node(value: GraphState) -> GraphState:
            state = value["run"]
            run_step(nodes, name, state)
            return {
                "run": state,
                "next": next_step(name, state, nodes.settings.max_iterations),
            }

        return node

    for name in STEPS:
        # "node_" prefix: LangGraph forbids node names that match state keys.
        graph.add_node(f"node_{name}", wrap(name))

    mapped = {k: (v if v == END else f"node_{v}") for k, v in destinations.items()}
    graph.add_edge(START, "node_requirements")

    for name in STEPS:
        graph.add_conditional_edges(f"node_{name}", lambda value: value["next"], mapped)

    return graph.compile()


def run_pipeline(nodes: Nodes, state: RunState) -> RunState:
    """Run with LangGraph, or with an equivalent loop if it is not installed."""

    try:
        import langgraph  # noqa: F401
    except ImportError:
        step = "requirements"

        while step != END_STEP:
            run_step(nodes, step, state)
            step = next_step(step, state, nodes.settings.max_iterations)

        return state

    limit = 20 + 6 * nodes.settings.max_iterations
    result = build_graph(nodes).invoke(
        {"run": state, "next": ""}, config={"recursion_limit": limit}
    )
    return result["run"]
