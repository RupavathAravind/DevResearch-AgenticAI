import pytest

from app.agent_settings import AgentSettings
from app.agents.graph import next_step
from app.agents.runner import execute_run
from app.agents.state import RunState
from app.rag.retrieval import InMemoryIndex
from app.services.indexing_core import collect_chunks
from app.tools.web_research import Source
from conftest import APPROVE, NEW_TEST, LocalSandbox, ScriptedLLM, edit


class FakeResearcher:
    def search(self, query):
        return [Source("https://docs.python.org/3/", "Docs", "text", "official_docs")]


def run(sample_repo, llm, **settings):
    events = []
    state = execute_run(
        RunState("Fix session timeout", "Sessions expire too early"),
        sample_repo,
        llm,
        InMemoryIndex(collect_chunks(sample_repo).chunks).search,
        AgentSettings(**settings),
        sandbox=LocalSandbox(),
        researcher=FakeResearcher(),
        emit=events.append,
    )
    return state, events


def roles(llm):
    return [role for role, _ in llm.calls]


def test_successful_run_waits_for_approval(sample_repo, replies):
    state, events = run(sample_repo, ScriptedLLM(replies))

    assert state.status == "awaiting_approval", state.errors
    assert state.iteration == 1
    assert state.changed_files == ["settings.py", "tests/test_timeout.py"]
    assert "+SESSION_TIMEOUT = 3600" in state.diff
    assert "test_hour_long_session" in state.diff
    assert state.baseline["tests_passed"] == 1
    assert state.test_results[-1]["tests_passed"] == 2
    assert state.usage["calls"] == 7
    assert events[-1].agent == "orchestrator"


def test_failed_tests_are_analysed_and_retried(sample_repo, replies):
    replies["coder"] = [edit("= 1200", "= 2000"), edit("= 2000", "= 3600")]
    llm = ScriptedLLM(replies)
    state, _ = run(sample_repo, llm)

    assert state.status == "awaiting_approval", state.errors
    assert state.iteration == 2
    assert [r["passed"] for r in state.test_results] == [False, True]
    assert roles(llm).count("failure") == 1
    assert roles(llm).count("tester") == 1


def test_gives_up_after_max_iterations(sample_repo, replies):
    replies["coder"] = [edit("= 1200", "= 2000"), {"explanation": "nothing"}]
    llm = ScriptedLLM(replies)
    state, _ = run(sample_repo, llm, max_iterations=3)

    assert state.status == "failed"
    assert state.iteration == 3
    assert len(state.test_results) == 3
    assert "reviewer" not in roles(llm)


def test_wrong_generated_test_is_rewritten(sample_repo, replies):
    wrong = {
        "explanation": "wrong",
        "new_files": [
            {"path": "tests/test_timeout.py", "content": "def test_x():\n    assert False\n"}
        ],
    }
    replies["tester"] = [wrong, NEW_TEST]
    replies["failure"] = [
        {"root_cause": "bad test", "recommended_change": "fix", "fault_in": "generated_test"}
    ]
    state, _ = run(sample_repo, ScriptedLLM(replies))

    assert state.status == "awaiting_approval", state.errors
    assert state.iteration == 2


def test_review_rejection_sends_work_back(sample_repo, replies):
    reject = {
        "decision": "REJECT",
        "score": 3,
        "security_risk": "high",
        "issues": [{"severity": "high", "description": "explain the value"}],
    }
    replies["reviewer"] = [reject, APPROVE]
    replies["coder"] = [
        edit("= 1200", "= 3600"),
        edit("= 3600", "= 3600  # one hour"),
    ]
    llm = ScriptedLLM(replies)
    state, _ = run(sample_repo, llm)

    assert state.status == "awaiting_approval"
    assert state.iteration == 2
    assert "explain the value" in [p for r, p in llm.calls if r == "coder"][1]


def test_persistent_rejection_is_not_approvable(sample_repo, replies):
    replies["reviewer"] = [{"decision": "REJECT", "score": 1, "security_risk": "high"}]
    replies["coder"] = [edit("= 1200", "= 3600"), {"explanation": "no change"}]
    state, _ = run(sample_repo, ScriptedLLM(replies), max_iterations=2)

    assert state.status == "rejected_by_review"


def test_agent_cannot_weaken_existing_tests(sample_repo, replies):
    original = (sample_repo / "tests" / "test_auth.py").read_text()
    replies["coder"] = [edit("assert not", "assert", "tests/test_auth.py")]
    replies["tester"] = [{"explanation": "none"}]
    state, events = run(sample_repo, ScriptedLLM(replies), max_iterations=1)

    assert state.status == "failed"
    assert (sample_repo / "tests" / "test_auth.py").read_text() == original
    assert any(e.event_type == "rejected_edit" for e in events)


def test_invalid_model_output_ends_in_error_state(sample_repo, replies):
    replies["requirements"] = ["not json"]
    state, _ = run(sample_repo, ScriptedLLM(replies))

    assert state.status == "error"
    assert "Requirements" in state.errors[0]


def test_ablation_settings_skip_agents(sample_repo, replies):
    llm = ScriptedLLM(replies)
    run(sample_repo, llm, research_enabled=False, planning_enabled=False, review_enabled=False)

    assert not {"research", "planner", "reviewer"} & set(roles(llm))


@pytest.mark.parametrize(
    "current,iteration,passed,expected",
    [
        ("run_tests", 1, True, "review"),
        ("run_tests", 1, False, "analyze_failure"),
        ("run_tests", 3, False, "finalize"),
    ],
)
def test_routing(current, iteration, passed, expected):
    state = RunState("t", "d", iteration=iteration, test_results=[{"passed": passed}])

    assert next_step(current, state, 3) == expected


def test_langgraph_matches_the_router(sample_repo, replies):
    pytest.importorskip("langgraph")
    replies["coder"] = [edit("= 1200", "= 2000"), edit("= 2000", "= 3600")]
    state, _ = run(sample_repo, ScriptedLLM(replies))

    assert state.status == "awaiting_approval"
    assert state.iteration == 2
