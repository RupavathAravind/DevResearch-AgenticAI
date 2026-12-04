"""Wires the agents to a real workspace. Used by the API, CLI and evaluation."""

import logging
from collections.abc import Callable
from pathlib import Path

from app.agent_settings import AgentSettings
from app.agents.graph import run_pipeline
from app.agents.nodes import Nodes, Sandbox
from app.agents.state import Event, EventSink, RunState
from app.execution.sandbox import DockerSandbox
from app.llm.client import LLM
from app.tools.filesystem import Workspace
from app.tools.git import GitService
from app.tools.web_research import Researcher

logger = logging.getLogger(__name__)


def execute_run(
    state: RunState,
    workspace_path: Path,
    llm: LLM,
    retrieve: Callable[[str], list],
    settings: AgentSettings,
    sandbox: Sandbox | None = None,
    researcher: Researcher | None = None,
    emit: EventSink = lambda event: None,
) -> RunState:
    git = GitService()
    nodes = Nodes(
        llm=llm,
        workspace=Workspace(workspace_path),
        retrieve=retrieve,
        sandbox=sandbox or DockerSandbox(settings.sandbox),
        diff=lambda files: git.diff(workspace_path, files),
        settings=settings,
        researcher=researcher,
        emit=emit,
    )

    try:
        return run_pipeline(nodes, state)
    except Exception as exc:  # a run must always end in a recorded state
        logger.exception("Agent run failed")
        state.status = "error"
        state.errors.append(f"{type(exc).__name__}: {exc}")
        state.usage = {**vars(nodes.usage), "estimated_cost": nodes.usage.cost()}
        emit(Event("orchestrator", "error", state.errors[-1]))
        return state
